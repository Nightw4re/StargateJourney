"""Check ForgeEvents conversion and changed upstream strike policy without the game."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import stage_gate_lightning

COMMON = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"


class LightningConversion(unittest.TestCase):
    def convert(self, replacements=()):
        read = stage_gate_lightning.source
        def changed(path):
            value = read(path)
            for original, replacement in replacements:
                value = value.replace(original, replacement)
            return value
        with TemporaryDirectory() as directory, patch.object(stage_gate_lightning, "source", changed):
            package = Path(directory)
            (package / "src").mkdir()
            report = stage_gate_lightning.stage(COMMON, package)
            return report, (package / "src/gate_lightning_generated.rs").read_text()

    def test_source_offsets_and_charge_are_regenerated(self):
        report, rules = self.convert((("1.0E-6D", "0.25D"), ("100_000L", "450_000L")))
        self.assertEqual(report["energy_per_distinct_gate"], 450_000)
        self.assertIn("java_round(at[1] - 0.25)", rules)
        self.assertIn("LIGHTNING_ENERGY: i64 = 450000", rules)

    def test_changed_gate_selection_requires_review(self):
        with self.assertRaisesRegex(ValueError, "deduplication"):
            self.convert((("Direction.values()", "Direction.Plane.HORIZONTAL"),))
