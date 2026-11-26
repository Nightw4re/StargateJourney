import json
from pathlib import Path
import shutil
import tempfile
import unittest

from PIL import Image

from stage_banner_patterns import stage


RES = Path(__file__).resolve().parents[1] / "src/main/resources"


class OriginalBannerPatterns(unittest.TestCase):
    def test_definitions_tag_members_and_layers_are_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            result = stage(RES, out)
            self.assertEqual(result["patterns"], ["sgjourney:eye_of_ra", "sgjourney:tauri"])
            tag = Path("data/sgjourney/tags/banner_pattern/pattern_item/eye_of_ra.json")
            self.assertEqual(json.loads((out / tag).read_text()), json.loads((RES / tag).read_text()))
            for name in ("banner/eye_of_ra", "banner/tauri", "shield/tauri"):
                path = Path("assets/sgjourney/textures/entity") / (name + ".png")
                self.assertEqual((out / path).read_bytes(), (RES / path).read_bytes())
            provenance, = result["missing_layer_sources"].values()
            self.assertEqual(provenance, {"registration":"data/sgjourney/banner_pattern/eye_of_ra.json",
                "asset_id":"sgjourney:eye_of_ra", "available_variants":["banner"],
                "required_source":"assets/sgjourney/textures/entity/shield/eye_of_ra.png",
                "renderer_layer":"entity/shield/eye_of_ra"})
            self.assertEqual(result["deferred_original_layers"], ["sgjourney/textures/entity/shield/eye_of_ra.png"])


    def test_added_upstream_shield_removes_only_the_missing_texture_gap(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            resources, out = root / "resources", root / "staged"
            for relative in ("data/sgjourney/banner_pattern", "data/sgjourney/tags/banner_pattern",
                             "assets/sgjourney/textures/entity/banner", "assets/sgjourney/textures/entity/shield"):
                shutil.copytree(RES / relative, resources / relative)
            first = stage(resources, out)
            key = "sgjourney/textures/entity/shield/eye_of_ra.png"
            relative = Path(first["missing_layer_sources"][key]["required_source"])
            self.assertFalse((out / relative).exists())
            image = Image.new("RGBA", (64,64))
            image.putpixel((2,6), (255,32,190,128))
            image.putpixel((11,18), (20,75,160,255))
            image.save(resources / relative)

            second = stage(resources, out)
            self.assertNotIn(key, second["deferred_original_layers"])
            self.assertNotIn(key, second["missing_layer_sources"])
            with Image.open(out / relative) as converted:
                self.assertEqual(image.size, converted.size)
                self.assertEqual(image.tobytes(), converted.convert("RGBA").tobytes())
            self.assertIn("sgjourney:eye_of_ra", second["client_registry_limit"]["patterns"])
            self.assertEqual(first["client_registry_limit"], second["client_registry_limit"])
