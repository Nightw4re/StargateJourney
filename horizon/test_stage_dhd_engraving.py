"""Pixel parity for DHD widget IDs supplied by a single block's SymbolInfo."""
import json
import re
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from stage_engraved_glyphs import stage
from test_stage_engraving import ROOT


class PanelGlyphs(unittest.TestCase):
    def test_mixed_saved_origin_and_symbols_use_original_rgba_pixels(self):
        with tempfile.TemporaryDirectory() as temp:
            package=Path(temp)
            (package/"src").mkdir()
            stage(ROOT,package,[])
            source=ROOT/"src/main/resources/assets/sgjourney"
            def read(path):
                return json.loads((source/"sgjourney"/path).read_text())
            symbols=read("symbols/abydos.json")
            shared=read("symbol_set/"+symbols["symbol_set"].split(":")[1]+".json")
            origin=read("point_of_origin/tauri.json")["texture"]
            table=(package/"src/engraved_glyphs_generated.rs").read_text().split("pub fn button_sprite",1)[1]
            refs=[origin,symbols["textures"][0],shared["textures"][0]]
            self.assertEqual(len(set(refs)),3)
            for ref in refs:
                row=re.search(re.escape(json.dumps(ref))+r'=>\("sgjourney:([^"]+)",(\[[^\]]+\])\)',table)
                self.assertIsNotNone(row,ref)
                x,y,w,h=map(int,json.loads(row[2]))
                with Image.open(package/("assets/sgjourney/textures/"+row[1]+".png")) as sheet, Image.open(source/("textures/"+ref.split(":")[1]+".png")) as original:
                    self.assertEqual((w,h),original.size)
                    self.assertEqual(sheet.crop((x,y,x+w,y+h)).tobytes(),original.convert("RGBA").tobytes())
