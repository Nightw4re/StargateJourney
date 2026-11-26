import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_crystal_settings as stage
import stage_creative_settings as options

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"


class SyncedCrystalTests(unittest.TestCase):
    def test_both_tiers_and_transfer_crystals_follow_actual_getters(self):
        original=stage.source
        def moved(path):
            text=original(path)
            if path.name=="EnergyCrystalItem.java":
                return text.replace("return SyncedConfig.energy_crystal_capacity.get()", "return SyncedConfig.advanced_energy_crystal_capacity.get()")
            return text
        with tempfile.TemporaryDirectory() as folder:
            pack=Path(folder)
            (pack/"src").mkdir()
            index=stage.stage(JAVA,pack)
            self.assertEqual(len(index["synced_common_settings"]),8)
            self.assertEqual(set(index["transfer_items"]),{"sgjourney:transfer_crystal","sgjourney:advanced_transfer_crystal"})
            with patch.object(stage,"source",moved):
                changed=stage.stage(JAVA,pack)
            self.assertEqual(len(changed["synced_common_settings"]),7)
            self.assertNotIn("energy_crystal_capacity",changed["synced_common_settings"])

    def test_memory_tiers_follow_each_registered_getter(self):
        original=stage.source
        def changed(path):
            text=original(path)
            if path.name=="MemoryCrystalItem.java":
                return text.replace("return SyncedConfig.memory_crystal_capacity.get();",
                                    "return SyncedConfig.advanced_memory_crystal_capacity.get();")
            return text
        with tempfile.TemporaryDirectory() as folder:
            pack=Path(folder)
            (pack/"src").mkdir()
            normal=stage.stage(JAVA,pack)
            with patch.object(stage,"source",changed):
                rebased=stage.stage(JAVA,pack)
            self.assertEqual(len(normal["synced_memory_settings"]),2)
            self.assertEqual(rebased["memory_items"]["sgjourney:memory_crystal"],
                             normal["memory_items"]["sgjourney:advanced_memory_crystal"])
            self.assertEqual(rebased["synced_common_settings"],normal["synced_common_settings"])

    def test_toml_key_is_independent_of_java_getter_and_preserves_signed_long(self):
        original=options.source
        def moved(path):
            text=original(path)
            return text.replace('server.energy_crystal_capacity','server.rebased_energy_cap') if path.name=="CommonCrystalConfig.java" else text
        with patch.object(options,"source",moved):
            schema=stage.stage(JAVA,None)
        self.assertIn("rebased_energy_cap",schema)
        with tempfile.TemporaryDirectory() as folder:
            cfg=Path(folder)/"common.toml"
            out=Path(folder)/"crystal-common.tsv"
            cfg.write_text("[server]\nrebased_energy_cap = 9223372036854775807\n")
            options.import_config(schema,cfg,out)
            self.assertEqual(out.read_text(),"rebased_energy_cap\t9223372036854775807\n")

    def test_item_display_follows_original_labels_colors_order_and_scale(self):
        import stage_crystal_display as display
        original=display.source
        def edited(path):
            src=original(path)
            if path.name=="EnergyCrystalItem.java":
                return src.replace("tooltip.sgjourney.energy_crystal.energy_target_increase","tooltip.sgjourney.rebased_target").replace("ChatFormatting.DARK_RED","ChatFormatting.BLUE").replace("13.0F *","9.0F *")
            return src
        with tempfile.TemporaryDirectory() as folder, patch.object(display,"source",edited):
            pack=Path(folder)
            (pack/"src").mkdir()
            report=display.generate(JAVA,pack)
            text=(pack/"src/crystal_display_generated.rs").read_text(encoding="utf8")
            self.assertEqual(report,{"enabled":True,"energy_rows":3,"transfer_rows":3})
            self.assertIn('const METER_WIDTH:f32=9.0;',text)
            self.assertIn('Field::Stored,"tooltip.sgjourney.energy","blue"',text)
            self.assertIn('Field::Target,"tooltip.sgjourney.rebased_target"',text)
