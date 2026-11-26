"""Check safe recovery of stale recipe-book IDs from source definitions."""
import json
import runpy
from pathlib import Path
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
JAVA_DATA = HERE.parent / "src/main/resources/data/sgjourney"
STAGE = runpy.run_path(str(HERE / "stage-data.py"))


class RecipeUnlocks(unittest.TestCase):
    def test_source_recipes_have_the_same_output_and_unlock_item(self):
        cases = {
            "misc/sandstone_hieroglyphs": "sandstone_hieroglyphs_from_stonecutting",
            "naquadah/naquadah_block": "building/naquadah/naquadah_block",
            "naquadah/naquadah_copper_block": "building/naquadah_copper/naquadah_copper_block",
            "naquadah/naquadah_iron_block": "building/naquadah_iron/naquadah_iron_block",
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for advancement, recipe in cases.items():
                with self.subTest(advancement=advancement, recipe=recipe):
                    value = STAGE["read_json"](JAVA_DATA / "advancement/recipes" / (advancement + ".json"))
                    source = STAGE["read_json"](JAVA_DATA / "recipe" / (recipe + ".json"))
                    inputs = source.get("key", {}).values() if "key" in source else [source["ingredient"]]
                    registered = {"item": {entry["item"] for entry in inputs if "item" in entry}
                                          | {source["result"]["id"]},
                                  "item_tags": {entry["tag"] for entry in inputs if "tag" in entry}}
                    target = "sgjourney:" + recipe
                    path = root / (recipe + ".json")
                    STAGE["write_json"](path, STAGE["convert_recipe"](source, registered))
                    by_result = STAGE["recipe_unlock_index"]({target}, root)
                    change = STAGE["repair_unambiguous_recipe_unlock"](value, {target}, by_result)
                    self.assertEqual(change, ("sgjourney:" + advancement.rsplit("/", 1)[1], target))
                    STAGE["convert_advancement"](value, registered, {target}, None, ())
                    self.assertEqual(value["rewards"]["recipes"], [target])
                    self.assertEqual(value["criteria"]["has_the_recipe"]["conditions"], {"recipes": target})

    def test_legacy_folder_prefix_keeps_the_original_unlock_item(self):
        relative = Path("recipes/temp/matok.json")
        value = STAGE["read_json"](JAVA_DATA / "advancement" / relative)
        original = value["criteria"]["has_naquadah"]["conditions"]
        staged = {"sgjourney:matok": [("sgjourney:matok", {"sgjourney:jaffa_staff_head"})]}
        result = STAGE["repair_unambiguous_recipe_unlock"](value, {"sgjourney:matok"}, staged, relative)
        self.assertEqual(result, ("sgjourney:temp_matok", "sgjourney:matok"))
        self.assertEqual(value["rewards"]["recipes"], ["sgjourney:matok"])
        self.assertEqual(value["criteria"]["has_naquadah"]["conditions"], original)
        self.assertEqual(value["requirements"], [["has_naquadah", "has_the_recipe"]])

    def test_external_iris_materials_use_mergeable_empty_tags(self):
        for material in ("bronze", "steel"):
            with self.subTest(material=material), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                identifier = f"c:ingots/{material}"
                recipe = STAGE["read_json"](JAVA_DATA / "recipe" / (material + "_iris.json"))
                registered = {"item": {recipe["result"]["id"], "sgjourney:stargate_shielding_ring"},
                              "item_tags": set()}
                optional = set()
                native, dependencies = STAGE["stage_recipe"](recipe, registered, root, optional)
                self.assertEqual(native["key"]["I"], "#" + identifier)
                self.assertEqual(dependencies, [identifier])
                self.assertEqual(optional, {identifier})
                self.assertEqual(STAGE["read_json"](root / f"c/tags/item/ingots/{material}.json"),
                                 {"replace": False, "values": []})

    def test_removed_recipe_preserves_inventory_criterion_and_original_reward(self):
        path = JAVA_DATA / "advancement/recipes/naquadah/naquadah_alloy.json"
        read = STAGE["read_json"]
        original = read(path)
        ranks = original["requirements"]
        inventory = original["criteria"]["has_raw_naquadah"]
        recipe = original["rewards"]["recipes"][0]
        registered = {"item": {"sgjourney:raw_naquadah"}, "item_tags": set()}

        dangling = set()
        value = read(path)
        STAGE["convert_advancement"](value, registered, set(), None, (),
                                     source_recipes=set(), dangling_recipes=dangling)
        self.assertEqual(dangling, {recipe})
        self.assertEqual(value["requirements"], ranks)
        self.assertEqual(value["criteria"]["has_raw_naquadah"], inventory)
        self.assertEqual(value["criteria"]["has_the_recipe"]["conditions"], {"recipes": recipe})
        self.assertEqual(value["rewards"], original["rewards"])

        with self.assertRaisesRegex(STAGE["Unsupported"], "missing recipe"):
            STAGE["convert_advancement"](read(path), registered, set(), None, (),
                                         source_recipes={recipe})

    def test_staging_reports_dangling_recipe_but_rejects_unconverted_definition(self):
        relative = Path("recipes/naquadah/naquadah_alloy.json")
        value = STAGE["read_json"](JAVA_DATA / "advancement" / relative)
        recipe = value["rewards"]["recipes"][0]
        relative_recipe = recipe.split(":", 1)[1] + ".json"
        registered = {"item": {"sgjourney:raw_naquadah"}, "item_tags": set()}
        write_json = STAGE["write_json"]

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, data, prepared, assets = (root / name for name in ("source", "data", "prepared", "assets"))
            write_json(source / "sgjourney/advancement" / relative, value)
            write_json(prepared / "data/minecraft/advancement/recipes/root.json", {})
            write_json(assets / "lang/en_us.json", {})
            staged = data / "sgjourney/advancement" / relative
            report = {}
            STAGE["stage_advancements"](source, data, prepared, assets, root / "pack_assets",
                                        registered, report, (None, ()))
            self.assertTrue(staged.is_file())
            self.assertEqual(report["preserved_dangling_recipe_references"], {relative.as_posix(): [recipe]})
            self.assertEqual(report["skipped_advancements"], {})

            write_json(source / "sgjourney/recipe" / relative_recipe, {})
            STAGE["stage_advancements"](source, root / "fresh", prepared, assets, root / "pack_assets",
                                        registered, report, (None, ()))
            self.assertEqual(report["advancements"], 0)
            self.assertEqual(report["preserved_dangling_recipe_references"], {})
            self.assertEqual(report["skipped_advancements"], {relative.as_posix(): f"missing recipe {recipe}"})

    def test_ambiguity_and_an_existing_id_preserve_the_original(self):
        file = JAVA_DATA / "advancement/recipes/misc/sandstone_hieroglyphs.json"
        value = json.loads(file.read_text(encoding="utf-8-sig"))
        original = value["rewards"]["recipes"][0]
        candidates = {original: [("sgjourney:a", {"minecraft:smooth_sandstone"}),
                                 ("sgjourney:b", {"minecraft:smooth_sandstone"})]}
        self.assertIsNone(STAGE["repair_unambiguous_recipe_unlock"](value, set(), candidates))
        self.assertIsNone(STAGE["repair_unambiguous_recipe_unlock"](value, {original}, candidates))
        self.assertEqual(value, json.loads(file.read_text(encoding="utf-8-sig")))
