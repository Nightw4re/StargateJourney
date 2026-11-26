import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import stage_protected_commands as stage

ROOT=Path(__file__).resolve().parents[1]
JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"
ASSETS=ROOT/"src/main/resources/assets/sgjourney"

class ProtectionCommands(unittest.TestCase):
    def test_both_command_paths_permissions_labels_and_state_are_original(self):
        read=stage.source
        def changed(path):
            s=read(path)
            if path.name=="CommandInit.java":
                s=s.replace('literal("protection")','literal("rebasedProtection")').replace('protected_block_set','new_block_set')
            return s
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"source",changed):
            pack=Path(folder);(pack/"src").mkdir()
            result=stage.stage(JAVA,ASSETS,pack)
            self.assertEqual(result["protected_commands"],["sgjourney rebasedProtection set","sgjourney rebasedProtection unset"])
            data=(pack/"src/protected_commands_generated.rs").read_text()
            self.assertIn('set <pos:block_pos>',data)
            self.assertIn('permission:2, value:true, changed:("message.sgjourney.command.new_block_set","light_purple")',data)
            self.assertIn('value:false',data)
            self.assertIn("forceStellarUpdate",result["deferred_commands"])
    def test_reordered_stellar_update_cannot_silently_keep_its_old_report(self):
        read=stage.source
        def changed(path):
            s=read(path)
            if path.name=="StargateNetwork.java":return s.replace("Universe.get(server).eraseUniverseInfo();","")
            return s
        with tempfile.TemporaryDirectory() as folder,patch.object(stage,"source",changed):
            pack=Path(folder);(pack/"src").mkdir()
            with self.assertRaisesRegex(ValueError,"ordered Stellar Update"):
                stage.stage(JAVA,ASSETS,pack)
