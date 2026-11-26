import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

from stage_gate_models import base_water_default
from stage_gate_frames import native_frames
from stage_iris import shielded_corners

HERE = Path(__file__).resolve().parent
JAVA = HERE.parent/"src/main/java/net/povstalec/sgjourney"


class GateFrames(unittest.TestCase):
    def test_java_collision_profiles_cover_every_plane_and_shielded_corner(self):
        convert = runpy.run_path(str(HERE/"stage-milky-way.py"))
        parts = convert["original_parts"](JAVA)
        base, ring = convert["collision_shapes"](JAVA, parts, 7)
        self.assertEqual(len(base), 12)
        self.assertEqual(len(ring), 12*(len(parts)-1))
        self.assertNotEqual(base["north,upward"],base["north,regular"])
        self.assertEqual(base["north,upward"],base["north,downward"])
        self.assertEqual(base["north,upward"], [[0., 1/16, 0., 1., 8/16, 1.]])
        with tempfile.TemporaryDirectory() as folder:
            dest=Path(folder)
            block_dir=dest/"data/sgjourney/horizon/block"
            block_dir.mkdir(parents=True)
            (block_dir/"milky_way_stargate.json").write_text('{"properties": {}}')
            convert["definitions"](dest,parts,base,ring,base_water_default(JAVA))
            shielded_corners(JAVA/"common", dest)
            spec=json.loads((block_dir/"milky_way_ring.json").read_bytes())
            self.assertEqual(len(spec["shapes"]["values"]),12*len(spec["state_properties"]["stargate_part"]["values"]))
            self.assertEqual(spec["shapes"]["properties"],["facing","orientation","stargate_part"])

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_native_java_frame_transforms_and_base_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            (dest/"gate_frames_generated.rs").write_text(native_frames(JAVA))
            shutil.copy(HERE/"native-dev/src/gate_frame.rs",dest/"gate_frame.rs")
            (dest/"lib.rs").write_text("type Pos=[i32;3]; fn property<'a>(_: &'a str,_:&str)->Option<&'a str>{None} mod gate_frame;")
            binary=dest/"pose-tests.exe"
            subprocess.run(["rustc","--edition=2021","--test","-Awarnings",dest/"lib.rs","-o",binary],check=True,cwd=dest)
            subprocess.run([binary],check=True,cwd=dest)
