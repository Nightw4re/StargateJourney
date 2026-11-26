"""Exercise the actual snapshot validation used by the ring panel on the server."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


class RingClickRegression(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "standalone Rust compiler unavailable")
    def test_delayed_clicks_replays_and_different_panel_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            shutil.copyfile(SCRIPTS / "native-dev/src/ring_panel_click.rs", temp / "click.rs")
            rust = temp / "test.rs"
            rust.write_text('''
mod click;
use click::{consume,encode,revision};

#[test]
fn editing_crystal_rejects_the_old_visible_target() {
    let old = revision();
    let mut current = revision();
    let rows = [Some("new target"),None];
    assert_eq!(consume(&mut current,&encode(old,0),&rows),None);
    let disabled = encode(current,1);
    assert_eq!(consume(&mut current,&disabled,&rows),None);
}
#[test]
fn sessions_do_not_share_valid_tokens_and_each_press_is_single_use() {
    let mut mine = revision();
    let mut theirs = revision();
    let packet = encode(mine,0);
    let targets = [Some([4,8,15])];
    assert_eq!(consume(&mut theirs,&packet,&targets),None);
    assert_eq!(consume(&mut mine,&packet,&targets),Some((0,[4,8,15])));
    assert_eq!(consume(&mut mine,&packet,&targets),None);
    let mut reopened = revision();
    assert_eq!(consume(&mut reopened,&packet,&targets),None);
}
#[test]
fn malformed_truncated_and_out_of_range_leave_the_snapshot_intact() {
    let initial = revision();
    let mut current = initial;
    for packet in [vec![], vec![0;6], encode(initial,254)] {
        assert_eq!(consume(&mut current,&packet,&[Some(42)]),None);
        assert_eq!(current,initial);
    }
}
''', encoding="utf-8")
            exe = temp / "ring_click.exe"
            for command in (["rustc", "--edition=2021", "--test", str(rust), "-o", str(exe)], [str(exe)]):
                result = subprocess.run(command, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)

