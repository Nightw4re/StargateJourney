"""Exercise the same Rust placement transaction used by the native gate."""
from pathlib import Path
import json
import subprocess
import tempfile
import unittest


class GateAssembly(unittest.TestCase):
    def test_native_transaction(self):
        module = Path(__file__).with_name("native-dev") / "src/gate_assembly.rs"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            main = root / "tests.rs"
            main.write_text("#[path = " + json.dumps(module.resolve().as_posix()) + "]\nmod assembly;\n" + r"""
use assembly::{World, apply};

const BASE: ([i32;3], u8, u8) = ([0,0,0], 1, 2);
struct Level { states: [u8;24], fail: usize, after_write: bool, disturb: bool }
impl Level {
    fn new() -> Self {
        let mut states = [0;24];
        states[0] = 1;
        Self { states, fail: usize::MAX, after_write: false, disturb: false }
    }
    fn place(&mut self) -> Option<()> {
        apply(self, (1..24).map(|i| ([i,0,0],0,3)).collect(), BASE)
    }
}
impl World for Level {
    type State = u8;
    fn read(&self, pos: [i32;3]) -> Option<u8> { Some(self.states[pos[0] as usize]) }
    fn set(&mut self, pos: [i32;3], value:u8) -> bool {
        let i = pos[0] as usize;
        if i == self.fail && !self.after_write { return false }
        self.states[i] = value;
        if self.disturb && i == 0 && value == 2 { self.states[5] = 9; }
        i != self.fail
    }
    fn restore_failed(&self, pos:[i32;3]) { panic!("failed to restore {pos:?}") }
}
#[test]
fn clear_footprint_assembles_all_cells() {
    let mut level=Level::new();
    assert_eq!(level.place(),Some(()));
    assert_eq!(level.states[0],2);
    assert_eq!(level.states[1..],[3;23]);
}
#[test]
fn blocked_cell_preserves_the_obstacle_and_the_unassembled_base() {
    let mut level=Level::new(); level.states[15]=9;
    let original=level.states;
    assert_eq!(level.place(),None);
    assert_eq!(level.states,original);
}
#[test]
fn refused_writes_before_or_after_change_can_be_retried() {
    for i in 0..24 {
        for changed in [false,true] {
            let mut level=Level::new(); level.fail=i; level.after_write=changed;
            let original=level.states;
            assert_eq!(level.place(),None);
            assert_eq!(level.states,original);
            level.fail=usize::MAX;
            assert_eq!(level.place(),Some(()));
        }
    }
}
#[test]
fn neighbor_replacement_is_not_overwritten_during_rollback() {
    let mut level=Level::new(); level.disturb=true;
    let mut expected=level.states; expected[5]=9;
    assert_eq!(level.place(),None);
    assert_eq!(level.states,expected);
}
""", encoding="utf-8")
            exe = root / "assembly.exe"
            subprocess.run(["rustc", "--edition=2024", "--test", str(main), "-o", str(exe)], check=True)
            subprocess.run([str(exe), "--test-threads=1"], check=True)

