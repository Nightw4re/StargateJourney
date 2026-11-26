import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

from stage_guidebook import stage


RESOURCES = Path(__file__).resolve().parents[1] / "src/main/resources"


class GuideConversionTests(unittest.TestCase):
    def test_original_book(self):
        with TemporaryDirectory() as temporary:
            target = Path(temporary)
            report = stage(RESOURCES, target)
            self.assertEqual(report["deferred"], {})
            self.assertEqual(sum(report["pages"].values()), 54)
            self.assertEqual(report["books"]["sgjourney:stargate_journey/en_us"],
                             {"categories": 5, "entries": 37})
            generated = (target / "src/guidebooks_generated.rs").read_text(encoding="utf-8")
            self.assertIn('([0, 0, 0],"sgjourney:classic_stargate_base_block[facing=south]")', generated)
            self.assertIn("Kind::Craft([", generated)
            images = list(target.glob("assets/*/textures/gui/patchouli/*.png"))
            self.assertEqual(len(images), 5)
            for image in images:
                self.assertEqual(image.read_bytes(), (RESOURCES / image.relative_to(target)).read_bytes())

    def test_upstream_change_and_unknown_page(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            resources = root / "resources"
            for tree in ["data/sgjourney/patchouli_books", "assets/sgjourney/patchouli_books"]:
                copytree(RESOURCES / tree, resources / tree)
            entries = resources / "assets/sgjourney/patchouli_books/stargate_journey/en_us/entries"
            entry_path = entries / "future_entry.json"
            entry = {"name":"Future chapter", "icon":"minecraft:book",
                     "category":"sgjourney:getting_started", "pages":[
                         {"type":"patchouli:text", "text":"Rebased content"},
                         {"type":"other:future", "text":"Unsupported widget"}]}
            entry_path.write_text(json.dumps(entry), encoding="utf-8")
            target = root / "package"
            report = stage(resources, target)
            self.assertIn("sgjourney:stargate_journey/en_us/future_entry/2", report["deferred"])
            self.assertIn("Rebased content", (target / "src/guidebooks_generated.rs").read_text(encoding="utf-8"))
            self.assertEqual((target / entry_path.relative_to(resources)).read_bytes(), entry_path.read_bytes())

