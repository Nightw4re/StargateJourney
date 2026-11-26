import runpy
import tempfile
import unittest
from pathlib import Path

from stage_foods import convert


MAIN = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common/init"
VANILLA = {"minecraft:apple": {"minecraft:consumable": {}}}


class OriginalFoods(unittest.TestCase):
    def test_registered_foods_use_absolute_saturation(self):
        register = runpy.run_path(str(Path(__file__).with_name("stage-data.py")))["registrations"]
        result, skipped = convert(MAIN, register(MAIN / "ItemInit.java", r"ITEMS\.register"), VANILLA)
        self.assertFalse(skipped)
        self.assertEqual(set(result), {"goauld_burger", "jaffa_cake", "goauld_carcass", "cooked_goauld"})
        self.assertEqual(result["goauld_burger"]["minecraft:food"]["nutrition"], 8)
        self.assertAlmostEqual(result["goauld_burger"]["minecraft:food"]["saturation"], 12.8, places=5)
        self.assertIn("minecraft:consumable", result["jaffa_cake"])

    def test_rebase_new_food_and_unknown_effect(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root / "FoodInit.java"
            file.write_text("FoodProperties NEW = new FoodProperties.Builder().nutrition(2).saturationModifier(.5F).build();")
            init = {"new_food": "new Item(new Item.Properties().food(FoodInit.NEW))"}
            result, gaps = convert(root, init, VANILLA)
            self.assertFalse(gaps)
            self.assertEqual(result["new_food"]["minecraft:food"], {"nutrition": 2, "saturation": 2.0})
            file.write_text(file.read_text().replace(".build()", ".effect(NEW_EFFECT).build()"))
            result, gaps = convert(root, init, VANILLA)
            self.assertFalse(result)
            self.assertIn("effect", gaps["new_food"])

