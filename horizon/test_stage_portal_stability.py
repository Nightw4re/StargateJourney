import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageChops
from stage_mesh import source
import stage_portal_stability as stage

ROOT=Path(__file__).resolve().parents[1]
JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"
ASSETS=ROOT/"src/main/resources/assets/sgjourney"


class PortalStabilityTests(unittest.TestCase):
    def test_rebased_java_probability_and_bound_are_read_from_the_original_method(self):
        def update(path):
            text=source(path)
            if path.name=="AbstractStargateEntity.java":
                text=text.replace("nextFloat() <= 0.025","nextFloat() <= 0.1").replace("nextInt(5, 20)","nextInt(1, 4)")
            return text
        with patch.object(stage,"source",update):
            self.assertEqual(stage.rules(JAVA),(0.1,1,4))

    def test_both_original_unstable_sides_and_first_closing_frame_survive_generation(self):
        variant=json.loads((ASSETS/"sgjourney/stargate_variant/universe/universe.json").read_text())
        frames=runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))["texture_frames"]
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            code=stage.sheets(JAVA,ASSETS,variant,out,"entity/test",frames)
            for side in ("front","back"):
                details=variant["wormhole"]["event_horizon_unstable"][side]
                self.assertEqual(len(list(out.glob("unstable_"+side+"_*.png"))),details["frames"])
                self.assertIn("UNSTABLE_CLOSE_"+side.upper(),code)
                with Image.open(out/("unstable_"+side+"_0.png")) as opened, Image.open(out/("unstable_close_"+side+"_0.png")) as closing:
                    self.assertEqual(opened.tobytes(),closing.tobytes())
                    original,_=frames(ASSETS,details)
                    self.assertEqual(opened.getpixel((0,0))[-1],0)
                    center=(opened.width//2,opened.height//2)
                    self.assertEqual(opened.getpixel(center)[-1],round(original[0].getpixel(center)[-1]*details["rgba"]["alpha"]))
            with Image.open(out/"stable_front_0.png") as stable, Image.open(out/"unstable_front_0.png") as active:
                self.assertNotEqual(stable.tobytes(),active.tobytes())


if __name__=="__main__":
    unittest.main()
