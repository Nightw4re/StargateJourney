"""Verify that transport ring power registration follows the original Java."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stage_ring_energy


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class RingEnergyTests(unittest.TestCase):
    def stage(self):
        with tempfile.TemporaryDirectory() as folder:
            pack = Path(folder)
            (pack / "src").mkdir()
            report = stage_ring_energy.stage(JAVA, pack)
            return report, (pack / "src/ring_energy_generated.rs").read_text(encoding="utf-8")

    def test_original_capabilities_charge_internal_buffer_before_crystals(self):
        report, source = self.stage()
        self.assertEqual(set(report["blocks"]),
                         {"sgjourney:ancient_transport_rings", "sgjourney:goauld_transport_rings"})
        self.assertEqual(report["overflow_priority"], ["buffer", "energy_crystals"])
        self.assertTrue(report["zero_point"])
        self.assertIn('const ENERGY_KEY: &str = "energy";', source)

    def test_rebase_disabling_zpm_is_reflected_in_the_native_capability(self):
        original = stage_ring_energy.source

        def source(path):
            text = original(path)
            if path.name == "CommonZPMConfig.java":
                return text.replace('"server.tech_uses_zero_point_energy", true',
                                    '"server.tech_uses_zero_point_energy", false')
            return text

        with patch.object(stage_ring_energy, "source", source):
            report, rust = self.stage()
        self.assertFalse(report["zero_point"])
        self.assertIn("const ACCEPT_ZERO_POINT: bool = false;", rust)
