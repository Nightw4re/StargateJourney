"""Survival gate placement conversion and upstream drift checks."""
import json
from pathlib import Path
import tempfile
import unittest

from stage_gate_placement import generate

MAIN = Path(__file__).resolve().parents[1] / "src/main"
JAVA = MAIN / "java/net/povstalec/sgjourney"
ASSETS = MAIN / "resources/assets/sgjourney"
ITEM = Path("common/items/blocks/StargateBlockItem.java")
KEY = "block.sgjourney.stargate.not_enough_space"


class GatePlacementTests(unittest.TestCase):
    def test_original_refusal_is_packaged_in_every_available_translation(self):
        with tempfile.TemporaryDirectory() as temp:
            pack = Path(temp)
            self.assertIn(json.dumps(KEY), generate(JAVA, ASSETS, pack))
            for lang in ("en_us", "cs_cz"):
                path = Path("lang", lang + ".json")
                src = json.loads((ASSETS / path).read_text(encoding="utf-8"))
                dst = json.loads((pack / path).read_text(encoding="utf-8"))
                self.assertEqual(dst.get(KEY), src.get(KEY))
                if lang == "en_us":
                    self.assertTrue(dst[KEY])

    def test_changed_feedback_and_unrecognized_replaceability_after_rebase(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / ITEM
            source.parent.mkdir(parents=True)
            item = (JAVA / ITEM).read_text(encoding="utf-8")
            source.write_text(item.replace(KEY, "test.new_key"), encoding="utf-8")
            self.assertIn('"test.new_key"', generate(root, ASSETS, root / "pack"))
            source.write_text(item.replace("canBeReplaced(context)", "isAir()"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "placement rule"):
                generate(root, ASSETS, root / "pack")
