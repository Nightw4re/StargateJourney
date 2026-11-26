"""Exercise original upgrade identifiers, config and mutation ordering after a rebase."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import stage_classic_upgrade


JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"


class ClassicUpgradeConversion(unittest.TestCase):
    def convert(self,changes=()):
        original=stage_classic_upgrade.source
        def source(path):
            value=original(path)
            for name,old,new in changes:
                if path.name==name:value=value.replace(old,new)
            return value
        with TemporaryDirectory() as folder, patch.object(stage_classic_upgrade,"source",source):
            pack=Path(folder);(pack/"src").mkdir()
            report=stage_classic_upgrade.stage(JAVA,pack)
            return report,(pack/"src/classic_upgrade_generated.rs").read_text()

    def test_creative_targets_component_and_default_follow_java(self):
        report,rust=self.convert((("CommonStargateConfig.java",'"server.enable_classic_stargate_upgrades", true','"server.enable_classic_stargate_upgrades", false'),
                                  ("DataComponentInit.java",'register("stargate_upgrade",','register("classic_upgrade",')))
        self.assertEqual(len(report["creative_targets"]),5)
        self.assertFalse(report["enabled"])
        self.assertIn('"sgjourney:classic_upgrade"',rust)

    def test_creative_file_leaves_component_variants_to_the_native_builder(self):
        import json
        with TemporaryDirectory() as folder:
            pack=Path(folder)
            (pack/"src").mkdir()
            tab=pack/"data/sgjourney/horizon/creative_tab/items.json"
            tab.parent.mkdir(parents=True)
            tab.write_text('{"items":["sgjourney:stargate_upgrade_crystal","sgjourney:naquadah_ingot"]}')
            stage_classic_upgrade.stage(JAVA,pack)
            self.assertEqual(json.loads(tab.read_text())["items"],["sgjourney:naquadah_ingot"])

    def test_manual_kit_source_matrix_setting_and_feedback(self):
        evidence = self.convert()[0]["initial_assembly"]
        self.assertEqual(evidence["orientation_order"], ["regular", "upward", "downward"])
        self.assertEqual(len(evidence["chevron_parts"]), 9)
        self.assertEqual(evidence["chevron_block"], "classic_stargate_chevron_block")
        self.assertEqual(evidence["other_ring_block"], "classic_stargate_ring_block")
        self.assertEqual(evidence["check_order"], ["block.sgjourney.stargate.classic."+x for x in
                                                  ["invalid_address", "address_exists", "incorrect_setup"]])
        self.assertFalse(evidence["default"])
        rebased = self.convert([
            ("ClassicStargateBaseBlock.java", "LEFT, LEFT3_ABOVE,", "LEFT,"),
            ("Orientation.java", 'UPWARD("upward"', 'UPWARD("above"'),
            ("CommonStargateConfig.java", '"server.enable_address_choice", false', '"server.kit_address", true'),
        ])[0]["initial_assembly"]
        self.assertEqual(rebased["orientation_order"][1], "above")
        self.assertNotIn("LEFT3_ABOVE", rebased["chevron_parts"])
        self.assertEqual(rebased["setting"], "server.kit_address")
        self.assertTrue(rebased["default"])
        with self.assertRaisesRegex(ValueError, "order and side effects"):
            self.convert([("ClassicStargateBaseBlock.java", "stargate.displayID();", "")])

    def test_character_digit_contract_is_derived_from_utf16_char(self):
        starts = stage_classic_upgrade.decimal_starts(JAVA)
        self.assertEqual(len(starts), 37)
        self.assertIn(0x0660, starts)
        self.assertIn(0xFF10, starts)
        with self.assertRaisesRegex(ValueError, "UTF-16 Stargate address parser"):
            self.convert([("Address.java", "Character.isDigit(character)", "Character.isLetter(character)")])

    def test_changed_mutation_requires_review(self):
        with self.assertRaisesRegex(ValueError,"Classic upgrade rule"):
            self.convert((("ClassicStargateBlock.java","stack.shrink(1);","stack.shrink(2);"),))
