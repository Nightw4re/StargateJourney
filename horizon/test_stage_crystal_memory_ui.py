"""Verify memory screen controls regenerate at their Java locations after rebase."""
import json
from pathlib import Path
import tempfile
import unittest

from stage_crystal_memory_ui import check_inherited_controls, compile_layout, stage


ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "src/main/java/net/povstalec/sgjourney/client"


class MemoryScreenConversion(unittest.TestCase):
    def test_real_pages_and_translations_are_packaged(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            report = stage(ROOT, output)
            self.assertEqual(set(report["pages"]), {"main", "edit", "delete", "save", "create"})
            rust = (output / report["generatedModule"]).read_text(encoding="utf-8")
            self.assertIn('CREATE_PLACEHOLDER_KEY: &str = "TBD"', rust)
            self.assertIn("pub const ROWS: usize = 5;", rust)
            self.assertIn("pub const GATE_REASON: &str", rust)
            self.assertIn("pub const SAVE_FIELD:", rust)
            for locale in ("en_us", "cs_cz"):
                path = Path("lang") / f"{locale}.json"
                original = json.loads((ROOT / "src/main/resources/assets/sgjourney" / path).read_text(encoding="utf-8-sig"))
                translated = json.loads((output / "assets/sgjourney" / path).read_text(encoding="utf-8"))
                for key in ("save_coordinates", "confirm_delete", "move_entry_up"):
                    name = "screen.sgjourney.crystal_computer." + key
                    if name in original:
                        self.assertEqual(translated[name], original[name])

    def test_rebase_adding_a_new_control_fails_even_on_the_placeholder_page(self):
        screens = CLIENT / "screens/crystal_computer"
        widget = (CLIENT / "widgets/crystal_computer/CrystalComputerButton.java").read_text(encoding="utf-8")
        original = (screens / "PocketCrystalComputerCreateScreen.java").read_text(encoding="utf-8")
        for addition in (
            "addRenderableWidget(CrystalComputerButton.largeButton(x + 22, y + 12, true, a, b, button -> saveEntry()));",
            "addRenderableWidget(CrystalComputerButton.largeButton(widgetX(), height, true, a, b, b -> saveEntry()));",
            "addRenderableWidget(makeEditorButton());",
            "addWidget(new UpstreamCheckbox());",
        ):
            with self.subTest(addition=addition), self.assertRaisesRegex(ValueError, "Unsupported create memory screen"):
                compile_layout({"create": original + "\n" + addition}, widget)
        inherited = (screens / "PocketCrystalComputerScreen.java").read_text(encoding="utf-8")
        check_inherited_controls(inherited)
        with self.assertRaisesRegex(ValueError, "Unsupported inherited"):
            check_inherited_controls(inherited + "\naddRenderableWidget(icon);")

    def test_rebase_changes_placement_and_missing_controls_are_rejected(self):
        screens = CLIENT / "screens/crystal_computer"
        main = (screens / "PocketCrystalComputerMainScreen.java").read_text(encoding="utf-8")
        widget = (CLIENT / "widgets/crystal_computer/CrystalComputerButton.java").read_text(encoding="utf-8")
        rust, _ = compile_layout({"main": main.replace("posIndex * 18", "posIndex * 22")},
                                 widget.replace("ENTRY_BUTTON_WIDTH = 110", "ENTRY_BUTTON_WIDTH = 105"))
        self.assertIn("ENTRY: [f32; 7] = [19.0, 24.0, 105.0, 16.0, 0.0, 0.0, 22.0]", rust)
        with self.assertRaisesRegex(ValueError, "Unrecognized main memory action"):
            compile_layout({"main": main.replace("button -> pasteNewEntry()", "button -> newPastePolicy()")}, widget)

