import json
import runpy
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGE = runpy.run_path(str(HERE / "stage-data.py"))


class EntityLoot(unittest.TestCase):
    def test_carcass_smelt_uses_this_entity_fire_state(self):
        path = HERE.parent / "src/main/resources/data/sgjourney/loot_table/entities/goauld.json"
        result = STAGE["convert_loot"](json.loads(path.read_text()), {"item": {"sgjourney:goauld_carcass"}}, {})
        entry = result["pools"][0]["entries"][0]
        self.assertEqual(entry["name"], "sgjourney:goauld_carcass")
        self.assertEqual(entry["modifier"], [{"type": "minecraft:furnace_smelt",
            "condition": {"type": "minecraft:entity_properties", "entity": "this",
                          "predicate": {"minecraft:flags": {"is_on_fire": True}}}}])

    def test_unknown_entity_filter_is_reported(self):
        with self.assertRaisesRegex(STAGE["Unsupported"], "unsupported entity loot predicate"):
            STAGE["convert_loot"]({"condition": "minecraft:entity_properties", "entity": "this",
                                 "predicate": {"flags": {"is_sneaking": True}}}, {}, {})

