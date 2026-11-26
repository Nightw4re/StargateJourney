"""Verify upstream GDO bindings, artwork and data-driven shield feedback without a game."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_gdo

ROOT=Path(__file__).resolve().parents[1]/"src/main"
JAVA=ROOT/"java/net/povstalec/sgjourney"
RESOURCES=ROOT/"resources"


class GdoConversion(unittest.TestCase):
    def test_original_gui_packets_and_key_bindings(self):
        with TemporaryDirectory() as tmp:
            stage=Path(tmp)
            data=stage_gdo.stage(JAVA,RESOURCES,stage)
            self.assertEqual((data["item"],data["buttons"],data["keybindings"]),("sgjourney:gdo",13,13))
            bindings=(stage/"src/gdo_generated.rs").read_text(encoding="utf8")
            for name in ("s2c_gdo_open_screen","c2s_gdo_update","gdo.error.no_nearby_stargate","gdo.error.stargate_not_connected"):
                self.assertIn(name,bindings)
            for n in range(10):
                self.assertIn(f'("keypad.{n}",{n})',bindings)
                self.assertIn(f'("{n}",{n})',bindings)
            for name in ("gdo_widgets","gdo_background"):
                asset=Path("assets/sgjourney/textures/gui/gdo")/(name+".png")
                self.assertEqual((RESOURCES/asset).read_bytes(),(stage/asset).read_bytes())

    def test_rebase_changes_radius_button_and_status_at_source(self):
        original=stage_gdo.source
        def changed(path):
            text=original(path)
            if path.name=="GDOScreen.java":
                return text.replace("x + 75, y + 37","x + 82, y + 38")
            if path.name=="GDOItem.java":
                return text.replace("shieldingProgress < 70","shieldingProgress < 71")
            if path.name=="CommonTransmissionConfig.java":
                return text.replace('distance", 20','distance", 31')
            return text
        with TemporaryDirectory() as tmp,patch.object(stage_gdo,"source",changed):
            pack=Path(tmp)
            result=stage_gdo.stage(JAVA,RESOURCES,pack)
            generated=(pack/"src/gdo_generated.rs").read_text()
            self.assertIn("(7,[82,38",generated)
            self.assertIn("percent < 71",generated)
            self.assertEqual(result["radio_radius"],31)

