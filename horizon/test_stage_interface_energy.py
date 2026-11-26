"""Exercise generation of actual Java interface energy profiles."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stage_interface_energy


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class InterfaceEnergyTests(unittest.TestCase):
    def stage(self):
        with tempfile.TemporaryDirectory() as folder:
            pack = Path(folder)
            (pack / "src").mkdir()
            report = stage_interface_energy.stage(JAVA, pack)
            generated = (pack / "src/interface_energy_generated.rs").read_text(encoding="utf-8")
            return report, generated

    def test_original_three_interfaces_and_their_forwarding_limits(self):
        report, generated = self.stage()
        self.assertEqual(report["default_target"], 200_000)
        self.assertTrue(report["zero_point_input"])
        self.assertEqual(report["profiles"], {
            "sgjourney:basic_interface": (500_000, 50_000, 50_000),
            "sgjourney:crystal_interface": (100_000_000, 10_000_000, 10_000_000),
            "sgjourney:advanced_crystal_interface": (100_000_000_000, 100_000_000_000, 100_000_000_000),
        })
        self.assertIn('const TARGET_KEY: &str = "energy_target";', generated)

    def test_upstream_rebase_changes_the_original_limits_and_zero_point_setting(self):
        original = stage_interface_energy.source

        def source(path):
            text = original(path)
            if path.name == "CommonInterfaceConfig.java":
                text = text.replace('"server.default_energy_target", 200_000L',
                                    '"server.default_energy_target", 250_000L')
            if path.name == "CommonZPMConfig.java":
                text = text.replace('"server.stargates_use_zero_point_energy", true',
                                    '"server.stargates_use_zero_point_energy", false')
            return text

        with patch.object(stage_interface_energy, "source", source):
            report, generated = self.stage()
        self.assertEqual(report["default_target"], 250_000)
        self.assertFalse(report["zero_point_input"])
        self.assertIn("const DEFAULT_TARGET: i64 = 250000;", generated)
