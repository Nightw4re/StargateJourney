"""Verify that native gate energy metadata follows the original Java sources."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stage_gate_energy


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class GateEnergyTests(unittest.TestCase):
    def stage(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            (package / "src").mkdir()
            report = stage_gate_energy.stage(JAVA, package)
            generated = (package / "src/gate_energy_generated.rs").read_text(encoding="utf-8")
            return report, generated

    def test_registered_gate_and_ring_share_the_original_source_buffer(self):
        report, generated = self.stage()
        self.assertEqual(report["gate_buffers"], 6)
        self.assertEqual(report["capacity"], 1_000_000_000_000)
        self.assertEqual(report["stable_wormhole_energy"], 10_000)
        self.assertTrue(report["zero_point_energy"])
        self.assertIn('("sgjourney:milky_way_stargate", "sgjourney:milky_way_ring")', generated)
        self.assertIn('("sgjourney:universe_stargate", "sgjourney:universe_ring")', generated)
        self.assertIn("WORMHOLE_STABILITY_ENERGY: Option<i64> = Some(10000)", generated)

    def test_changed_java_limits_and_ids_are_regenerated(self):
        original = stage_gate_energy.source

        def source(path):
            text = original(path)
            if path.name == "CommonStargateConfig.java":
                text = text.replace('"server.stargate_energy_capacity", 1_000_000_000_000L',
                                    '"server.stargate_energy_capacity", 4_000_000_000L')
            elif path.name == "CommonZPMConfig.java":
                text = text.replace('"server.stargates_use_zero_point_energy", true',
                                    '"server.stargates_use_zero_point_energy", false')
            elif path.name == "BlockInit.java":
                text = text.replace('BLOCKS.register("universe_ring"', 'BLOCKS.register("destiny_ring"')
            return text

        with patch.object(stage_gate_energy, "source", source):
            report, generated = self.stage()
        self.assertEqual(report["capacity"], 4_000_000_000)
        self.assertFalse(report["zero_point_energy"])
        self.assertIn('("sgjourney:universe_stargate", "sgjourney:destiny_ring")', generated)
