"""Run the native packet and inventory-edit preparation against generated Java list rules."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from stage_crystal_memory import stage


ROOT = Path(__file__).resolve().parents[1]
RUST = ROOT / "horizon/native-dev/src"


class MemoryEditBoundary(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "standalone Rust compiler is unavailable")
    def test_actual_server_edit_preparation(self):
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            stage(ROOT, out)
            for filename in ("crystal_memory_edit.rs", "crystal_memory_packet.rs"):
                shutil.copyfile(RUST / filename, out / "src" / filename)
            source = out / "src/server_tests.rs"
            source.write_text(HARNESS, encoding="utf-8")
            binary = out / ("edit_tests.exe" if os.name == "nt" else "edit_tests")
            for cmd in (["rustc", "--edition=2021", "--test", "-A", "dead_code", str(source), "-o", str(binary)],
                        [str(binary), "--test-threads=1"]):
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


HARNESS = r'''
mod crystal_memory { include!("crystal_memory_generated.rs"); }
#[path = "crystal_memory_packet.rs"] mod packet;
#[path = "crystal_memory_edit.rs"] mod edit;
use packet::{MemoryAction::*, MemoryAction, Request};

fn request(hand: bool, action: MemoryAction) -> Request {
    packet::decode(&packet::encode(41, 5, hand, action).unwrap()).unwrap()
}

fn changed(r: &Request, before: &[String], resolved: Option<String>) -> Option<Vec<String>> {
    edit::prepare(r, before.to_vec(), 2, resolved, |row, name| *row=name.to_owned())
}

#[test]
fn replay_old_revision_and_reopened_menu_are_rejected() {
    let r=request(true, Delete(0));
    assert!(edit::current(&r,41,5));
    assert!(!edit::current(&r,41,6));
    assert!(!edit::current(&r,42,5));
}

#[test]
fn failed_full_save_and_bad_indices_leave_original_slots_intact() {
    let before=["A".to_string(),"B".to_string()];
    for op in [Coordinates("Z".into()), Transporter("Z".into()), Delete(9),
               Move(0,0), Move(0,2), Rename(9,"bad".into())] {
        assert!(changed(&request(false, op), &before, Some("new".into())).is_none());
    }
    assert_eq!(before, ["A","B"]);
}

#[test]
fn copy_keeps_the_selected_entry_through_an_intervening_rename() {
    let mut source = vec!["old name".to_string()];
    let (hand, index, entry) = crystal_memory::copy_entry(&source, true, 0).unwrap();
    source[0] = "new name".into();
    let paste = request(false, Paste { source_hand:hand, source:index, target:None });
    assert_eq!(changed(&paste, &[], Some(entry)).unwrap(), ["old name"]);
    assert_eq!(source, ["new name"]);
    assert!(crystal_memory::copy_entry(&source, false, 1).is_none());
}

#[test]
fn copying_never_consumes_the_other_crystal() {
    let source=["X".to_string()];
    let before=["A".to_string(),"B".to_string()];
    let paste=|target| request(false, Paste{source_hand:true, source:0, target});
    assert_eq!(changed(&paste(Some(1)), &before, Some(source[0].clone())).unwrap(), ["A","X"]);
    // Original pasteNewEntry forces the write and drops only the last entry at capacity.
    assert_eq!(changed(&paste(None), &before, Some(source[0].clone())).unwrap(), ["X","A"]);
    assert!(changed(&paste(Some(8)), &before, Some(source[0].clone())).is_none());
    assert!(changed(&paste(None), &before, None).is_none());
    assert!(changed(&request(true, Paste{source_hand:true,source:0,target:Some(0)}), &before, Some("X".into())).is_none());
    assert_eq!(before, ["A","B"]);
    assert_eq!(source, ["X"]);
}

#[test]
fn valid_edits_return_a_single_replacement_without_touching_input() {
    let before=["A".to_string(),"B".to_string()];
    assert_eq!(changed(&request(true, Rename(1,"C".into())), &before,None).unwrap(), ["A","C"]);
    assert_eq!(changed(&request(true, Move(0,1)), &before,None).unwrap(), ["B","A"]);
    assert_eq!(changed(&request(true, Delete(0)), &before,None).unwrap(), ["B"]);
    assert_eq!(before, ["A","B"]);
}
'''

