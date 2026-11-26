"""Check the exact UI/server memory payload without linking Horizon."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_crystal_memory import stage


HERE = Path(__file__).resolve().parent


@unittest.skipUnless(shutil.which("rustc"), "rustc required for memory protocol tests")
class CrystalMemoryRequests(unittest.TestCase):
    def test_roundtrip_and_malformed_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            stage(HERE.parent, directory)
            source = directory / "src"
            shutil.copyfile(HERE / "native-dev/src/crystal_memory_packet.rs", source / "packet.rs")
            (source / "check.rs").write_text(r'''
#[allow(dead_code)]
mod crystal_memory { include!("crystal_memory_generated.rs"); }
mod packet;
use packet::{encode, decode, MemoryAction::*};

#[test]
fn every_action_roundtrips_both_slots() {
    let actions = [Rename(0, "Země".into()), Delete(4), Move(5,4),
        Paste { source_hand: true, source: 2, target: None },
        Paste { source_hand: false, source: 4, target: Some(0) },
        Coordinates(String::new()), Transporter("A".into()), Copy(3), StopCopy];
    for src in actions {
        for hand in [true,false] {
            let packet = encode(123, 70, hand, src.clone()).unwrap();
            let request = decode(&packet).unwrap();
            assert_eq!(request.token, 123);
            assert_eq!(request.revision, 70);
            assert_eq!(request.hand, hand);
            assert_eq!(request.action, src);
        }
    }
}
#[test]
fn reject_invalid_lengths_flags_and_names() {
    let mut req = encode(1, 2, true, Move(3,2)).unwrap();
    for size in 0..req.len() { assert!(decode(&req[..size]).is_none()); }
    req.push(0);
    assert!(decode(&req).is_none());
    req.pop();
    req[5] = 2;
    assert!(decode(&req).is_none());
    let long = "😀".repeat(crystal_memory::SAVE_NAME_LIMIT);
    let req = encode(1, 0, false, Coordinates(long)).unwrap();
    assert!(decode(&req).is_none());
    let mut req = encode(1, 0, false, Coordinates(String::new())).unwrap();
    req.push(255);
    assert!(decode(&req).is_none());
}
''', encoding="utf-8")
            binary = directory / ("check.exe" if os.name == "nt" else "check")
            subprocess.run(["rustc", "--edition=2021", "--test", str(source / "check.rs"), "-o", str(binary)],
                           check=True, timeout=60, capture_output=True)
            subprocess.run([str(binary)], check=True, timeout=30, capture_output=True)

