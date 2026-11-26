import json
from pathlib import Path
import re
import tempfile
import unittest

from stage_stock_glyphs import records, remaining
from stage_gate_defaults import stock_path
from test_stage_engraving import ROOT


class OriginalStockGlyphProfiles(unittest.TestCase):
    def test_normal_and_reverse_lookup_share_exact_original_client_resources(self):
        java=ROOT/"src/main/java/net/povstalec/sgjourney"
        assets=ROOT/"src/main/resources/assets/sgjourney"
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)
            for kind,reverse in (("Classic",False),("Pegasus",True),("Andromeda",True)):
                result=records(java,assets,stage,kind,reverse)
                expects=[stock_path(java,assets,kind,r) for r in ([False,True] if reverse else [False])]
                self.assertEqual(len(set(expects)),len(expects))
                for path in expects:
                    selected=stage/"assets"/path.relative_to(assets.parent)
                    self.assertEqual(selected.read_bytes(),path.read_bytes())
                    self.assertIn(f'"sgjourney:{path.parent.name}/{path.stem}"',result)
                    source=json.loads(path.read_bytes())
                    self.assertIn(json.dumps(json.dumps(source,separators=(",",":"))),result)
                self.assertEqual(result.count('"idle_symbols"'),len(expects))
            self.assertEqual(len(list(stage.rglob("*.json"))),5)

    def test_tollan_renderer_has_no_dynamic_glyph_methods(self):
        model=(ROOT/"src/main/java/net/povstalec/sgjourney/client/models/block_entity/TollanStargateModel.java").read_text()
        self.assertNotIn("renderSymbol",model)
        self.assertIn("renderChevronLight",model)
        self.assertNotEqual(remaining("tollan_stargate"),remaining("universe_stargate"))

    def test_tollan_live_chevrons_preserve_original_asset_and_java_uvs(self):
        from stage_family_portal import live_chevrons
        from stage_gate_models import gate_mesh
        java=ROOT/"src/main/java/net/povstalec/sgjourney"
        assets=ROOT/"src/main/resources/assets/sgjourney"
        descriptor=json.loads(stock_path(java,assets,"Tollan").read_bytes())
        texture=descriptor["texture"]
        source=texture.split(":")[1]
        mesh=list(gate_mesh(java,"Tollan","chevron"))
        with tempfile.TemporaryDirectory() as tmp:
            package=Path(tmp)
            code=live_chevrons(assets,package,texture,mesh)
            sprite="sgjourney:"+Path(source).relative_to("textures").with_suffix("").as_posix()
            self.assertIn(json.dumps(sprite),code)
            self.assertEqual((package/"assets/sgjourney"/source).read_bytes(),(assets/source).read_bytes())
            rows=re.findall(r"Some\(\[([^\]]+)\]\)",code)
            self.assertEqual(len(rows),len(mesh))
            for row,(_,uv) in zip(rows,mesh):
                u0,v0,u1,v1=[float(value)/16 for value in row.split(", ")]
                self.assertEqual((u0,v0,u0,v1,u1,v1,u1,v0),uv)

            # An upstream trapezoidal UV stays on the original per-face bake path.
            corners,uv=mesh[0]
            skewed=(*uv[:2],uv[2]+0.01,*uv[3:])
            self.assertTrue(live_chevrons(assets,package,texture,[(corners,skewed)]).endswith("&[None]))"))
