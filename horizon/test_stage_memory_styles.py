import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_memory_styles as style
import stage_crystal_memory as memory

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"

class MemoryStyles(unittest.TestCase):
    def test_result_colors_and_widget_decorations_regenerate_after_rebase(self):
        old=style.source
        def changed(path):
            text=old(path)
            if path.name=="StargateConnectionEntry.java":
                return text.replace("return ChatFormatting.DARK_BLUE","return ChatFormatting.LIGHT_PURPLE")
            if path.name=="PocketCrystalComputerMainScreen.java":
                return text.replace("withStyle(ChatFormatting.BLUE).append(memoryEntry.toComponent())","withStyle(ChatFormatting.RED).append(memoryEntry.toComponent())")
            return text
        with tempfile.TemporaryDirectory() as folder, patch.object(style,"source",changed):
            pack=Path(folder);(pack/"src").mkdir()
            report=style.stage(JAVA,pack)
            self.assertEqual(len(report["connection_result_styles"]),3)
            self.assertEqual(report["entry_type_labels"],8)
            built=(pack/"src/memory_styles_generated.rs").read_text()
            self.assertIn('const INDEX:Ink=Ink("red",0xffff5555)',built)
            self.assertIn('"tooltip.sgjourney.stargate_connection_result"=>Some(Ink("light_purple",0xffff55ff))',built)

    def test_new_java_hash_code_stops_the_identity_fallback(self):
        old=memory.source
        def changed(path):
            text=old(path)
            if path.name=="StargateConnection.java":
                return text.replace("public static class Result\n\t{","public static class Result\n\t{\npublic int hashCode(){return 0;}")
            return text
        with patch.object(memory,"source",changed):
            with self.assertRaisesRegex(ValueError,"hashCode"):
                memory.connection_displays(JAVA,old(JAVA/"common/sgjourney/memory_entry/MemoryEntry.java"))
