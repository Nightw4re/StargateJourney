import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_gate_admin import stage


HERE = Path(__file__).resolve().parent
JAVA = HERE.parent / "src/main/java/net/povstalec/sgjourney"
ASSETS = HERE.parent / "src/main/resources/assets/sgjourney"


class GateAdminTests(unittest.TestCase):
    def test_registrations_bind_original_arguments_permissions_and_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp)
            report = stage(JAVA, ASSETS, pack)
            output = (pack / "src/gate_admin_generated.rs").read_text()
            self.assertEqual(set(report["handlers"]), {
                "getPrimaryStargate", "setPrimaryStargate", "unsetPrimaryStargate", "disconnectStargate"
            })
            self.assertEqual(set(report["deferred_commands"]), {"dialStargate"})
            self.assertEqual(output.count("permission:2"), 4)
            self.assertIn("settings primaryStargate set <dimension:id> <address:sgjourney:address_9_chevron>", output)
            self.assertIn("disconnect <stargate_address:sgjourney:address_9_chevron> <bypass:boolean>", output)
            self.assertIn('("message.sgjourney.command.stargate_not_found","dark_red")', output)

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_runtime_primary_guard_persistence_and_write_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp)
            stage(JAVA, ASSETS, pack)
            generated = (pack / "src/gate_admin_generated.rs").read_text()
            predicate = next(line for line in generated.splitlines() if "fn can_set_primary(" in line)
            registry = (HERE / "native-dev/src/gate_registry.rs").read_text()
            setter = registry.split("    pub(crate) fn set_primary_for_command", 1)[1].split("    pub(crate) fn primary_address", 1)[0]
            harness = r'''
use std::{collections::BTreeMap,sync::Mutex,cell::Cell};
mod gate_admin{PREDICATE}
#[derive(Clone,PartialEq,Debug)]enum AddressKind{NineChevron,Other}
#[derive(Clone,PartialEq,Debug)]struct Address(AddressKind,i32);
impl Address{fn kind(&self)->AddressKind{self.0.clone()}}
mod universe{pub struct R{pub id:String}pub fn route_dimension(d:&str)->Option<R>{Some(R{id:d.into()})}}
#[derive(Default)]struct Index{by_location:BTreeMap<String,()>,primary_by_region:BTreeMap<String,Address>,dirty:bool}
impl Index{fn encode(&self)->String{format!("{:?}",self.primary_by_region)}}
struct ConfigPath;impl ConfigPath{fn new(_:&str)->Result<Self,()>{Ok(Self)}}
const FILE:&str="stargates.tsv";
struct Disk{fail:Cell<bool>, writes:Cell<usize>}
impl Disk{fn write(&self,_:&ConfigPath,_:&[u8])->Result<(),()>{self.writes.set(self.writes.get()+1);if self.fail.get(){Err(())}else{Ok(())}}}
trait ServerHost{fn world_data_files(&self)->&Disk;}
impl ServerHost for Disk{fn world_data_files(&self)->&Disk{self}}
struct Registry(Mutex<Option<Index>>);
impl Registry{fn set_primary_for_commandSETTER}
fn main(){
 let a=Address(AddressKind::NineChevron,1);
 let b=Address(AddressKind::NineChevron,2);
 let r=Registry(Mutex::new(Some(Index::default())));
 let disk=Disk{fail:Cell::new(false),writes:Cell::new(0)};
 assert!(!r.set_primary_for_command(&disk,"x",Some(a.clone())));
 r.0.lock().unwrap().as_mut().unwrap().by_location.insert("x".into(),());
 assert!(!r.set_primary_for_command(&disk,"x",Some(Address(AddressKind::Other,1))));
 assert!(r.set_primary_for_command(&disk,"x",Some(a.clone())));
 assert!(!r.set_primary_for_command(&disk,"x",Some(a.clone())));
 assert_eq!(disk.writes.get(),1);
 disk.fail.set(true);
 r.0.lock().unwrap().as_mut().unwrap().dirty=true;
 assert!(!r.set_primary_for_command(&disk,"x",Some(b)));
 assert_eq!(r.0.lock().unwrap().as_ref().unwrap().primary_by_region["x"],a);
 assert!(!r.set_primary_for_command(&disk,"x",None));
 assert!(r.0.lock().unwrap().as_ref().unwrap().dirty);
 assert_eq!(r.0.lock().unwrap().as_ref().unwrap().primary_by_region["x"],a);
 disk.fail.set(false);
 assert!(r.set_primary_for_command(&disk,"x",None));
 assert!(r.set_primary_for_command(&disk,"x",None));
 assert!(r.0.lock().unwrap().as_ref().unwrap().primary_by_region.is_empty());
}
'''
            src = pack / "registry_test.rs"
            src.write_text(harness.replace("PREDICATE", predicate).replace("SETTER", setter))
            exe = pack / "registry_test.exe"
            subprocess.run(["rustc", "--edition=2024", str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_cold_dimension_and_completion_use_only_effective_worlds_and_original_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp)
            stage(JAVA, ASSETS, pack)
            admin = (HERE / "native-dev/src/gate_admin.rs").read_text()
            spec = admin[admin.index("#[derive"):admin.index("struct NineChevron")]
            permission = admin[admin.index("pub(super) fn dimension_permission"):admin.index("pub(crate) fn register_types")]
            dimensions = (HERE / "native-dev/src/dimension_commands.rs").read_text()
            resolver = dimensions[dimensions.index("fn effective_dimension_ids("):dimensions.index("pub(super) fn is_known")]
            harness = r'''
use std::collections::BTreeSet;
mod admin {
SPEC
PERMISSION
pub fn permitted(head:&str)->Option<u8>{dimension_permission(head)}
}
RESOLVER
fn main(){
    let ids=effective_dimension_ids(
        ["minecraft:overworld".to_owned()],["other:registered".to_owned()],&["sgjourney:abydos","sgjourney:disabled"],
        |id| matches!(id,"sgjourney:abydos"|"other:orphan"));
    assert_eq!(ids,BTreeSet::from(["minecraft:overworld".to_owned(),"other:registered".to_owned(),"sgjourney:abydos".to_owned()]));
    for op in ["get","set","unset"]{
        let path=format!("sgjourney stargateNetwork settings primaryStargate {op} ");
        assert_eq!(admin::permitted(&path),Some(2));
        assert_eq!(admin::permitted(&(path+"sgjourney:abydos ")),None);
    }
    assert_eq!(admin::permitted("sgjourney stargateNetwork disconnect "),None);
    assert_eq!(admin::permitted("some_other_command "),None);
}
'''
            src = pack / "src/cold.rs"
            src.write_text(harness.replace("SPEC", spec).replace("PERMISSION", permission).replace("RESOLVER", resolver))
            exe = pack / "cold.exe"
            subprocess.run(["rustc", "--edition=2024", "-Awarnings", str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


