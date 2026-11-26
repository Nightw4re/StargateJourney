from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import stage_auto_dialer

MAIN=Path(__file__).resolve().parents[1]/"src/main"
JAVA=MAIN/"java/net/povstalec/sgjourney"

class AutoDialerStage(TestCase):
    def test_source_layout_messages_and_texture(self):
        with TemporaryDirectory() as tmp:
            pack=Path(tmp)
            report=stage_auto_dialer.stage(JAVA,MAIN/"resources",pack)
            self.assertEqual((report["source_radius"],report["reserve_ticks"]),(16,200))
            src=(pack/"src/auto_dialer_generated.rs").read_text()
            self.assertIn('FIELD:[f32;4]=[5.0,20.0,176.0,20.0]',src)
            self.assertIn("message.sgjourney.stargate.info.connection_established.intergalactic",src)
            path=Path("assets/sgjourney/textures/gui/auto_dialer_gui.png")
            self.assertEqual((pack/path).read_bytes(),(MAIN/"resources"/path).read_bytes())

    def test_rebase_changes_honor_ui_range_and_reserve(self):
        read=stage_auto_dialer.source
        def changed(path):
            text=read(path)
            if path.name=="AutoDialerScreen.java":return text.replace("editBox.setMaxLength(28)","editBox.setMaxLength(35)")
            if path.name=="AutoDialerItem.java":return text.replace("getPowerDraw(false) * 200","getPowerDraw(false) * 77").replace("getOnPos().above(), 16","getOnPos().above(), 23")
            return text
        with TemporaryDirectory() as tmp,patch.object(stage_auto_dialer,"source",changed):
            pack=Path(tmp)
            report=stage_auto_dialer.stage(JAVA,MAIN/"resources",pack)
            self.assertEqual((report["source_radius"],report["reserve_ticks"]),(23,77))
            self.assertIn("MAX_TEXT:i32=35",(pack/"src/auto_dialer_generated.rs").read_text())

