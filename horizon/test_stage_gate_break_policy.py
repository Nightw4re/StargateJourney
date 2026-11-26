"""Guard source rebases against the order of connected and cover mining rules."""
import tempfile
import unittest
from pathlib import Path

from stage_gate_break_policy import policy, rules

COMMON = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"


class GateBreakPolicy(unittest.TestCase):
    def test_java_field_registration_and_connection_predicate_are_regenerated(self):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder)
            state = copy/"blockstates/StargateBlockState.java"
            state.parent.mkdir()
            original = (COMMON/state.relative_to(copy)).read_text(encoding="utf8")
            state.write_text(original.replace("!CommonStargateConfig.can_break_connected_stargate",
                                              "CommonStargateConfig.alternate_guard")
                                     .replace("if(state.isConnected())", "if(!state.isConnected())"), encoding="utf8")
            config = copy/"config/CommonStargateConfig.java"
            config.parent.mkdir()
            config.write_text('alternate_guard = server.define("server.new_setting", true);')
            self.assertEqual(policy(copy), ("new_setting", True))
            self.assertIn("allow && !connected", rules(copy))
            state.write_text(original.replace("return -1.0F;", "return 2.0F;", 1), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "before cover selection"):
                rules(copy)
            anchor = "if(destroySpeed == -1.0F)"
            self.assertIn(anchor, original)
            state.write_text(original.replace(anchor, "if(destroySpeed == 3.0F)"), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "mining progress"):
                rules(copy)

