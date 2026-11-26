from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stage_pda

RESOURCES = Path(__file__).resolve().parents[1] / "src/main/resources"


class PdaConversionTests(unittest.TestCase):
    def test_both_link_outcomes_and_status_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            report = stage_pda.stage(RESOURCES, out)
            self.assertEqual(report["item"], "sgjourney:pda")
            self.assertEqual(report["statusRows"]["Dhd"], [
                "info.sgjourney.point_of_origin", "info.sgjourney.symbols",
                "info.sgjourney.stargate_connected", "info.sgjourney.no_stargate_connected"])
            self.assertEqual(set(report["statusRows"]), {"Gate", "Iris", "Rings", "Panel", "Dhd"})
            self.assertIn("info.sgjourney.recent_feedback",report["statusRows"]["Gate"])
            self.assertNotIn("Gate/info.sgjourney.recent_feedback",report["unhandled_status_rows"])
            self.assertIn("goauld_host_lifecycle", report["deferred_runtime"])
            self.assertIn("item_interact_mob", report["deferred_runtime"]["entity_scan_targets"])
            generated = (out/"src/pda_generated.rs").read_text(encoding="utf-8")
            self.assertIn('const ADDRESS_COPY:&str="message.sgjourney.click_to_copy.address";', generated)
            self.assertIn('const TRANSPORTER_COPY:&str="message.sgjourney.click_to_copy.transporter_id";', generated)
            self.assertIn('const WAITING:&[i32]=&[1, 2];', generated)
            self.assertIn('key:"info.sgjourney.no_dhd_connected",color:"gold"', generated)

    def test_mod_storage_signature_requires_the_original_full_precision_path(self):
        read = stage_pda.source
        def source(path):
            text = read(path)
            return text.replace(".getTrueEnergyStored()", ".getEnergyStored()") if path.name == "PDAItem.java" else text
        with tempfile.TemporaryDirectory() as tmp, patch.object(stage_pda,"source",source):
            with self.assertRaisesRegex(ValueError,"energy signature branches"):
                stage_pda.stage(RESOURCES,Path(tmp))

    def test_feedback_follows_rebased_java_suffix_severity_and_initial_value(self):
        import stage_gate_feedback as feedback
        reader=feedback.source
        def changed(path):
            text=reader(path)
            if path.name=="StargateInfo.java":
                return text.replace('FeedbackType.ERROR, "encode_when_connected"', 'FeedbackType.MAJOR_ERROR, "rebased_connected"')
            if path.name=="AbstractStargateEntity.java":
                return text.replace("recentFeedback = StargateInfo.Feedback.NONE.withInfo()", "recentFeedback = StargateInfo.Feedback.UNKNOWN_ERROR.withInfo()")
            return text
        with patch.object(feedback,"source",changed):
            lines,keys=feedback.generate(RESOURCES.parent/"java/net/povstalec/sgjourney/common")
        generated="\n".join(lines)
        self.assertIn('("message.sgjourney.stargate.error.rebased_connected","dark_red")',generated)
        self.assertIn("const FEEDBACK_DEFAULT:i32=1;",generated)
        self.assertIn("const FEEDBACK_IGNORED:i32=0;",generated)
        self.assertIn("message.sgjourney.stargate.error.rebased_connected",keys)

    def test_incoming_reset_preserves_source_defaults_after_java_changes(self):
        import stage_incoming_gate_reset as incoming
        read=incoming.source
        def changed(path):
            text=read(path)
            if path.name=="UniverseStargateEntity.java":
                return text.replace("waitTicks = 1;","waitTicks = 12;")
            return text
        java=RESOURCES.parent/"java/net/povstalec/sgjourney/common"
        with patch.object(incoming,"source",changed):
            result="\n".join(incoming.generate(java))
        self.assertIn('("sgjourney_universe_wait",ResetValue::Int(12))',result)
        self.assertIn('("wait_ticks",ResetValue::Int(0))',result)
        self.assertIn('"sgjourney:andromeda_stargate"',result)

    def test_upstream_new_row_is_reported(self):
        original = stage_pda.source
        def read(path):
            text = original(path)
            if path.name == "AbstractDHDEntity.java":
                text = text.replace("return status;", 'status.add(Component.translatable("info.sgjourney.future")); return status;')
            return text
        with tempfile.TemporaryDirectory() as tmp, patch.object(stage_pda, "source", read):
            report = stage_pda.stage(RESOURCES, Path(tmp))
            self.assertIn("Dhd/info.sgjourney.future", report["unhandled_status_rows"])

