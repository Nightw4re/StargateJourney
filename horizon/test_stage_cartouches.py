import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import nbtlib

from stage_assets import read_json
from stage_cartouches import SET, address_tables, generate
from stage_gate_structures import identifier_path


ROOT = Path(__file__).resolve().parents[1] / "src/main/resources/data"
JAVA = ROOT.parents[1] / "java/net/povstalec/sgjourney/common"


class CartouchesTest(unittest.TestCase):
    def test_saved_symbol_is_preserved_and_only_explicit_setup_byte_advances(self):
        from stage_cartouches import advance_engraving_step, steps
        enums = dict(steps(JAVA))
        path = ROOT/"sgjourney/structure/stargate/milky_way/buried/badlands_buried_stargate.nbt"
        symbol = next(block["nbt"] for block in nbtlib.load(path)["blocks"]
                      if "nbt" in block and str(block["nbt"]["id"]).endswith("_symbol"))
        saved = dict(symbol)
        self.assertFalse(advance_engraving_step(symbol, enums, nbtlib))
        self.assertEqual(symbol,saved)
        symbol["generation_step"] = nbtlib.Int(enums["SETUP"])
        self.assertFalse(advance_engraving_step(symbol, enums, nbtlib))
        symbol["generation_step"] = nbtlib.Byte(enums["SETUP"])
        self.assertTrue(advance_engraving_step(symbol, enums, nbtlib))
        self.assertEqual(symbol,{**saved,"generation_step":nbtlib.Byte(enums["READY"])})
        self.assertFalse(advance_engraving_step(symbol, enums, nbtlib))

    def test_reservoir_threshold_and_original_registry(self):
        code = address_tables(ROOT, JAVA)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            input_file = folder / "cartouche.rs"
            exe = folder / "cartouche.exe"
            input_file.write_text("""
                #[derive(Clone,Copy)] enum Choice { Dimension(&'static str,Option<&'static str>,i8), Fixed(&'static [i32]) }
            """ + code + """
                fn main(){
                    let (_, generated, entries) = TABLES.iter().find(|e|e.0=="sgjourney:cartouche_chulak").unwrap();
                    assert!(*generated);
                    assert_eq!(GENERATED_ADDRESS_TYPE, 7);
                    assert_eq!(DEFAULT_ADDRESS_TYPE, 7);
                    assert_eq!(DEFAULT_ADDRESS_WEIGHT, 1);
                    assert_eq!(ADDRESS_TABLE_DIRECTORY, "sgjourney/address_table");
                    assert!(matches!(entries[1],(Choice::Dimension("sgjourney:rima",Some("sgjourney:milky_way"),7),3)));
                    assert!(replace(0.75,3,4));
                    assert!(!replace(0.7501,3,4));
                    assert!(replace(0.999,1,1));
                    let (_,_,destiny) = TABLES.iter().find(|e|e.0=="sgjourney:destiny").unwrap();
                    assert!(matches!(destiny[0],(Choice::Dimension("sgjourney:destiny",None,9),1)));
                }
            """, encoding="utf-8")
            subprocess.run(["rustc","--edition=2021","-Awarnings",str(input_file),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True)

    def test_optional_monuments_preserve_the_source_toggle_and_independent_random_spread(self):
        import json, re
        path = identifier_path("common_stargates:cartouche","worldgen/structure_set",".json")
        original = json.loads(re.sub(r"^\s*//[^\n]*","",(ROOT/path).read_text(),flags=re.M))
        for setting in (False, True):
            keys = [identifier_path(row["structure"],"worldgen/structure",".json") for row in original["structures"]]
            report = {"deferred_biome_tags":{},"deferred_structure_generation":{k.as_posix():"pending" for k in [*keys,path]}}
            with tempfile.TemporaryDirectory() as folder, patch("stage_cartouches.supported_states",
                    side_effect=lambda t,*_: {str(s["Name"]) for s in t["palette"]}):
                stage = Path(folder)
                raw = generate(ROOT,stage,stage,report,common_generation=setting)
                self.assertEqual(read_json(stage/path),original)
                self.assertFalse(report["deferred_structure_generation"])
                self.assertIn("static COMMON_PIECES",raw)
                for key in keys:
                    obj = read_json(stage/key)
                    self.assertEqual(obj["biomes"],read_json(ROOT/key)["biomes"] if setting else "#common_stargates:horizon_common_disabled")
                    self.assertEqual(obj["type"],"stargatejourney_dev:common_cartouche")

    def test_structure_set_and_per_entity_generation_steps(self):
        set_path = identifier_path(SET, "worldgen/structure_set", ".json")
        original = read_json(ROOT / set_path)
        entries = original["structures"]
        pending = {identifier_path(e["structure"],"worldgen/structure",".json").as_posix():"pending" for e in entries}
        pending[set_path.as_posix()] = "pending"
        report = {"deferred_biome_tags": {}, "deferred_structure_generation": pending}
        captured = []
        def inspect(template, _, name, extra):
            captured.append((template, name))
            return {str(s['Name']) for s in template['palette']}
        with tempfile.TemporaryDirectory() as directory, patch("stage_cartouches.supported_states",side_effect=inspect):
            stage = Path(directory)
            code = generate(ROOT, stage, stage, report)
            self.assertEqual(read_json(stage / set_path)["structures"], entries)
            placement = dict(original["placement"])
            exclusion = placement.pop("exclusion_zone")
            self.assertEqual(read_json(stage / set_path)["placement"], placement)
            target = read_json(ROOT / identifier_path(exclusion["other_set"],"worldgen/structure_set",".json"))
            self.assertIn(f"EXCLUSION: (i32,i32) = ({target['placement']['salt']}, {exclusion['chunk_count']})",code)
            self.assertIn('CHAT_ADDRESS: (&str,&str,&str) = ("info.sgjourney.address", ": ", "yellow")',code)
            self.assertIn('ADDRESS_COLORS: [&str;4] = ["gray", "gold", "light_purple", "aqua"]',code)
            self.assertEqual(len(captured),5)
            for template, name in captured:
                path = identifier_path(name,"worldgen/structure",".json")
                d = read_json(ROOT / path)
                self.assertEqual(read_json(stage/path)["biomes"],d["biomes"])
                pool = read_json(ROOT/identifier_path(d["start_pool"],"worldgen/template_pool",".json"))
                source = nbtlib.load(ROOT/identifier_path(pool["elements"][0]["element"]["location"],"structure",".nbt"))
                self.assertEqual(source["size"], template["size"])
                ready = 0
                for before, after in zip(source["blocks"],template["blocks"]):
                    self.assertEqual(before["pos"],after["pos"])
                    if "nbt" not in before:
                        continue
                    original_be, converted = dict(before["nbt"]), dict(after["nbt"])
                    if original_be.get("generation_step") == 2:
                        original_be["generation_step"] = nbtlib.Byte(1)
                        ready += 1
                    self.assertEqual(original_be,converted)
                self.assertGreater(ready,0)
            self.assertEqual(report["deferred_structure_generation"],{})

