"""Source drift, signed Java timeout and the timer channels used by the three native displays."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_gate_open_time as timeout
import stage_interface_screen as interface

HERE = Path(__file__).resolve().parent
JAVA = HERE.parent / "src/main/java/net/povstalec/sgjourney"
COMMON = JAVA / "common"


class GateOpenTime(unittest.TestCase):
    def test_registered_units_and_source_drift(self):
        self.assertEqual(timeout.policy(COMMON), ("max_wormhole_open_time", 228, 10, 2**31 - 1))
        read_source = timeout.source
        with patch.object(timeout, "source", lambda p: read_source(p).replace(".get() * 20;", ".get() * 24;")):
            self.assertIn("wrapping_mul(24)", timeout.rules(COMMON))
        with patch.object(timeout, "source", lambda p: read_source(p).replace(
                "SGJourneyStargate.MAX_OPEN_TIME", "otherLimit") if p.name == "SpawnerStargate.java" else read_source(p)):
            with self.assertRaisesRegex(ValueError, "dispatch"):
                timeout.rules(COMMON)

    @unittest.skipUnless(os.environ.get("SGJ_JAVA2RUST") and shutil.which("rustc"), "requires java2rust and rustc")
    def test_timeout_after_restart_and_signed_menu_word_roundtrip(self):
        screen = (HERE/"native-dev/src/interface_screen.rs").read_text(encoding="utf-8")
        codec = screen[screen.index("pub(crate) fn words"):screen.index("pub(super) fn sync")]
        clock = screen[screen.index("pub(crate) fn time_range"):screen.index("fn hit(")]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/"src").mkdir()
            interface.stage(JAVA, out)
            visibility = next(s for s in (out/"src/interface_screen_generated.rs").read_text().splitlines()
                              if s.startswith("fn show_timer_max"))
            rust = out/"check.rs"
            with rust.open("wb") as stream:
                subprocess.run([os.environ["SGJ_JAVA2RUST"], COMMON/"sgjourney/ConnectionRules.java"],
                               stdout=stream, check=True, timeout=45)
            with rust.open("a", encoding="utf-8") as stream:
                stream.write("\n"+timeout.rules(COMMON)+"\n"+codec+"\n"+visibility+"\n"+clock)
                stream.write("""
fn time(n:i64)->String { n.to_string() }
#[test] fn restored_link_uses_configured_boundary() {
    let restored_ready_at=93456;
    for (seconds, expected) in [(10,200), (228,4560), (600,12000), (i32::MAX,-20)] {
        let limit=open_time_ticks(seconds);
        assert_eq!(limit, expected);
        let now=restored_ready_at+limit;
        assert!(!ConnectionRules::exceeds_open_time(now-restored_ready_at,limit));
        assert!(ConnectionRules::exceeds_open_time(now+1-restored_ready_at,limit));
        let mut slots=vec![0;26];
        slots[24]=2; slots[25]=1;
        assert_eq!(slots.get(26..).and_then(|tail|number(tail,0)),None);
        slots.extend(words(limit));
        assert_eq!(slots[24..26],[2,1]);
        assert_eq!(number(&slots[26..],0),Some(limit));
        let drawer=[17,9,limit].into_iter().flat_map(words).collect::<Vec<_>>();
        assert_eq!(number(&drawer,0),Some(17));
        assert_eq!(number(&drawer,1),Some(9));
        assert_eq!(number(&drawer,2),Some(limit));
        assert_eq!(time_range(17,limit), if limit>0 {format!("17/{limit}")} else {"17".into()});
    }
}
""")
            exe = out/("check.exe" if os.name == "nt" else "check")
            subprocess.run(["rustc", "--edition=2021", "--test", "-Awarnings", rust, "-o", exe],
                           check=True, timeout=60)
            subprocess.run([exe], check=True, timeout=15)

