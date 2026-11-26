"""A rebase must change the persisted feedback ordinals and result fields."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_ring_history as history


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class RingHistoryConversion(unittest.TestCase):
    def render(self, replace=None):
        original = history.source
        def read(path):
            text = original(path)
            if replace and path.name == replace[0]:
                self.assertIn(replace[1], text)
                text = text.replace(*replace[1:])
            return text
        with tempfile.TemporaryDirectory() as folder, patch.object(history, "source", read):
            stage = Path(folder)
            report = history.generate(JAVA, stage)
            return report, (stage / "src/ring_history_generated.rs").read_text(encoding="utf-8")

    def test_ordinals_are_taken_from_declaration_order(self):
        report, before = self.render()
        self.assertEqual(report["feedback"]["SUCCESS"], "CONNECTION_ESTABLISHED_DIMENSIONAL")
        self.assertNotEqual(report["feedback"]["NO_ID"], report["feedback"]["NO_COORDS"])
        _, after = self.render(("TransporterInfo.java", 'NONE(0, TransporterInfo.FeedbackType.INFO, "none")',
                               'EXTRA(950, TransporterInfo.FeedbackType.INFO, "added"), NONE(0, TransporterInfo.FeedbackType.INFO, "none")'))
        self.assertIn("SUCCESS: i32 = 2;", before)
        self.assertIn("SUCCESS: i32 = 3;", after)

    def test_coordinate_block_and_record_rejections_are_independent(self):
        old = "else\n\t\t\treturn dialingTransporter.resetTransporter(TransporterInfo.Feedback.NO_TRANSPORTER_AT_COORDS);"
        _, module = self.render(("Dialing.java", old, old.replace("NO_TRANSPORTER_AT_COORDS", "INVALID_TRANSPORTER_ID")))
        ordinal = lambda key: int(module.split(f"{key}: i32 = ")[1].split(";")[0])
        self.assertIn(f"lookup().ok_or({ordinal('NO_COORDS')})", module)
        self.assertIn(f"else{{Err({ordinal('NO_ID')})}}", module)
        with self.assertRaisesRegex(ValueError, "coordinate target resolution"):
            self.render(("Dialing.java", "transporterEntity.getTransporter();", "transporterEntity.otherRegistry();"))

    def test_feedback_message_style_and_key_are_read_from_java(self):
        old = 'TransporterInfo.FeedbackType.MAJOR_ERROR, "invalid_transporter_id"'
        new = 'TransporterInfo.FeedbackType.ERROR, "invalid_route_test"'
        _, module = self.render(("TransporterInfo.java",old,new))
        self.assertIn('("message.sgjourney.transporter.error.invalid_route_test","red")',module)
        self.assertNotIn("ENERGY_PREFIXES", module)

    def test_effective_region_selection_and_source_arguments_follow_java(self):
        report,module=self.render()
        self.assertIn("imported Java saves",report["regions"])
        self.assertFalse(any("Dynamic address regions" in note for note in report["deferred_feedback"]))
        self.assertIn("let same_galaxy = !same_region && a.shares_galaxy(&b);",module)
        self.assertIn("Rules::connection_type(false, same_region, same_galaxy, relay_available)",module)
        _,changed=self.render(("TransporterConnection.java","false, sameRegion, sameGalaxy, relayAvailable",
                               "false, sameRegion, false, relayAvailable"))
        self.assertIn("Rules::connection_type(false, same_region, false, relay_available)",changed)
        with self.assertRaisesRegex(ValueError, "effective transporter region lookup"):
            self.render(("Transporter.java","getAddressRegionFromDimension(getDimension())","getDifferentRegion(getDimension())"))

    def test_nested_save_fields_follow_upstream(self):
        report, module = self.render(("TransporterConnection.java", 'String FEEDBACK = "feedback"', 'String FEEDBACK = "dial_outcome"'))
        self.assertEqual(report["componentFields"]["COORDS_FEEDBACK"], "dial_outcome")
        self.assertIn('ID_FEEDBACK: &str = "dial_outcome"', module)

    def test_unrecognized_storage_and_spill_policy_fail_conversion(self):
        with self.assertRaisesRegex(ValueError, "codec"):
            self.render(("TransporterConnection.java", "feedback.ordinal()", "feedback.getCode()"))
        with self.assertRaisesRegex(ValueError, "spill order"):
            self.render(("AbstractTransportRingsEntity.java", "saveCompound(stack, entry, true)", "saveCompound(stack, entry, false)"))

