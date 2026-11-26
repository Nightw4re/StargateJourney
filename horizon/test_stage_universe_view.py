import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from stage_gate_models import gate_mesh
from stage_live_surface import registration
from stage_universe_view import option, ring_views
from test_stage_engraving import ROOT


class UniverseClientRotation(unittest.TestCase):
    def test_split_faces_include_original_geometry_without_duplicating_source_sprites(self):
        java=ROOT/"src/main/java/net/povstalec/sgjourney"
        assets=ROOT/"src/main/resources/assets/sgjourney"
        view=json.loads((assets/"sgjourney/stargate_variant/universe/universe.json").read_bytes())
        key,setting=option(java)
        self.assertNotIn(key,view)
        explicit=json.loads((assets/"sgjourney/stargate_variant/universe/universe_front_rotation.json").read_bytes())
        self.assertIs(explicit[key],True)
        with tempfile.TemporaryDirectory() as tmp:
            package=Path(tmp)
            (package/"src").mkdir()
            registration(java,assets,package)
            rows=(package/"src/client_gate_settings_generated.rs").read_text()
            self.assertIn(f'UNIVERSE_FRONT:(&str,&str,&str,bool)=("{setting}","',rows)
            self.assertRegex(rows,r'const UNIVERSE_FRONT:[^\n]*,false\);')
            profile_source=(package/"src/universe_view_generated.rs").read_text()
            self.assertIn('ID:&str="sgjourney:universe/universe";',profile_source)
            staged=package/"assets/sgjourney/sgjourney/stargate_variant/universe/universe.json"
            self.assertEqual(json.loads(staged.read_bytes()),view)
            with Image.open(assets/view["texture"].split(":")[1]) as image:
                for side in ("front","back"):
                    plain=list(gate_mesh(java,"Universe","ring_"+side,False))
                    split=list(gate_mesh(java,"Universe","ring_"+side,True))
                    result=ring_views(java,image,side,package/"atlas","probe")
                    self.assertEqual([r.count('("sgjourney:probe/') for r in result],[len(plain),len(split)])
                    expected={tuple(round(n,8) for n in uv) for _,uv in plain+split}
                    self.assertEqual(len(list((package/"atlas").glob("ring_"+side+"_*.png"))),len(expected))
                    self.assertGreater(len(split),len(plain))
