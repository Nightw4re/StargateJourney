"""Exercise the ticket area and two-way transfer actually used by the ring adapter."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).with_name("native-dev") / "src"


class RingWorldBoundary(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "standalone Rust compiler unavailable")
    def test_persistent_endpoint_areas_and_exchange(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            for name in ("ring_ticket_area", "ring_exchange"):
                shutil.copyfile(SOURCE / (name + ".rs"), output / (name + ".rs"))
            tests = output / "main.rs"
            tests.write_text("""
mod ring_ticket_area;
mod ring_exchange;
#[test]
fn every_intersecting_chunk_in_each_world_can_be_recovered_by_its_local_owner() {
    use std::collections::BTreeSet;
    let bounds = [-1,0,-1,2,3,2];
    assert_eq!(ring_ticket_area::chunks([0,60,0],bounds), BTreeSet::from([[-1,-1],[-1,0],[0,-1],[0,0]]));
    assert_eq!(ring_ticket_area::chunks([7,-64,7],bounds), BTreeSet::from([[0,0]]));
    assert_eq!(ring_ticket_area::chunks([-17,0,31],bounds), BTreeSet::from([[-2,1],[-1,1],[-2,2],[-1,2]]));
}
#[test]
fn captured_both_directions_before_moving_and_no_retry_of_refused_entities() {
    let origin = [0.5,0.0,0.25];
    let peer = [0.1,0.1,0.2];
    let mut moves = vec![];
    let failed = ring_exchange::visit(vec![(1,origin),(2,origin)],vec![(3,peer),(2,peer)],
        "destination","source",|id,relative,world| { moves.push((id,relative,world)); id != 2 });
    assert_eq!(moves,vec![(1,origin,"destination"),(2,origin,"destination"),(3,peer,"source")]);
    assert_eq!(failed,1);
}
""", encoding="utf-8")
            binary = output / "checks.exe"
            subprocess.run(["rustc", "--edition=2021", "--test", str(tests), "-o", str(binary)], check=True)
            subprocess.run([binary, "--test-threads=1"], check=True)
