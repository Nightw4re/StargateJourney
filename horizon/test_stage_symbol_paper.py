import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from stage_symbol_paper import stage

ROOT = Path(__file__).resolve().parents[1]


class SymbolPaperTest(unittest.TestCase):
    def test_original_rubbing_sources_and_rendered_glyphs(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            desc = out / "data/sgjourney/horizon/item/charcoal_stick.json"
            desc.parent.mkdir(parents=True)
            desc.write_text('{"template":"minecraft:paper"}')
            report = stage(ROOT,out)
            self.assertEqual(report["deferred_original_textures"], [])
            hints=(out/"src/dhd_item_hints_generated.rs").read_text()
            self.assertIn('"sgjourney:milky_way_dhd"',hints)
            self.assertTrue(hints.index("Field::Crystal")<hints.index("Field::Origin")<hints.index("Field::Energy"))
            lang=json.loads((out/"assets/sgjourney/lang/en_us.json").read_text())
            self.assertIn("tooltip.sgjourney.dhd.has_control_crystal",lang)
            self.assertIn("info.sgjourney.symbol_set",lang)
            self.assertEqual(report["source_texture_aliases"], {
                f"sgjourney:symbol/universal/universal_{i}": f"sgjourney:symbol/universal/universal_{i}_c"
                for i in (36,37,38)})
            self.assertIn("milky_way_dhd",report["eligibleJavaBlocks"])
            self.assertIn("sandstone_symbol",report["eligibleJavaBlocks"])
            self.assertNotIn("iron_block",report["eligibleJavaBlocks"])
            self.assertEqual(json.loads(desc.read_text())["components"]["minecraft:max_damage"],16)
            sprites = out / "assets/sgjourney/textures/gui/symbol_paper"
            with Image.open(sprites / "symbols/abydos.png") as sheet:
                self.assertEqual(sheet.size,(192,192))
                self.assertGreater(sheet.getchannel("A").getextrema()[1],0)
                self.assertEqual(sheet.getpixel((96,96))[3],0)
            with Image.open(sprites/"symbols/abydos.png") as shared, Image.open(sprites/"symbols/option/abydos.png") as unique:
                self.assertNotEqual(shared.tobytes(),unique.tobytes())
            with Image.open(sprites / "point_of_origin/abydos.png") as origin:
                self.assertEqual(origin.size,(64,64))
                self.assertIsNotNone(origin.getbbox())
            self.assertGreater(report["symbols"],10)
            self.assertGreater(report["point_of_origin"],40)

    @unittest.skipUnless(shutil.which("rustc"), "requires standalone Rust compiler")
    def test_generated_engraving_predicates(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            desc = out / "data/sgjourney/horizon/item/charcoal_stick.json"
            desc.parent.mkdir(parents=True)
            desc.write_text("{}")
            stage(ROOT,out)
            module = out / "src/symbol_paper_generated.rs"
            with module.open("a",encoding="utf-8") as rust:
                rust.write("""
#[test] fn rubbings() {
    assert_eq!(readable("cartouche",0,false),(false,false));
    assert_eq!(readable("cartouche",0,true),(false,true));
    assert_eq!(readable("symbol",-1,false),(false,false));
    assert_eq!(readable("symbol",0,false),(true,false));
    assert_eq!(readable("symbol",1,false),(false,true));
    assert_eq!(readable("entity",0,false),(true,true));
    assert_eq!(source("sgjourney:sandstone_cartouche"),Some("cartouche"));
    assert_eq!(source("sgjourney:tollan_stargate"),None);
    assert_eq!(GLYPH_TAG,"symbol");
    assert_ne!(GLYPH_TAG,ORIGIN_TAG);
    assert!(point_of_origin("sgjourney:abydos").is_some());
    assert!(set_name("sgjourney:abydos").is_some());
}
""")
            exe = out / ("test.exe" if os.name == "nt" else "test")
            subprocess.run(["rustc","--edition=2021","--test",str(module),"-o",str(exe)],
                           check=True,capture_output=True,timeout=60)
            subprocess.run([str(exe)], check=True,capture_output=True,timeout=30)

