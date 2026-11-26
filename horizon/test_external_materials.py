"""Compose the converted recipes with companion material tags, without starting Horizon."""
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest

from stage_assets import read_json, write_json

H = Path(__file__).resolve().parent
SOURCE = H.parent / "src/main/resources/data"
STAGE = runpy.run_path(str(H / "stage-data.py"))
expand = runpy.run_path(str(H / "stage-retaining-recipes.py"))["original_ingredients"]


def stage_tags(source, output, registered):
    report = {"tags": 0, "skipped_tags": {}}
    STAGE["read_tags"](source, output/"data", registered, report, ("item",))
    return report


def members(recipe, pack):
    return {symbol: set(expand({"key": {symbol: spec}},pack)["items"])
            for symbol, spec in recipe["key"].items()}


class ExternalMaterials(unittest.TestCase):
    def test_all_source_optional_item_members_survive_the_staging_order(self):
        with tempfile.TemporaryDirectory() as temp:
            pack = Path(temp)
            registered = {"item_tags": set(), "item": set()}
            rows = []
            for p in SOURCE.glob("*/tags/item/**/*.json"):
                values = read_json(p)["values"]
                registered["item"].update(entry for entry in values if isinstance(entry,str)
                                          and not entry.startswith("#"))
                optional = [entry for entry in values if isinstance(entry,dict) and not entry.get("required",True)]
                if optional:
                    rows.append((p.relative_to(SOURCE), optional))
            self.assertTrue(rows)
            stage_tags(SOURCE,pack,registered)
            for path, optional in rows:
                with self.subTest(tag=path):
                    self.assertEqual([v for v in read_json(pack/"data"/path)["values"] if v in optional],optional)

    def test_external_items_flow_through_nested_original_tag_and_both_iris_recipes(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source, pack, companion = base/"source",base/"pack",base/"companion"
            original = Path("sgjourney/tags/item/naquadah_ingot.json")
            (source/original).parent.mkdir(parents=True)
            shutil.copyfile(SOURCE/original,source/original)
            registered = {"item_tags":set(), "item":{"sgjourney:naquadah_ingot","sgjourney:stargate_shielding_ring",
                          "sgjourney:bronze_iris","sgjourney:steel_iris"}}
            self.assertEqual(stage_tags(source,pack,registered)["skipped_tags"],{})
            optional = set()
            recipes = {}
            for metal in ("bronze","steel"):
                recipe = read_json(SOURCE/"sgjourney/recipe"/(metal+"_iris.json"))
                converted,_ = STAGE["stage_recipe"](recipe,registered,pack/"data",optional)
                recipes[metal]=converted
                self.assertEqual(members(converted,pack)["I"],set())
            for metal in ("bronze","steel","naquadah"):
                item = "companion:"+metal+"_ingot"
                registered["item"].add(item)
                write_json(companion/f"c/tags/item/ingots/{metal}.json",{"replace":False,"values":[item]})
            self.assertEqual(stage_tags(companion,pack,registered)["skipped_tags"],{})
            for metal,recipe in recipes.items():
                self.assertEqual(recipe["result"]["id"],"sgjourney:"+metal+"_iris")
                choices=members(recipe,pack)
                rows=[[choices[symbol] for symbol in line] for line in recipe["pattern"]]
                metal_slot={"companion:"+metal+"_ingot"}
                self.assertEqual(rows, [[metal_slot]*3,[metal_slot,{"sgjourney:stargate_shielding_ring"},metal_slot],[metal_slot]*3])
            nested=expand({"key":{"I":"#sgjourney:naquadah_ingot"}},pack)
            self.assertEqual(nested,{"items":["companion:naquadah_ingot","sgjourney:naquadah_ingot"],"unresolved_pack_tags":[]})

    def test_optional_gravestone_protection_survives_final_block_tag_staging(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pack = root/"package"
            resources = root/"resources"
            inputs = root/"input/data"
            (pack/"data/sgjourney").mkdir(parents=True)
            vanilla = set()
            for name in ("kawoosh_immune","iris_resistant"):
                path=Path("sgjourney/tags/block")/(name+".json")
                source=read_json(SOURCE/path)
                write_json(inputs/path,source)
                vanilla.update(value for value in source["values"] if isinstance(value,str))
            write_json(resources/"registries.json",{"minecraft:block":{"entries":sorted(vanilla)}})
            report={"tags":0,"skipped_tags":{}}
            STAGE["finish_block_tags"](inputs.parent,pack,resources,report)
            self.assertEqual(report["final_registry_tags"],2)
            for path in inputs.rglob("*.json"):
                original=read_json(path)
                actual=read_json(pack/"data"/path.relative_to(inputs))
                self.assertEqual(actual,original)
                self.assertIn({"id":"yigd:grave","required":False},actual["values"])

    def test_missing_required_material_is_still_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            path=Path("sgjourney/tags/item/missing.json")
            write_json(root/"source"/path,{"values":["#external:required_material"]})
            report=stage_tags(root/"source",root/"pack",{"item":set(),"item_tags":set()})
            self.assertEqual(report["skipped_tags"][path.as_posix()],"missing #external:required_material")
            self.assertFalse((root/"pack/data"/path).exists())
