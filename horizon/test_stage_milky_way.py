import json
import runpy
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

convert = runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))
main = Path(__file__).resolve().parents[1] / "src/main"
java = main / "java/net/povstalec/sgjourney"
assets = main / "resources/assets/sgjourney"
variant_file = assets / "sgjourney/stargate_variant/milky_way/milky_way.json"


class MilkyWayConversion(unittest.TestCase):
    def test_original_multiblock_and_changed_java_coordinates(self):
        relative = Path("common/blockstates/StargatePart.java")
        parts = convert["original_parts"](java)
        self.assertEqual(24, len(parts))
        self.assertEqual((0, 6), (min(y for _, _, y in parts), max(y for _, _, y in parts)))
        self.assertEqual((-3, 3), (min(x for _, x, _ in parts), max(x for _, x, _ in parts)))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / relative
            fixture.parent.mkdir(parents=True)
            text = (java / relative).read_text(encoding="utf8")
            def move_top(y):
                fixture.write_text(text.replace('ABOVE6("above6", 0, 6)', f'ABOVE6("above6", 0, {y})'), encoding="utf8")
                return convert["original_parts"](root)
            self.assertIn(("above6", 0, 7), move_top(7))
            with self.assertRaisesRegex(ValueError, "Invalid original gate layout"):
                move_top(0)

    def test_wormhole_light_coordinates_follow_rebased_java(self):
        from unittest.mock import patch
        animation = convert["animation_data"]
        original = animation.__globals__["source"]
        variant = json.loads(variant_file.read_text(encoding="utf8"))
        def changed_source(path):
            text = original(path)
            if path.name == "WormholeModel.java":
                return text.replace("MAX_LIGHT = 15728864", f"MAX_LIGHT = {0xB00030}")
            if path.name == "AbstractStargateModel.java":
                return text.replace("MAX_LIGHT = 15728880", f"MAX_LIGHT = {0x200070}")
            return text
        with TemporaryDirectory() as folder:
            values = {"NUMBER_OF_CHEVRONS": 9, "CHEVRON_ANGLE": 40}
            args = (java, assets, variant, values, Path(folder))
            rust, _ = animation(*args)
            self.assertIn(f"FULL_LIGHT: u32 = {0xF0F0};", rust)
            self.assertIn(f"WORMHOLE_LIGHT: u32 = {0xE0F0};", rust)
            with patch.dict(animation.__globals__, source=changed_source):
                rust, _ = animation(*args)
            self.assertIn(f"FULL_LIGHT: u32 = {0x7020};", rust)
            self.assertIn(f"WORMHOLE_LIGHT: u32 = {0x30B0};", rust)

    def test_disconnect_frames_follow_original_horizon_and_new_timing(self):
        variant = json.loads(variant_file.read_text(encoding="utf8"))
        horizon, _ = convert["texture_frames"](assets, variant["wormhole"]["event_horizon"])
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for i, (duration, stop) in enumerate(((46, 26), (11, 4))):
                if i:
                    variant["wormhole"]["disconnect_ticks"].update(wait_ticks=1, fade_in_ticks=3, stable_ticks=2, fade_out_ticks=5)
                output = root / str(i)
                output.mkdir()
                rust, report = convert["disconnect_data"](java, assets, variant, output)
                self.assertEqual(duration, report["ticks"])
                self.assertEqual(stop, report["horizon_stop_tick"])
                self.assertEqual(duration * 2, len(list(output.glob("*.png"))))
                self.assertIn(f'/disconnect_{duration - 1}"', rust)
                with Image.open(output / "disconnect_0.png") as first:
                    middle = (first.width // 2, first.height // 2)
                    self.assertEqual(horizon[0].getpixel(middle), first.getpixel(middle))
                    self.assertEqual(0, first.getpixel((0, 0))[3])

    def test_each_closing_side_retains_its_own_tint_and_opacity_at_every_stage(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            frames = root / "out"
            frames.mkdir()
            def texture(id, rgb, alpha):
                Image.new("RGBA",(3,3),(*rgb,255)).save(root / (id + ".png"))
                return {"texture":"sgjourney:"+id+".png","rows":1,"columns":1,"frames":1,"rgba":{"red":1.0,"green":1.0,"blue":1.0,"alpha":alpha}}
            view = {"event_horizon":{"front":texture("day",(255,255,255),1.),"back":texture("night",(0,0,255),0.5)},
                    "disconnect":{"front":texture("fire",(255,0,0),1.),"back":texture("ice",(0,255,0),0.5)},
                    "disconnect_ticks":{"wait_ticks":1,"fade_in_ticks":2,"stable_ticks":1,"fade_out_ticks":2}}
            code,_ = convert["disconnect_data"](java, root, {"wormhole":view},frames)
            self.assertIn("DISCONNECT_BACK",code)
            for tick, pixel in ((0,(0,0,255,128)), (3,(0,255,0,128)), (5,(0,255,0,64))):
                with Image.open(frames / f"disconnect_back_{tick}.png") as back:
                    self.assertEqual(back.getpixel((1,1)),pixel)
            with Image.open(frames / "disconnect_3.png") as front:
                self.assertEqual(front.getpixel((1,1)),(255,0,0,255))

    def test_rebased_java_opacity_and_lifetime_change_rendered_schedule(self):
        from unittest.mock import patch
        import stage_disconnect_timing as timing
        source = timing.source
        def changed(path):
            text = source(path)
            if path.name == "WormholeModel.java":
                return text.replace("return 1F;", "return 0.25F;")
            return text.replace("this.disconnectEndTicks = waitTicks + fadeInTicks + stableTicks + fadeOutTicks;",
                                "this.disconnectEndTicks = waitTicks + fadeInTicks + stableTicks;")
        with patch.object(timing, "source", changed):
            stop, alpha = timing.timeline(java, {"wait_ticks":1,"fade_in_ticks":2,"stable_ticks":1,"fade_out_ticks":3})
        self.assertEqual((stop,alpha),(3,[0.,0.,0.5,0.25]))

    def test_original_sound_clip_and_rebased_fade(self):
        variant = json.loads(variant_file.read_text(encoding="utf8"))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = root / "java"
            paths = ("common/init/SoundInit.java", "common/sgjourney/Wormhole.java",
                     "common/block_entities/stargate/AbstractStargateEntity.java", "client/sound/SoundAccess.java",
                     "client/sound/sounds/RotatingStargateRingSound.java", "client/sound/sounds/RotatingStargateRingStartupSound.java",
                     "client/sound/sounds/WormholeIdleSound.java")
            for relative in paths:
                dest = inputs / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(java / relative, dest)
            out = root / "out"
            rust, report = convert["sound_data"](inputs, assets, variant, out)
            self.assertEqual(28, report["opening_lead"])
            self.assertIn("WORMHOLE_IDLE_FADE_TICKS: u32 = 20;", rust)
            key = variant["wormhole_sounds"]["close"].split(":")[1]
            catalog = json.loads((out / "assets/sgjourney/sounds.json").read_text(encoding="utf8"))
            clip = catalog[key]["sounds"][0]
            name = (clip["name"] if isinstance(clip, dict) else clip).split(":")[1]
            path = Path("sounds") / (name + ".ogg")
            self.assertEqual((assets / path).read_bytes(), (out / "assets/sgjourney" / path).read_bytes())
            idle = inputs / paths[-1]
            idle.write_text(idle.read_text(encoding="utf8").replace("this.volume += 0.05F", "this.volume += 0.1F"), encoding="utf8")
            rust, report = convert["sound_data"](inputs, assets, variant, out)
            self.assertEqual(10, report["idle_fade_ticks"])
            self.assertIn("WORMHOLE_IDLE_FADE_TICKS: u32 = 10;", rust)
