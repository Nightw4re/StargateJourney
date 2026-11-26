import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import stage_notebook as stage

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"

class NotebookTest(unittest.TestCase):
    def test_item_packet_and_hand_follow_real_source(self):
        original=stage.source
        def changed(path):
            source=original(path)
            if path.name=="ItemInit.java":return source.replace('"archeologist_notebook"','"renamed_notebook"')
            if path.name=="ArcheologistNotebook.java":return source.replace("InteractionHand.MAIN_HAND","InteractionHand.OFF_HAND")
            if path.name.endswith("NotebookOpenScreenPacket.java"):return source.replace('"s2c_archeologist_notebook_update"','"renamed_screen"')
            return source
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"source",changed):
            pack=Path(folder)
            result=stage.stage(JAVA,pack)
            self.assertEqual(result["item"],"sgjourney:renamed_notebook")
            self.assertEqual(result["packet"],"sgjourney:renamed_screen")
            self.assertIn("menu texture", result["upstream_screen"])
            self.assertIn("menu blur", result["upstream_screen"])
            self.assertIn("FLAG_HAND:Hand=Hand::Off",(pack/"src/notebook_generated.rs").read_text())

    def test_upstream_screen_content_requires_conversion(self):
        original=stage.source
        def activated(path):
            source=original(path)
            if path.name=="ArcheologistNotebookScreen.java":
                return source.rsplit("}",1)[0]+"public void render() { drawPages(); } }"
            return source
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"source",activated):
            with self.assertRaisesRegex(ValueError,"screen implementation"):
                stage.stage(JAVA,Path(folder))
