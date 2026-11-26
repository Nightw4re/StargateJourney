"""Verify the client Common settings used by TabInit against actual Java and TOML."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import stage_creative_settings as settings
import stage_creative_tabs as tabs

JAVA = Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"


class CreativeSettingsTests(unittest.TestCase):
    def test_rebased_config_key_default_and_full_width_limit(self):
        original = settings.source
        def rebased(path):
            text = original(path)
            if path.name == "CommonDHDConfig.java":
                return text.replace('"server.pegasus_dhd_energy_buffer_capacity", 500_000L',
                                    '"server.revised_buffer", 900_000L')
            return text
        with patch.object(settings,"source",rebased):
            schema=tabs.stage(JAVA,None)
        self.assertEqual(schema["revised_buffer"],("Number",900000,0,2**63-1))
        self.assertNotIn("pegasus_dhd_energy_buffer_capacity",schema)
        with tempfile.TemporaryDirectory() as folder:
            cfg=Path(folder)/"common.toml"
            out=Path(folder)/"result"/"creative-common.tsv"
            cfg.write_text("[server]\nenable_stargate_variants = false\nrevised_buffer = 9223372036854775807\n")
            settings.import_config(schema,cfg,out)
            self.assertEqual(out.read_text(),"enable_stargate_variants\tfalse\nrevised_buffer\t9223372036854775807\n")
            with self.assertRaises(FileExistsError):
                settings.import_config(schema,cfg,out)

    def test_invalid_bounds_write_nothing(self):
        schema=tabs.stage(JAVA,None)
        with tempfile.TemporaryDirectory() as folder:
            cfg=Path(folder)/"common.toml"
            out=Path(folder)/"creative-common.tsv"
            for row in ("vial_capacity = false","personal_shield_capacity = 0","enable_stargate_variants = 1"):
                cfg.write_text("[server]\n"+row)
                with self.assertRaises(ValueError):
                    settings.import_config(schema,cfg,out)
                self.assertFalse(out.exists())
