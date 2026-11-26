import importlib.util
import tempfile
import unittest
from pathlib import Path

from stage_assets import read_json, write_json

SCRIPT = Path(__file__).with_name("stage-retaining-recipes.py")
SPEC = importlib.util.spec_from_file_location("stage_retaining_recipes", SCRIPT)
retaining = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retaining)
MAIN = SCRIPT.parents[1] / "src/main"
JAVA = MAIN / "java/net/povstalec/sgjourney"
RECIPES = Path("data/sgjourney/recipe")


class RetainingRecipeConversion(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "input"
        self.stage = Path(folder.name) / "stage"
        self.fixture = self.source / RECIPES / "variant/interface.json"
        self.recipe = read_json(MAIN / "resources" / RECIPES / "crystal_interface.json")

    def test_new_recipe_preserves_ingredients_count_and_updates_report_once(self):
        self.recipe["key"]["N"] = [{"tag": "example:new_ingot"}, {"item": "example:alternate"}]
        self.recipe["result"]["count"] = 2
        write_json(self.fixture, self.recipe)
        report = {"recipes": 5, "skipped_recipes": {"variant/interface.json": "custom type"}}
        for _ in range(2):
            retaining.generate(JAVA, self.source, self.stage, report)
            self.assertEqual(report["recipes"], 6)
            self.assertEqual(report["skipped_recipes"], {})
            self.assertEqual(report["retaining_recipes"]["recipes"], ["sgjourney:variant/interface"])
            self.assertEqual(read_json(self.stage / RECIPES / "variant/interface.json"), self.recipe)
            self.assertIn('"example:new_ingot"', (self.stage / "src/retaining_recipes_generated.rs")
                          .read_text(encoding="utf-8"))

    def test_both_bundled_recipes_and_original_zero_point_capability(self):
        report={}
        retaining.generate(JAVA,MAIN/"resources",self.stage,report)
        native=report["retaining_recipes"]
        self.assertEqual(len(native["recipes"]),2)
        self.assertEqual(native["energy_readers"]["current_zpm_level"],["sgjourney:zero_point_module"])
        self.assertTrue(all(not info["unresolved_pack_tags"] for info in native["source_pack_inputs"].values()))
        _,defs=retaining.discover(JAVA)
        for info in native["source_pack_inputs"].values():
            self.assertLessEqual(set(info["items"]),set(defs["KNOWN_INPUTS"]))
        self.assertGreater(defs["ZPM_DEFAULT"],2**31)
        self.assertEqual(defs["UNSUPPORTED_ENERGY_ITEMS"],[])

    def test_stages_new_tag_members_without_claiming_external_energy_support(self):
        self.recipe["key"]["N"]={"tag":"example:new_ingot"}
        write_json(self.fixture,self.recipe)
        write_json(self.source/"data/example/tags/item/new_ingot.json",{"values":["other:powered",{"id":"#c:missing","required":False}]})
        report={}
        retaining.generate(JAVA,self.source,self.stage,report)
        native=report["retaining_recipes"]
        inputs=native["source_pack_inputs"]["sgjourney:variant/interface"]
        self.assertIn("other:powered",inputs["items"])
        self.assertEqual(inputs["unresolved_pack_tags"],["c:missing"])
        self.assertFalse(native["external_item_energy_capabilities"])

    def test_unsupported_predicate_or_load_condition_stops_before_publication(self):
        for change, message in (({"neoforge:conditions": []}, "load conditions"),
                                ({"key": {"N": {"unknown_predicate": True}}}, "ingredient predicate"),
                                ({"result": {"id": "example:unbound_machine"}}, "recipe result")):
            with self.subTest(change=change):
                write_json(self.fixture, {**self.recipe, **change})
                with self.assertRaisesRegex(ValueError, message):
                    retaining.generate(JAVA, self.source, self.stage, {})
                self.assertFalse(self.stage.exists())
