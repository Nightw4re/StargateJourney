"""Build the isolated engraving adapters against the pinned, precompiled Horizon ABI."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_engraving
import stage_symbol_generation
from stage_assets import write_json
from stage_gate_frames import native_frames

ROOT=Path(__file__).resolve().parents[1]
H=ROOT/"horizon"
LAUNCH=Path(os.environ.get("APPDATA",""))/"horizon-launcher"
PIN=re.search(r"nightly-[\d-]+-([0-9a-f]+)",(H/"run-dev.ps1").read_text())[1]
SDK=next((LAUNCH/"native/prebuilt").glob(PIN+"*-x86_64-pc-windows-gnu"),None)
COMPILER=LAUNCH/"rust/1.99.1-x86_64-pc-windows-gnu/bin/rustc.exe"


class Engraving(unittest.TestCase):
    def test_source_layouts(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)
            (target/"src").mkdir()
            report=stage_engraving.stage(ROOT,target)
            record=ROOT/"src/main/resources/data/sgjourney/sgjourney/point_of_origin"
            self.assertEqual([f.relative_to(record).as_posix() for f in sorted(record.rglob("*.json"))],
                             [f.relative_to(target/"data/sgjourney/sgjourney/point_of_origin").as_posix()
                              for f in sorted((target/"data/sgjourney/sgjourney/point_of_origin").rglob("*.json"))])
            for source in record.rglob("*.json"):
                self.assertEqual((target/"data/sgjourney/sgjourney/point_of_origin"/source.relative_to(record)).read_bytes(),source.read_bytes())
            self.assertTrue(report["symbol_generation"]["server_data_overrides"])
            self.assertEqual(report["backgrounds"],14)
            self.assertEqual(len(report["engravedBlockEntities"]),6)
            self.assertEqual(report["glyph_overlays"]["rendered_blocks"], sorted(report["engravedBlockEntities"]))
            glyphs = (target / "src/engraved_glyphs_generated.rs").read_text()
            self.assertIn("CARTOUCHE_DIMENSIONS: [f32; 2] = [10.0, 26.0]", glyphs)
            self.assertIn('"east" => (90.0, 3, 1)', glyphs)
            self.assertIn('"sgjourney:stone_cartouche" if upper => 5921114', glyphs)
            self.assertTrue((target / "assets/sgjourney/textures/symbol/error.png").is_file())
            selection = report["symbol_generation"]
            self.assertEqual((selection["symbol_tables"], selection["origin_tables"]), (1, 9))
            self.assertEqual(len(selection["converted_registry_sources"]), 10)
            self.assertEqual(selection["originalOriginTableOutcomes"]["sgjourney:galaxy_milky_way"],
                             {"differentOrigins":19,"fixedOrigin":None,"usesDefault":False})
            generation = (target / "src/symbol_generation_generated.rs").read_text()
            self.assertIn('Choice::Number(Some("sgjourney:tauri"), 1, 38), 4', generation)
            source=(target/"src/engraving_generated.rs").read_text()
            self.assertIn("size:[176.0, 250.0]",source)
            self.assertIn("button:[60.0, 60.0, 56.0, 20.0]",source)
            self.assertIn('("screen.sgjourney.symbols.description",false,true)',source)
            self.assertIn("sgjourney:c2s_engraving",source)

    def test_symbol_tables_follow_changed_weights_and_reject_cycle(self):
        read = stage_symbol_generation.read_json

        def changed(path):
            data = read(path)
            if path.parent.name == "symbol_table":
                data["symbols"][1]["weight"] = 7
            return data

        def cyclic(path):
            data = read(path)
            if path.parent.name == "point_of_origin_table" and path.stem == "abydos":
                data["copy_from"] = "sgjourney:abydos"
            return data

        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            (output / "src").mkdir()
            with patch.object(stage_symbol_generation, "read_json", changed):
                stage_symbol_generation.stage(ROOT, output)
            native = (output / "src/symbol_generation_generated.rs").read_text(encoding="utf-8")
            self.assertIn('Choice::Number(Some("sgjourney:tauri"), 1, 38), 7', native)
            with patch.object(stage_symbol_generation, "read_json", cyclic):
                with self.assertRaisesRegex(ValueError, "Cyclic point-of-origin table"):
                    stage_symbol_generation.stage(ROOT, output)

    @unittest.skipUnless(SDK and COMPILER.is_file(),"installed native SDK required")
    def test_engraving_adapters_compile(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)
            src=target/"src"
            src.mkdir()
            stage_engraving.stage(ROOT,target)
            for name in ("engraving.rs", "engraving_ui.rs", "engraved_glyphs.rs", "engraving_blocks.rs",
                         "machine_harvest_pending.rs", "gate_frame.rs", "symbol_generation.rs","symbol_reload.rs"):
                shutil.copy(H/"native-dev/src"/name,src/name)
            (src / "gate_frames_generated.rs").write_text(
                native_frames(ROOT / "src/main/java/net/povstalec/sgjourney"), encoding="utf-8")
            (src/"lib.rs").write_text("""
