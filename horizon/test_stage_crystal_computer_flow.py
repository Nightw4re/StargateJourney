"""Exercise the real survival recipes, editor staging and device inputs together."""
import json
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path

from stage_dhd_crystals import registered_items, effect_constants


SCRIPTS = Path(__file__).resolve().parent
PROJECT = SCRIPTS.parent
MAIN = PROJECT / "src/main"
JAVA = MAIN / "java/net/povstalec/sgjourney"
RESOURCES = MAIN / "resources"


class CrystalComputerSurvivalConversion(unittest.TestCase):
    def test_survival_products_match_editor_and_receiver(self):
        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder)
            report = {}
            runpy.run_path(str(SCRIPTS / "stage-crystal-computer.py"))["convert"](PROJECT, stage, report)
            editor = report["pocket_crystal_computer"]
            rules = editor["programming"]
            for part in (rules, editor["screen"]):
                self.assertTrue((stage / part["generatedModule"]).is_file())
            self.assertEqual(set(editor["screen"]["targets"]), {"installed", "other_hand"})

            source = Path(folder) / "recipes_input"
            original_recipes = RESOURCES / "data/sgjourney/recipe"
            for path in original_recipes.glob("*crystallizing/*communication_crystal.json"):
                destination = source / path.relative_to(RESOURCES)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, destination)
            catalog = runpy.run_path(str(SCRIPTS / "stage-machine-recipes.py"))["generate"](JAVA, source, stage)
            recipes = json.loads((stage / catalog["catalog"]).read_text(encoding="utf-8"))["recipes"]
            outputs = {r["data"]["output"]["id"] for r in recipes.values() if "id" in r["data"].get("output", {})}
            self.assertTrue(set(rules["frequencyCrystals"]) <= outputs)
            receiver = "\n".join(effect_constants(JAVA, registered_items(JAVA), 9))
            for crystal in rules["frequencyCrystals"]:
                self.assertIn(json.dumps(crystal), receiver)

            blueprint = RESOURCES / "data/sgjourney/recipe/pocket_crystal_computer.json"
            recipe = json.loads(blueprint.read_text(encoding="utf-8"))
            registry = {"item": {rules["computer"], "sgjourney:crystal_adapter", "minecraft:glass_pane", "minecraft:redstone"},
                        "item_tags": {"sgjourney:naquadah_copper_alloy"}}
            craft = runpy.run_path(str(SCRIPTS / "stage-data.py"))["convert_recipe"](recipe, registry)
            self.assertEqual(craft["result"]["id"], rules["computer"])
            self.assertEqual(craft["key"]["C"], "sgjourney:crystal_adapter")

