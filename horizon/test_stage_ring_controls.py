"""Test the exact generated ring panel rules without client or engine startup."""
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import subprocess
import unittest

from stage_ring_controls import extract, generate

ROOT = Path(__file__).resolve().parent
MAIN = ROOT.parent / "src/main"
JAVA = MAIN / "java/net/povstalec/sgjourney"
PANEL = (JAVA / "common/block_entities/transporter_controller/GoauldRingPanelEntity.java").read_text(encoding="utf-8")
BUTTONS = (JAVA / "common/misc/TransporterControllerButton.java").read_text(encoding="utf-8")
LOCATOR = (JAVA / "common/misc/LocatorHelper.java").read_text(encoding="utf-8")


class TransportCrystalPages(unittest.TestCase):
    def test_source_mutation_and_changed_region_predicate(self):
        self.assertEqual(extract(PANEL.replace("i + start + 1","i + start + 2"), BUTTONS, LOCATOR)["offset"],2)
        with self.assertRaisesRegex(ValueError,"operation"):
            extract(PANEL.replace("transporter.allowInterdimensionalTransport()", "true"), BUTTONS, LOCATOR)
        with self.assertRaisesRegex(ValueError,"operation"):
            extract(PANEL,BUTTONS,LOCATOR.replace(".filter(filter).toList()", ".toList()"))

    @unittest.skipUnless(shutil.which("rustc"),"Rust compiler unavailable")
    def test_persisted_discovery_upgrades_legacy_index_without_moving_ids(self):
        identity = (ROOT / "native-dev/src/ring_identity.rs").read_text(encoding="utf-8")
        declarations = identity[identity.index("pub(crate) type Id"):identity.index("pub(crate) fn clear")]
        with TemporaryDirectory() as temp:
            path = Path(temp)
            main = path / "test.rs"
            main.write_text("""
mod saved {
use std::collections::{BTreeSet,BTreeMap};
use std::sync::Mutex;
use std::fmt::Write;
type Pos = [i32;3];
struct Rules;
impl Rules {
    const FULL_ID_LENGTH: usize = 7;
    fn accepts_symbol(n:i32)->bool {(1..=8).contains(&n)}
}
struct Identifier;
impl Identifier {fn parse(s:&str)->Result<&str,()> {Ok(s)}}
""" + declarations + r"""
#[test] fn upgrade_and_restore() {
    let coordinates = [1,-2,3];
    let legacy = "sgjourney-transporters-v1\nsgjourney:remote\t1\t-2\t3\t1,2,3,4,5,6,7\t1\t4,8\n";
    let mut index = Index::decode(legacy).unwrap();
    let mut observed = index.get("sgjourney:remote",coordinates).unwrap().clone();
    assert!(observed.restricted);
    assert!(!observed.interdimensional);
    assert_eq!(observed.scale_bits,None);
    observed.interdimensional=true;
    observed.scale_bits=Some(8.0f64.to_bits());
    index.insert("sgjourney:remote",coordinates,observed.clone());
    let encoded = index.encode();
    let restored = Index::decode(&encoded).unwrap();
    assert!(restored.get("sgjourney:remote",coordinates)==Some(&observed));
    assert_eq!(restored.ids.get(&[1,2,3,4,5,6,7]),Some(&("sgjourney:remote".into(),coordinates)));
    assert!(Index::decode(&encoded.replace(&8.0f64.to_bits().to_string(), &f64::NAN.to_bits().to_string())).is_none());
}
}
""",encoding="utf-8")
            binary = path / "registry.exe"
            subprocess.run(["rustc","--edition=2024","-Awarnings","--test",str(main),"-o",str(binary)],check=True)
            subprocess.run([binary,"--test-threads=1"],check=True)

    @unittest.skipUnless(shutil.which("rustc"),"Rust compiler unavailable")
    def test_generated_input_and_one_nearest_eligible_device_per_dimension(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "src").mkdir()
            generate(path, JAVA, MAIN / "resources/assets/sgjourney", 6, PANEL, BUTTONS)
            shutil.copyfile(ROOT / "native-dev/src/ring_region_selection.rs", path / "src/ring_region_selection.rs")
            main = path / "src/test.rs"
            main.write_text("""
mod ring_controls_generated;
mod ring_region_selection;
#[test]
fn manual_entry() {
    use ring_controls_generated::*;
    let values:Vec<_> = [false,true].into_iter().flat_map(|page|(0..WIDTH_INDEX).map(move|i|symbol(page,i))).collect();
    assert_eq!(values,vec![1,2,3,4,5,6,7,8]);
    let (id,n) = append([0;3],0,8);
    let (id,n) = append(id,n,8);
    let (id,n) = append(id,n,1);
    assert_eq!((id,n),([8,8,1],3));
    assert_eq!(append(id,n,3),(id,n));
}
#[test]
fn nearest_per_dimension_sorted() {
    let rows = vec![(44.0,"a".into(),10),(15.0,"b".into(),20),(2.0,"a".into(),30),(32.0,"b".into(),40)];
    assert_eq!(ring_region_selection::nearest(rows),vec![30,20]);
}
""",encoding="utf-8")
            executable = path / "rules.exe"
            subprocess.run(["rustc","--edition=2024","--test","-Awarnings",str(main),"-o",str(executable)],check=True)
            subprocess.run([executable,"--test-threads=1"],check=True)
