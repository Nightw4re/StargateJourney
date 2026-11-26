import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch
import stage_dhd_memory as history
from stage_mesh import source
from stage_dhd_memory import feedback_ordinals, stage

PROJECT = Path(__file__).resolve().parents[1]


class DhdHistoryConversion(unittest.TestCase):
    def test_skippable_attempts_follow_java_severity_and_regional_loop(self):
        common = PROJECT / "src/main/java/net/povstalec/sgjourney/common/sgjourney"
        info = source(common / "StargateInfo.java")
        dialing = source(common / "Dialing.java")
        ordinals = feedback_ordinals(info)
        self.assertIn(ordinals["TARGET_RESTRICTED"], history.skippable_feedback(info, dialing))
        self.assertNotIn(ordinals["ALREADY_CONNECTED"], history.skippable_feedback(info, dialing))
        changed = info.replace("TARGET_RESTRICTED(-17, FeedbackType.SKIPPABLE_ERROR",
                               "TARGET_RESTRICTED(-17, FeedbackType.MAJOR_ERROR")
        self.assertNotIn(ordinals["TARGET_RESTRICTED"], history.skippable_feedback(changed, dialing))
        with self.assertRaisesRegex(ValueError, "retry policy"):
            history.skippable_feedback(info, dialing.replace("!feedback.feedback().isSkippable()",
                                                             "feedback.feedback().isError()", 1))

    def test_ordinals_are_not_status_codes_and_shift_after_insertion(self):
        java = 'enum Feedback { NONE(0, FeedbackType.INFO, "none"), BUSY(-8, FeedbackType.ERROR, "busy"); }'
        self.assertEqual(feedback_ordinals(java)["BUSY"], 1)
        changed = java.replace(' BUSY(', ' NEW(73, FeedbackType.INFO, "new"), BUSY(')
        self.assertEqual(feedback_ordinals(changed)["BUSY"], 2)
        with self.assertRaisesRegex(ValueError, "enum member"):
            feedback_ordinals(java.replace('FeedbackType.ERROR','newStatus()'))

    def test_system_wide_policy_key_default_and_feedback_follow_the_network(self):
        common = PROJECT / "src/main/java/net/povstalec/sgjourney/common"
        def read(path):
            text = source(path)
            if path.name == "CommonStargateConfig.java":
                text = text.replace('server.allow_system_wide_connections", true','server.same_system", false')
            if path.name == "StargateNetwork.java":
                text = text.replace("Feedback.INVALID_SYSTEM_WIDE_CONNECTION.withInfo()", "Feedback.INVALID_ADDRESS.withInfo()")
            return text
        with patch.object(history,"source",read):
            key, default, feedback, message, _ = history.system_policy(common)
            self.assertEqual((key,default,feedback),("same_system","false","INVALID_ADDRESS"))
            self.assertTrue(message.endswith(".invalid_address"))
            with tempfile.TemporaryDirectory() as folder:
                toml, out = Path(folder)/"common.toml", Path(folder)/"policy.tsv"
                toml.write_text("[server]\nsame_system = false\n")
                history.import_policy(common,toml,out)
                self.assertEqual(out.read_text(),"same_system\tfalse\n")
                with self.assertRaises(FileExistsError):
                    history.import_policy(common,toml,out)

    def test_upgrade_key_follows_java_and_is_optional_for_legacy_world_files(self):
        common = PROJECT / "src/main/java/net/povstalec/sgjourney/common"
        read = history.source
        def rebased(path):
            text = read(path)
            return text.replace("server.enable_classic_stargate_upgrades", "server.allow_rebuild") if path.name=="CommonStargateConfig.java" else text
        with tempfile.TemporaryDirectory() as folder, patch.object(history,"source",rebased):
            base = Path(folder)
            config = base/"sgjourney-common.toml"
            settings = base/"stargate-system-policy.tsv"
            config.write_text("[server]\nallow_rebuild = false\n")
            history.import_policy(common,config,settings)
            self.assertEqual(settings.read_text(),"allow_rebuild\tfalse\n")
            config.write_text('[server]\nallow_rebuild = "false"\n')
            with self.assertRaisesRegex(ValueError,"boolean"):
                history.import_policy(common,config,base/"invalid.tsv")
            self.assertFalse((base/"invalid.tsv").exists())

    def test_actual_disconnect_policy_and_legacy_world_config(self):
        import os
        import shutil
        import subprocess
        if not shutil.which("rustc"):
            self.skipTest("standalone Rust compiler unavailable")
        common = PROJECT / "src/main/java/net/povstalec/sgjourney/common"
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory)
            report = stage(PROJECT, dest)
            self.assertNotIn("Horizon-only", " ".join(report["deferred_history"]))
            self.assertEqual(len(report["native_preparation_diagnostics"]), 2)
            ordinals = feedback_ordinals(source(common / "sgjourney/StargateInfo.java"))
            actual = (PROJECT / "horizon/native-dev/src/stargate_policy.rs").read_text()
            settings = actual[actual.index("#[derive(Clone, Copy, Debug, Eq, PartialEq)]"):
                              actual.index("#[derive(mod_api::PayloadCodec)]")]
            decoder = actual[actual.index("fn decode("):actual.index("pub(crate) fn load(")]
            test = dest / "check.rs"
            prelude = """
extern crate self as policy;
use std::{collections::BTreeSet, sync::RwLock};
mod wormhole_rules {
    pub struct WormholeRules;
    impl WormholeRules {
        pub fn allows_travel(_: bool, _: bool, _: bool) -> bool {
            unreachable!("This fixture checks the settings decoder");
        }
    }
}
"""
            test.write_text(prelude + (dest / report["generatedModule"]).read_text() + settings + decoder + """
fn main() {
    assert_eq!(disconnect_denial(false,false,0),Some(SIDE));
    assert_eq!(disconnect_denial(false,false,50),Some(SIDE));
    assert_eq!(disconnect_denial(false,true,0),Some(FORMING));
    assert_eq!(disconnect_denial(true,false,-5),Some(FORMING));
    assert_eq!(disconnect_denial(true,false,0),Some(FORMING));
    assert_eq!(disconnect_denial(false,true,1),None);
    assert_eq!(disconnect_denial(true,false,1),None);
    let cfg=decode(&format!("{SYSTEM_WIDE_KEY}\ttrue")).unwrap();
    assert_eq!(cfg,Settings { system:true, ..DEFAULT });
    assert!(!decode(&format!("{REDSTONE_KEY}\\tfalse")).unwrap().redstone);
    assert!(decode(&format!("{REDSTONE_KEY}\\ttrue")).unwrap().redstone);
    assert!(!decode(&format!("{KAWOOSH_LIVING_KEY}\\tfalse")).unwrap().kawoosh_living);
    assert!(!decode(&format!("{KAWOOSH_BLOCKS_KEY}\\tfalse")).unwrap().kawoosh_blocks);
    assert!(decode(&format!("{BOTH_ENDS_KEY}\ttrue")).unwrap().both_ends);
    let cfg = decode(&format!("{RETURN_MODE_KEY}\\tENABLED\\n{REVERSE_DEATH_KEY}\\tfalse")).unwrap();
    assert_eq!(cfg.return_mode, ReturnMode::Enabled);
    assert!(!cfg.reverse_death);
    assert!(decode(&format!("{RETURN_MODE_KEY}\\tyes")).is_none());
    assert!(decode(&format!("{BOTH_ENDS_KEY}\ttrue\n{BOTH_ENDS_KEY}\tfalse")).is_none());
}""".replace("Some(SIDE)", f"Some({ordinals['WRONG_DISCONNECT_SIDE']})")
                .replace("Some(FORMING)", f"Some({ordinals['CONNECTION_FORMING']})"), encoding="utf8")
            binary = dest / ("disconnect.exe" if os.name == "nt" else "disconnect")
            subprocess.run(["rustc", "--edition=2021", "-A", "dead_code", str(test), "-o", str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True)
            config = dest / "common.toml"
            config.write_text('[server]\nend_connection_from_both_ends = true\ntwo_way_wormholes = "enabled"\n'
                              'reverse_wormhole_kills = false\nmax_obstructive_blocks = 8\n'
                              'max_obstructive_blocks_tollan = 5\nmax_wormhole_open_time = 40\n'
                              'universe_fast_rotation = false\nuniverse_stargate_best_direction = true\n'
                              'enable_address_choice = true\n')
            history.import_policy(common, config, dest / "policy.tsv")
            self.assertEqual((dest / "policy.tsv").read_text(), "end_connection_from_both_ends\ttrue\n"
                             "reverse_wormhole_kills\tfalse\nuniverse_fast_rotation\tfalse\n"
                             "universe_stargate_best_direction\ttrue\nenable_address_choice\ttrue\n"
                             "two_way_wormholes\tENABLED\n"
                             "max_obstructive_blocks\t8\nmax_obstructive_blocks_tollan\t5\n"
                             "max_wormhole_open_time\t40\n")
            config.write_text("[server]\nmax_wormhole_open_time = 9\n")
            with self.assertRaisesRegex(ValueError, "integer from 10 to 2147483647"):
                history.import_policy(common, config, dest / "invalid.tsv")
            config.write_text("[server]\nmax_obstructive_blocks_tollan = 17\n")
            with self.assertRaisesRegex(ValueError, "integer from 1 to 16"):
                history.import_policy(common, config, dest / "invalid.tsv")

    def test_original_gate_outcomes_and_cache_slot_range(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory)
            report = stage(PROJECT,dest)
            self.assertEqual(report["slots"],list(range(1,9)))
            ordinals = report["feedbackOrdinals"]
            self.assertEqual(ordinals["INVALID_ADDRESS"],10)
            self.assertEqual(ordinals["ALREADY_CONNECTED"],16)
            originals = feedback_ordinals(source(PROJECT / "src/main/java/net/povstalec/sgjourney/common/sgjourney/StargateInfo.java"))
            for key in ("SELF_RESTRICTED", "TARGET_RESTRICTED", "SAME_SYSTEM_DIAL", "INVALID_8_CHEVRON_ADDRESS"):
                self.assertEqual(ordinals[key], originals[key])
            output = (dest / report["generatedModule"]).read_text()
            self.assertIn('pub const ALLOW_SYSTEM_WIDE_DEFAULT:bool=true;',output)
            self.assertIn('pub const OK_SYSTEM_WIDE: i32 = 6;',output)
            self.assertIn('pub const RESULT: &str = "stargate_connection_result";',output)

