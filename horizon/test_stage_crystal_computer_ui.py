import json
from pathlib import Path
import tempfile
import unittest

import stage_crystal_computer_ui as ui


ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "src/main/java/net/povstalec/sgjourney/client"


class PocketComputerInterface(unittest.TestCase):
    def test_main_screen_stages_original_sprites_and_translations(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            report = ui.stage(ROOT, stage)
            pack = stage / "assets/sgjourney"
            assets = ROOT / "src/main/resources/assets/sgjourney"
            for path in report["originalTextures"]:
                self.assertEqual((pack / path).read_bytes(), (assets / path).read_bytes())
            generated = (stage / report["generatedModule"]).read_text()
            self.assertIn("pub const INSTALLED:", generated)
            self.assertIn("pub const HELD:", generated)
            for lang in ("en_us", "cs_cz"):
                path = Path("lang") / f"{lang}.json"
                translations = json.loads((pack / path).read_text(encoding="utf-8"))
                original = json.loads((assets / path).read_text(encoding="utf-8-sig"))
                key = "screen.sgjourney.crystal_computer.save_frequency"
                if key in original:
                    self.assertEqual(translations[key], original[key])

    def test_rebased_widget_coordinate_changes_geometry_and_hitbox(self):
        base, main, widget, parent = [(CLIENT / name).read_text(encoding="utf-8-sig") for name in (
            "screens/crystal_computer/PocketCrystalComputerScreen.java",
            "screens/crystal_computer/PocketCrystalComputerMainScreen.java",
            "widgets/crystal_computer/CrystalComputerButton.java", "widgets/SGJourneyButton.java")]
        original, _ = ui.extract(base, main, widget, parent)
        changed, _ = ui.extract(base.replace("this.height / 2 + 40 - 7","this.height / 2 + 51 - 7"),
                                main, widget.replace("PAGE_BUTTON_WIDTH = 32", "PAGE_BUTTON_WIDTH = 31"), parent)
        self.assertEqual(changed["HELD"][1],original["HELD"][1] + 11)
        self.assertEqual(changed["SAVE"][0],original["SAVE"][0] - 1)
        self.assertEqual(changed["SAVE"][4],original["SAVE"][4] - 1)
        with self.assertRaisesRegex(ValueError,"pocket computer coordinate"):
            ui.extract(base, main.replace("y + 58,", "y + getDynamicPosition(),"), widget, parent)


if __name__ == "__main__":
    unittest.main()