mod original {
    pub const SOUND_PARAMS:[f32;3]=[1.,0.4,0.8];pub const SOUND:&str="";pub const WEAR:i32=1;
    pub const GRAVERS:&[(&str,&str,bool)]=&[];
    pub fn allowed(_: &str,_: bool,_:impl Fn(&str)->bool)->bool {true}
}
mod milky_way{
    pub mod client_views { pub fn unique_symbols(_: &dyn mod_api::ClientHost)->bool{false} }
    pub const RING:&str="";pub const BASE:&str="";
    pub type Pos = [i32; 3];
    pub(crate) use crate::gate_frame::Facing;
    pub fn property<'a>(s: &'a str, name: &str) -> Option<&'a str> {
        s.split_once('[')?.1.strip_suffix(']')?.split(',').filter_map(|x| x.split_once('='))
            .find_map(|(key, value)| (name == key).then_some(value))
    }
    pub fn rubbing_base(_: &dyn mod_api::ServerHost,_:mod_api::LevelRef,_:[i32;3],_:&str)->Option<[i32;3]>{None}
    pub fn supports_portal(_: &str) -> bool { false }
}
mod symbol_paper {
    pub mod symbols_pack{pub enum Glyph<'a>{Original(&'a str,i32,bool),Default(i32)}pub fn glyph(id:&str,n:i32,u:bool)->Option<Glyph<'_>>{Some(Glyph::Original(id,n,u))}pub fn switchable(_:&str)->Option<bool>{None}}
    pub mod origin_pack{pub fn donor(id:&str)->Option<&str>{Some(id)}}
pub fn ring_owner(_: &dyn mod_api::ServerHost,_:mod_api::LevelRef,_:[i32;3],_:&str)->Option<[i32;3]>{None}
pub mod original {
    pub fn ring_base(_: &str)->Option<&'static str>{None}
    pub const ORIGIN_TAG:&str="point_of_origin"; pub const SYMBOLS_TAG:&str="symbols";
    pub const NUMBER_TAG:&str="symbol_number"; pub const ADDRESS_TAG:&str="address"; pub const GLYPH_TAG:&str="symbol";
    pub const ORIGIN:&str="sgjourney:point_of_origin"; pub const SYMBOLS:&str="sgjourney:symbols"; pub const OUTPUT:&str="sgjourney:symbol_paper";
}}
// Worldgen owns cartouche initialization. This fixture checks the engraving ABI.
mod gate_registry { #[derive(Clone)] pub struct GateRegistry; }
mod unity_growth {
    #[derive(Default)] pub struct SpaceGlyphs {
        pub origin: Option<String>, pub symbols: Option<String>, pub origin_table: Option<String>,
    }
    pub fn glyphs(_: &dyn mod_api::ServerHost, _: &str) -> SpaceGlyphs { SpaceGlyphs::default() }
}
mod cartouche_addresses {
    pub struct Reader(pub crate::gate_registry::GateRegistry);
    #[mod_api::horizon_part] impl mod_api::BlockPart for Reader {}
    pub fn load(_: &mut dyn mod_api::ServerHost, _: mod_api::BlockEntityRef, _: &crate::gate_registry::GateRegistry) {}
    pub fn sync_display(_: &mut dyn mod_api::ServerHost, _: mod_api::LevelRef, _: [i32;3]) {}
}
mod universe {
    pub struct Location {
        pub point_of_origin: Option<&'static str>,
        pub point_of_origin_table: Option<&'static str>,
        pub symbols: Option<&'static str>,
    }
    pub struct Membership { pub galaxy: &'static str }
    pub struct Region {
        pub point_of_origin: Option<&'static str>,
        pub symbols: Option<&'static str>,
        pub galactic_addresses: &'static [Membership],
    }
    pub struct Galaxy { pub id: &'static str, pub point_of_origin_table: Option<&'static str> }
    pub const GALAXIES: &[Galaxy] = &[];
    pub fn galaxy_origin_table(_: &str) -> Option<String> {None}
    pub fn dimension_template(_: &str) -> Option<&'static Location> {None}
    pub struct RouteRegion {pub origin:Option<String>,pub symbols:Option<String>}
    impl RouteRegion{pub fn first_galaxy(&self)->Option<&str>{None}}
    pub fn route_dimension(_: &str) -> Option<RouteRegion> {None}
}
use milky_way::{property, Pos};
mod gate_frame;
mod engraving;
""")
            args=[str(COMPILER),"--edition=2024","--crate-type=lib","--emit=metadata","-Awarnings"]
            for path in [SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]:
                args+=["-L","dependency="+str(path)]
            for lib in ("mod_api","mod_vocab"):
                args+=["--extern",f"{lib}={SDK/'runtime/deps'/(lib+'.dll')}"]
            run=subprocess.run([*args,"--out-dir",str(target),str(src/"lib.rs")],
                               capture_output=True,text=True,cwd=target,timeout=60)
            self.assertEqual(run.returncode,0,run.stderr)

