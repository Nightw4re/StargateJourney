import unittest
from pathlib import Path

from stage_tiered_tools import convert, index


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common/init"


class TieredToolTests(unittest.TestCase):
    def test_graver_inherits_registered_material_without_pickaxe_mining(self):
        template, graver = convert("new GraverItem(ToolMaterialInit.TRINIUM, props)", index(JAVA), {})
        self.assertEqual(graver["minecraft:max_damage"], 512)
        self.assertEqual(graver["minecraft:repairable"], {"items": "sgjourney:trinium_ingot"})
        self.assertIsNone(template)
        self.assertNotIn("minecraft:tool", graver)

    def test_tier_and_constructor_control_mining_and_combat(self):
        iron = {
            "minecraft:attribute_modifiers": [{"type": "minecraft:attack_speed"}, {"type": "minecraft:attack_damage"}],
            "minecraft:tool": {"rules": [{"blocks": "#minecraft:incorrect_for_iron_tool"},
                                          {"blocks": "#minecraft:mineable/pickaxe", "speed": 6}]},
            "minecraft:weapon": {},
        }
        expr = "new PickaxeItem(ToolMaterialInit.NAQUADAH, props.attributes(PickaxeItem.createAttributes(ToolMaterialInit.NAQUADAH, 2, -2.8F)))"
        template, item = convert(expr, index(JAVA), {"minecraft:iron_pickaxe": iron})
        self.assertEqual(template, "minecraft:iron_pickaxe")
        self.assertEqual(item["minecraft:attribute_modifiers"][1]["amount"], 6)
        self.assertEqual(item["minecraft:tool"]["rules"][1]["speed"], 9)
        self.assertEqual(iron["minecraft:tool"]["rules"][1]["speed"], 6)

    def test_unrecognized_material_expression_cannot_silently_create_plain_item(self):
        with self.assertRaisesRegex(ValueError, "Unsupported Java tier expression"):
            convert("new AxeItem(Materials.resolve(), props)", {}, {})

    def test_unknown_tier_is_reported(self):
        with self.assertRaisesRegex(ValueError, "Unknown Java tool tier"):
            convert("new AxeItem(ToolMaterialInit.EXTRA, props)", index(JAVA), {})

