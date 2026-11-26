"""Source registrations and assets required by the IDC transceiver."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_transceiver
from stage_transceiver import stage, state_port

ROOT = Path(__file__).resolve().parents[1] / "src/main"
JAVA = ROOT / "java/net/povstalec/sgjourney"
RESOURCES = ROOT / "resources"


class TransceiverConversion(unittest.TestCase):
    def test_java_registration_keypad_and_menu_packet(self):
        with TemporaryDirectory() as folder:
            pack = Path(folder)
            result = stage(JAVA, RESOURCES, pack)
            self.assertEqual(result["block"], "sgjourney:transceiver")
            self.assertEqual(result["block_entity"], "sgjourney:transciever")
            self.assertEqual(result["keypad"], 13)
            menu = json.loads((pack / "data/sgjourney/horizon/menu" /
                               (result["menu"].split(":")[1] + ".json")).read_text())
            self.assertEqual(menu["slots"], 1)
            generated = (pack / "src/transceiver_generated.rs").read_text()
            self.assertIn(f"const IDC_LIMIT:i32={menu['data_slots'] - 4};", generated)
            for name in ("transceiver_gui.png", "transceiver_widgets.png"):
                asset = Path("assets/sgjourney/textures/gui/transceiver") / name
                self.assertEqual((pack / asset).read_bytes(), (RESOURCES / asset).read_bytes())

    def test_native_radio_bindings_apply_imported_ranges_and_java_fallbacks(self):
        import os
        import shutil
        import subprocess
        from stage_creative_settings import import_config
        with TemporaryDirectory() as folder:
            pack = Path(folder)
            stage(JAVA, RESOURCES, pack)
            schema, keys = stage_transceiver.radio_options(JAVA / "common")
            config, output = pack / "java.toml", pack / "radio.tsv"
            config.write_text("[server]\nmax_gdo_transmission_distance=45\nmax_transceiver_transmission_distance=33\nmax_transmission_jumps=8\n")
            import_config(schema.rows, config, output)
            self.assertIn(keys["gdo"] + "\t45\n", output.read_text())
            config.write_text("[server]\nmax_transmission_jumps=99\n")
            with self.assertRaises(ValueError):
                import_config(schema.rows, config, pack / "invalid.tsv")
            if not shutil.which("rustc"):
                self.skipTest("standalone Rust compiler unavailable")
            here = Path(__file__).resolve().parent / "native-dev/src"
            shutil.copyfile(here / "common_config.rs", pack / "common_config.rs")
            actual = (here / "transceiver.rs").read_text()
            struct = actual.split("#[derive(Clone, Copy)]", 1)[1].split("include!", 1)[0]
            words = actual[actual.index("    fn words("):actual.index("pub(crate) fn register(")]
            code = "#[derive(Default,PartialEq,Debug,Clone)] struct Code { editing:bool, freq:i32, idc:String }"
            code += " fn idc_limit()->usize {IDC_LIMIT as usize} impl Code {" + words
            dhd = (here / "dhd.rs").read_text()
            accessors = dhd[dhd.index("    pub(crate) fn transmission_target("):dhd.index("    pub(crate) fn contains(")]
            source = pack / "radio.rs"
            source.write_text("""extern crate self as mod_api;
