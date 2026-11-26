"""Ensure the dimension tick stays derived from the original Java after a rebase."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_parent_gravity


COMMON = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"


class GravityConversion(unittest.TestCase):
    def translate(self, replacements):
        read = stage_parent_gravity.source
        def changed(path):
            code = read(path)
            for original, replacement in replacements:
                code = code.replace(original, replacement)
            return code
        with TemporaryDirectory() as directory, patch.object(stage_parent_gravity, "source", changed):
            output = Path(directory) / "gravity.rs"
            stage_parent_gravity.stage(COMMON, output)
            return output.read_text()

    def test_changed_clock_threshold_and_flight_policy_reach_native(self):
        result = self.translate((("+ 6000", "+ 7250"), ("> 0.2", "> 0.3"),
                                 ("player.isCreative() && player.getAbilities().flying", "player.getAbilities().flying")))
        self.assertIn("wrapping_add(7250)", result)
        self.assertIn("> 0.3", result)
        self.assertIn("gravity == 0.0 || flying || spectator || gliding", result)

    def test_new_upstream_movement_effect_is_detected(self):
        with self.assertRaisesRegex(ValueError, "tick operations"):
            self.translate((("entity.setDeltaMovement(movementVector);", "entity.push(movementVector);"),))
