from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stage_assets import write_json
from stage_block_admission import check_block_templates


class BlockAdmission(unittest.TestCase):
    def test_inherited_facing_and_new_property_can_each_supply_a_default(self):
        template = "minecraft:white_glazed_terracotta"
        facts = {"defaults": {template: 0}, "states": [
            [template, False, False, "", {"properties": {"facing": facing}}]
            for facing in ("north", "east", "south", "west")
        ]}
        with TemporaryDirectory() as directory:
            package = Path(directory)
            path = package / "data/sgjourney/horizon/block/advanced_crystallizer.json"
            definition = {
                "template": template,
                "state_properties": {"facing": {"type": "enum", "values": ["north", "east", "south", "west"]}},
                "default_state": {"facing": "east"},
            }
            write_json(path, definition)
            with self.assertRaisesRegex(ValueError, "sgjourney:advanced_crystallizer: state property facing is already on"):
                check_block_templates(package, facts)
            definition["state_properties"] = {"active": {"type": "boolean"}}
            definition["default_state"]["active"] = "true"
            write_json(path, definition)
            self.assertEqual(check_block_templates(package, facts), 1)
            definition["default_state"]["facing"] = "up"
            write_json(path, definition)
            with self.assertRaisesRegex(ValueError, "inherited default_state"):
                check_block_templates(package, facts)