#[derive(Debug)] pub struct ConfigPath;
impl ConfigPath { pub fn new(_: &str)->Option<Self>{Some(Self)} }
pub enum ConfigFileError { NotFound, Other }
pub trait Files { fn read(&self,_:&ConfigPath)->Result<Vec<u8>,ConfigFileError>; }
pub trait Host { fn config_files(&self)->&dyn Files; }
mod common_config;
use common_config::{OptionSpec,Values};
""" + struct + code + """
include!("src/transceiver_generated.rs");
mod transceiver { pub(crate) use super::{shield_target, radio_targets}; }
type Pos=[i32;3];
struct End { dimension:String, pos:Pos }
struct Connection { endpoints:Vec<End>, pending_receivers:std::collections::BTreeSet<usize> }
impl Connection {
    fn endpoint(&self,d:&str,p:Pos)->Option<usize>{
        self.endpoints.iter().position(|e|e.dimension==d && e.pos==p)
    }
}
struct Connections(Connection);
impl Connections {
    fn at(&self,d:&str,p:Pos)->Option<&Connection>{self.0.endpoint(d,p).map(|_|&self.0)}
""" + accessors + """
}
fn main() {
    let imported=Values::decode(OPTIONS,include_str!("radio.tsv")).unwrap();
    let r=radio_ranges(&imported);
    assert_eq!((r.gdo,r.transceiver,r.gate,r.jumps),(45,33,20,8));
    assert_eq!(radio_targets(0,4).collect::<Vec<_>>(), [1,2,3]);
    for receiver in 1..4 { assert_eq!(radio_targets(receiver,4).collect::<Vec<_>>(), [0]); }
    assert!(radio_targets(4,4).is_empty());
    assert!(radio_targets(0,1).is_empty());
    assert_eq!(shield_target(0,4),Some(1));
    assert_eq!(shield_target(3,4),Some(0));
    assert_eq!(shield_target(0,1),None);
    let unicode=Code{editing:true,freq:i32::MIN,idc:"Ž🪐\\0界0123456789A".into()};
    assert_eq!(unicode.idc.encode_utf16().count(),16);
    assert_eq!(Code::from_words(&unicode.words()),Some(unicode));
    let long=Code{editing:false,freq:42,idc:format!("{}🪐","0".repeat(15))};
    assert_eq!(Code::from_words(&long.words()).unwrap().idc,"0".repeat(15));
    assert_eq!(Code::from_words(&[0,1,0,48,49,0]).unwrap().idc,"01");
    let mut bad=long.words(); *bad.last_mut().unwrap()=17;
    assert!(Code::from_words(&bad).is_none());
    let pos=[0;3];
    let endpoints=["sender","primary","pending","alternate"].map(|s|End{dimension:s.into(),pos}).into();
    let links=Connections(Connection{endpoints,pending_receivers:[2].into()});
    let end=|s:&str|(s.to_owned(),pos);
    assert_eq!(links.transmission_targets("sender",pos), [end("primary"),end("alternate")]);
    assert_eq!(links.transmission_targets("alternate",pos), [end("sender")]);
    assert!(links.transmission_targets("pending",pos).is_empty());
    assert!(links.transmission_targets("missing",pos).is_empty());
    assert_eq!(links.transmission_target("sender",pos), Some(end("primary")));
    assert_eq!(links.transmission_target("alternate",pos), Some(end("sender")));
    assert_eq!(links.transmission_target("pending",pos), None);
}
""", encoding="utf8")
            # The generated keypad uses plain data only, with no dependency on Horizon.
            binary = pack / ("radio.exe" if os.name == "nt" else "radio")
            subprocess.run(["rustc","--edition=2021","-A","dead_code",str(source),"-o",str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True)

    def test_keyboard_binding_moves_with_original_transceiver_screen(self):
        original = stage_transceiver.source
        def changed(path):
            text = original(path)
            return text.replace("InputConstants.KEY_LCONTROL", "InputConstants.KEY_F") if path.name == "TransceiverScreen.java" else text
        with TemporaryDirectory() as folder, patch.object(stage_transceiver, "source", changed):
            pack = Path(folder)
            stage(JAVA, RESOURCES, pack)
            generated = (pack / "src/transceiver_generated.rs").read_text()
        self.assertIn('("f",11)', generated)
        self.assertNotIn('("left.control",11)', generated)

    def test_rebased_primary_shield_probe_is_independent_of_radio_fanout(self):
        original = stage_transceiver.source
        def changed(path):
            text = original(path)
            if path.name == "StargateConnection.java":
                return text.replace("return dialedStargates.get(0);", "return dialedStargates.get(1);")
            return text
        with patch.object(stage_transceiver, "source", changed):
            generated = stage_transceiver.radio_routes(JAVA / "common")
        self.assertIn("if index == 0 { 2 }", generated)
        self.assertIn("1..count", generated)

    def test_rebased_consumer_getter_resolves_the_new_setting(self):
        original = stage_transceiver.source
        def changed(path):
            text = original(path)
            if path.name == "GDOItem.java":
                return text.replace("max_gdo_transmission_distance.get()", "max_stargate_transmission_distance.get()")
            return text
        with patch.object(stage_transceiver, "source", changed):
            _, keys = stage_transceiver.radio_options(JAVA / "common")
        self.assertEqual(keys["gdo"], keys["gate"])

    def test_java_rule_limit_changes_the_generated_menu_size(self):
        read_source = stage_transceiver.source

        def updated_source(path):
            value = read_source(path)
            if path.name == "TransceiverRules.java":
                return value.replace("IDC_LIMIT = 16", "IDC_LIMIT = 12")
            return value

        with TemporaryDirectory() as folder, patch.object(stage_transceiver, "source", updated_source):
            pack = Path(folder)
            result = stage(JAVA, RESOURCES, pack)
            menu = result["menu"].split(":")[1]
            definition = json.loads((pack / f"data/sgjourney/horizon/menu/{menu}.json").read_text())
            self.assertEqual(definition["data_slots"], 16)
            self.assertIn("IDC_LIMIT:i32=12", (pack / "src/transceiver_generated.rs").read_text())

    def test_all_original_receiving_and_facing_states_get_geometry(self):
        port = state_port(JAVA / "common/blocks", "")
        states = json.loads((RESOURCES / "assets/sgjourney/blockstates/transceiver.json").read_text())
        for selector in states["variants"]:
            for prop, value in (piece.split("=") for piece in selector.split(",")):
                self.assertIn(value, port.model_values[prop])
        self.assertEqual(set(port.definition["shapes"]["values"]), {"north", "east", "south", "west"})
