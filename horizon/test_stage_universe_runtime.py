"""Regenerate the Java sampler and run Universe address, collision and persistence tests."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_ring_history import generate as generate_ring_history
from stage_ring_route import generate_route
from test_stage_universe import universe,MAIN
from test_stage_engraving import SDK,COMPILER

H=Path(__file__).resolve().parent
COMMON=MAIN/"java/net/povstalec/sgjourney/common"
MODULES='''#[path="address_rules.rs"]mod generated;
mod address_generation_rules;mod address;mod common_config;mod universe;
mod unity_growth {
    pub enum AddressRegionBinding {StockOrSaved, SavedOnly, Override(Option<String>)}
    pub fn address_region(_: &str) -> AddressRegionBinding {AddressRegionBinding::StockOrSaved}
}
'''
LIVE_STUB = """
#[derive(Clone)] pub(super) struct Galaxy { pub(super) origin_table: Option<String> }
pub(super) struct Region {
    pub(super) name: String, pub(super) origin: Option<String>, pub(super) symbols: Option<String>,
}
#[derive(Default)] pub(super) struct Definitions;
impl Definitions {
    pub(super) fn galaxies(&self) -> impl Iterator<Item=(&String,&Galaxy)> { std::iter::empty() }
    pub(super) fn resolved_regions<'a>(&'a self, _: bool, _: Option<i64>,
        _: impl Iterator<Item=(&'a str,&'a str,&'a [u8])>,
    ) -> Vec<(&'a str, &'a Region, Vec<(&'a str, Vec<u8>)>)> { Vec::new() }
}
pub(super) fn register(_: &mut mod_api::AddServerReloadListenersEvent<'_>) {}
pub(super) fn active(_: &dyn mod_api::ServerHost) -> Option<std::sync::Arc<Definitions>> {None}
"""
MOCK="""
extern crate self as mod_api;
pub struct AddServerReloadListenersEvent<'a>(&'a());
#[derive(Debug)]pub enum ConfigFileError{NotFound,Other}
#[derive(Debug)]pub struct ConfigPath(String);
impl ConfigPath{pub fn new(path:&str)->Option<Self>{Some(Self(path.into()))}}
pub trait Files{
    fn read(&self,path:&ConfigPath)->Result<Vec<u8>,ConfigFileError>;
    fn write(&self,path:&ConfigPath,bytes:&[u8])->Result<(),ConfigFileError>;
}
pub struct Level;
impl Level{pub fn seed(&self,_:&dyn ServerHost)->Option<i64>{Some(12345)}}
pub trait Host{
    fn config_files(&self)->&dyn Files;
}
pub trait ServerHost: Host{
    fn world_data_files(&self)->&dyn Files;
    fn level(&self,_:&str)->Option<Level>{Some(Level)}
}
"""
RING_ROUTE = """
mod transporter_rules;
mod ring_route {
    mod source { include!("src/ring_route_generated.rs"); }
    pub(crate) mod history { include!("src/ring_history_generated.rs"); }
}
"""

class ResolvedRegions(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("SGJ_JAVA2RUST") and shutil.which("rustc"),"Rust translator required")
    def test_initialized_addresses_and_installed_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            universe.generate(MAIN/"resources/data",COMMON,p/"universe_generated.rs")
            generate_ring_history(COMMON.parent, p)
            generate_route(COMMON.parent, p)
            for rust,java in [("address_rules","AddressRules"),("address_generation_rules","AddressGenerationRules"),
                              ("transporter_rules","TransporterRules")]:
                with (p/f"{rust}.rs").open("wb") as out:
                    subprocess.run([os.environ["SGJ_JAVA2RUST"],COMMON/f"sgjourney/{java}.java"],stdout=out,check=True,timeout=30)
            for src in [H/"crates/sgjourney-address/src/address.rs", H/"native-dev/src/universe.rs",H/"native-dev/src/universe_regions.rs",H/"native-dev/src/universe_settings.rs",H/"native-dev/src/common_config.rs"]:
                shutil.copy(src,p/src.name)
            live = p/"universe_live_regions.rs"
            live.write_text(LIVE_STUB, encoding="utf-8")
            harness=p/"harness.rs"
            harness.write_text(MOCK+MODULES+RING_ROUTE+"""
#[test] fn universe_save_uses_the_existing_world_file_and_preserves_corruption(){
    use std::cell::RefCell;
    struct World(RefCell<std::collections::BTreeMap<String,Vec<u8>>>,std::cell::Cell<bool>);
    impl Files for World {
        fn read(&self,p:&ConfigPath)->Result<Vec<u8>,ConfigFileError>{self.0.borrow().get(&p.0).cloned().ok_or(ConfigFileError::NotFound)}
        fn write(&self,p:&ConfigPath,bytes:&[u8])->Result<(),ConfigFileError>{if self.1.get(){return Err(ConfigFileError::Other)}self.0.borrow_mut().insert(p.0.clone(),bytes.into());Ok(())}
    }
    impl Host for World{fn config_files(&self)->&dyn Files{self}}
    impl ServerHost for World{fn world_data_files(&self)->&dyn Files{self}}
    let file="universe-address-regions.tsv";
    let world=World(RefCell::new(Default::default()),false.into());
    world.0.borrow_mut().insert(
        "stargatejourney_dev/stargate-network-common.tsv".into(),
        b"disable_dhd_preference\\ttrue\\nallow_interstellar_8_chevron_addresses\\ttrue\\nprimary_stargate\\ttrue\\n".to_vec()
    );
    universe::load(&world);
    assert!(universe::settings().disable_dhd_preference);
    assert!(universe::settings().allow_interstellar_8_chevron_addresses);
    assert!(universe::settings().primary_stargate);
    assert!(universe::change_setting(&world,3,false));
    universe::clear();universe::load(&world);
    assert!(!universe::settings().primary_stargate);
    assert!(universe::settings().disable_dhd_preference);
    universe::load(&world);
    let bytes=world.0.borrow()[file].clone();
    assert!(bytes.len()>100);
    let r=universe::region_for_dimension_template("sgjourney:abydos").unwrap();
    let address=universe::resolved_address(r,None).unwrap();
    assert!(universe::change_setting(&world,0,true));
    assert!(universe::change_setting(&world,2,true));
    assert!(universe::change_setting(&world,3,true));
    universe::clear();universe::load(&world);
    let settings=universe::settings();
    assert!(settings.randomize_addresses && settings.random_addresses_from_seed && settings.primary_stargate);
    assert_eq!(universe::resolved_address(r,None),Some(address));
    assert_eq!(world.0.borrow()[file],bytes);
    let original_save=b"sgjourney-regions-v2\\nextra:terra\\t\\t31,30,29,28,27,26,25\\nextra:terra\\tsgjourney:milky_way\\t31,30,29,28,27,26\\n@dimension\\tsgjourney:abydos\\textra:terra\\n";
    world.0.borrow_mut().insert(file.into(),original_save.to_vec());
    universe::load(&world);
    let imported=universe::route_dimension("sgjourney:abydos").unwrap();
    assert_eq!(imported.id,"extra:terra");
    assert!(universe::region_for_dimension_template("sgjourney:abydos").is_none());
    let local=universe::route_dimension("minecraft:overworld").unwrap();
    assert!(local.shares_galaxy(&imported));
    assert_eq!(universe::find_route(&local,&[31,30,29,28,27,26,0],false).unwrap().id,imported.id);
    assert_eq!(universe::find_route(&local,&[31,30,29,28,27,26,25,0],true).unwrap().id,imported.id);
    assert!(universe::describe_address_templates("minecraft:overworld","sgjourney:abydos",true)[0].contains("-31-30-29-28-27-26-25-0-"));
    universe::clear();universe::load(&world);
    assert_eq!(universe::route_dimension("sgjourney:abydos").unwrap().id,"extra:terra");
    world.0.borrow_mut().insert(file.into(),b"damaged-save".to_vec());
    universe::load(&world);
    assert_eq!(world.0.borrow()[file],b"damaged-save");
    assert!(universe::resolved_address(r,None).is_none());
    let fresh=World(RefCell::new(Default::default()),true.into());
    universe::load(&fresh);
    assert!(!universe::settings().primary_stargate);
    assert!(universe::resolved_address(r,None).is_none());
    assert!(!universe::change_setting(&fresh,3,true));
    assert!(!universe::settings().primary_stargate);
    // A failed write for newly added templates cannot invalidate previously published addresses.
    let prior=format!("sgjourney-regions-v1\n{}\t\t1,2,3,4,5,6,7\n",r.id);
    fresh.0.borrow_mut().insert(file.into(),prior.as_bytes().into());
    universe::load(&fresh);
    assert_eq!(universe::resolved_address(r,None),Some(vec![1,2,3,4,5,6,7]));
    assert_eq!(fresh.0.borrow()[file],prior.as_bytes());
    fresh.0.borrow_mut().insert("stargate-network-settings.tsv".into(),b"garbage".to_vec());
    universe::load(&fresh);
    assert!(!universe::settings_available());
    assert!(universe::resolved_address(r,None).is_none());
    universe::clear();
}
""")
            exe=p/("regions.exe" if os.name=="nt" else "regions")
            args=["rustc","--edition=2024","--test","-Awarnings",harness,"-o",exe]
            r=subprocess.run(args,capture_output=True,text=True,cwd=p,timeout=60)
            self.assertEqual(r.returncode,0,r.stderr)
            r=subprocess.run([exe,"universe","--test-threads=1"],capture_output=True,text=True,cwd=p,timeout=15)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            if SDK and COMPILER.is_file():
                adapter = H/"native-dev/src"
                shutil.copyfile(adapter/live.name, live)
                id_parser = re.search(r'(?ms)^pub\(crate\) fn space_id\(.*?^}', (adapter/"unity_growth.rs").read_text(encoding="utf-8"))[0]
                modules = MODULES.replace("mod unity_growth {", "mod unity_growth {\n" + id_parser)
                harness.write_text(modules+RING_ROUTE, encoding="utf-8")
                args=[COMPILER,"--edition=2024","--test","-C","prefer-dynamic","-Awarnings","-o",exe]
                for d in [SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]:
                    args+=["-L","dependency="+str(d)]
                args+=["--extern",f"mod_api={SDK/'runtime/deps/mod_api.dll'}",harness]
                r=subprocess.run(args,capture_output=True,text=True,cwd=p,timeout=60)
                self.assertEqual(r.returncode,0,r.stderr)
                env = dict(os.environ, PATH=os.pathsep.join([str(COMPILER.parent), str(SDK/"runtime/deps"),
                                                            str(SDK/"api/host"), str(SDK/"api/deps"), os.environ["PATH"]]))
                r=subprocess.run([exe,"universe::live::tests","--test-threads=1"],capture_output=True,text=True,cwd=p,env=env,timeout=15)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)

