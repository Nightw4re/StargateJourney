"""Compare native opening sheets to the original front/back texture and UV selection."""
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from stage_gate_defaults import stock, wormhole
from stage_kawoosh_sheets import opening_sheets

HORIZON = Path(__file__).resolve().parent
ROOT = HORIZON.parent / "src/main"
JAVA = ROOT / "java/net/povstalec/sgjourney"
ASSETS = ROOT / "resources/assets/sgjourney"
texture_frames = runpy.run_path(str(HORIZON / "stage-milky-way.py"))["texture_frames"]


class OpeningSides(unittest.TestCase):
    def test_actual_milky_way_back_uses_its_own_original_opacity(self):
        view = wormhole(JAVA, stock(JAVA, ASSETS, "MilkyWay"))
        with TemporaryDirectory() as directory:
            out = Path(directory)
            _, count = opening_sheets(JAVA, ASSETS, view, out, "test", texture_frames)
            self.assertEqual(count, 32)
            for side in ("front", "back"):
                sheet = view["event_horizon"][side]
                with Image.open(ASSETS / sheet["texture"].split(":")[1]) as original, Image.open(out / f"kawoosh_{side}_0.png") as image:
                    frame = original.convert("RGBA").crop((0, 0, image.width, image.height))
                    alpha = frame.getchannel("A").point(lambda a: round(a * sheet["rgba"]["alpha"]))
                    self.assertEqual(image.getchannel("A").tobytes(), alpha.tobytes())

    def test_separate_opening_sheet_duration_color_and_column_major_frames(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            img = Image.new("RGBA",(2,2))
            img.putdata([(255,0,0,255),(0,255,0,255),(0,0,255,255),(255,255,255,255)])
            img.save(root / "test.png")
            first = {"texture":"sgjourney:test.png","rows":2,"columns":2,"frames":4}
            back = {**first,"rgba":{"r":255,"g":255,"b":255,"a":128,"red":0.,"green":0.,"blue":0.,"alpha":0.},"framerate":{"frames":2,"ticks":1}}
            code, _ = opening_sheets(JAVA, root, {"event_horizon":{}, "kawoosh":{"front":first, "back":back}}, root, "test", texture_frames)
            self.assertIn("2.0)",code)
            for i, rgb in enumerate(((255,0,0),(0,0,255),(0,255,0),(255,255,255))):
                for side,alpha in (("front",255),("back",128)):
                    with Image.open(root / f"kawoosh_{side}_{i}.png") as converted:
                        self.assertEqual(converted.getpixel((0,0)), (*rgb,alpha))
