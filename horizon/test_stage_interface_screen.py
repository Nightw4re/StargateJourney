from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import stage_interface_screen as conv

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"

class InterfaceScreens(unittest.TestCase):
    def test_original_layout_sprites_three_menus_and_upstream_spelling(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            (out/"src").mkdir()
            self.assertEqual(conv.stage(JAVA,out),3)
            generated=(out/"src/interface_screen_generated.rs").read_text()
            self.assertIn('"sgjourney:advanced_crystal_interface","sgjourney:advnaced_crystal_interface"',generated)
            self.assertIn("const SLOT:[f32;2]=[165.0,18.0]",generated)
            expected=JAVA.parents[3]/"resources/assets/sgjourney/textures/gui/interface"
            textures=out/"assets/sgjourney/textures/gui/interface"
            self.assertEqual(len(list(textures.glob("*.png"))),4)
            for image in textures.glob("*.png"):
                self.assertEqual(image.read_bytes(),(expected/image.name).read_bytes())
    def test_rebase_changes_input_width_and_length(self):
        original=conv.source
        def changed(p):
            text=original(p)
            return text.replace("124, 20, Component.translatable","128, 20, Component.translatable").replace("setMaxLength(19)","setMaxLength(15)") if p.name=="InterfaceScreen.java" else text
        with patch.object(conv,"source",changed),tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);(out/"src").mkdir()
            conv.stage(JAVA,out)
            generated=(out/"src/interface_screen_generated.rs").read_text()
            self.assertIn("128.0,20.0",generated)
            self.assertIn("LIMIT:usize=15",generated)
