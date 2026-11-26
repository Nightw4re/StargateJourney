import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import stage_protected_explosions as stage

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"

class ExplosionProtection(unittest.TestCase):
    def test_permissions_are_inherited_across_registered_blocks_and_entity_types(self):
        with tempfile.TemporaryDirectory() as folder:
            pack=Path(folder);(pack/"src").mkdir()
            report=stage.stage(JAVA,pack)
            self.assertEqual(len(report["affected_blocks"]),29)
            self.assertIn("sgjourney:ancient_transport_rings",report["affected_blocks"])
            self.assertIn("tollan_ring",report["gate_owner_lookup"])
            self.assertIn("sgjourney:tollan_stargate",report["gate_bases"])
            self.assertNotIn("sgjourney:tollan_ring",report["gate_bases"])
            self.assertEqual(len(report["registered_options"]),10)
            self.assertEqual(report["energy_inventories"],["sgjourney:ancient_transport_rings","sgjourney:goauld_ring_panel","sgjourney:goauld_transport_rings"])
            self.assertEqual(report["energy_slot_limit"],1)
            rows=stage.stage(JAVA,None)
            self.assertEqual(rows["protected_zpm_plug_permissions"],("Number",0,0,4))

    def test_non_player_exemption_polarity_and_new_registration_after_rebase(self):
        read=stage.source
        def changed(path):
            s=read(path)
            if path.name=="ProtectedBlock.java":
                return s.replace("return !CommonPermissionConfig.", "return CommonPermissionConfig.")
            if path.name=="BlockInit.java":
                return s.replace('registerBlock("zpm_port"', 'registerBlock("rebased_port"')
            return s
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"source",changed):
            pack=Path(folder);(pack/"src").mkdir()
            report=stage.stage(JAVA,pack)
            self.assertIn("sgjourney:rebased_port",report["affected_blocks"])
            compiled=(pack/"src/protected_explosions_generated.rs").read_text()
            self.assertIn("fn non_player(ignore:bool)->bool {ignore}",compiled)

    def test_energy_slot_capacity_tracks_both_java_handlers_and_rejects_partial_changes(self):
        import re
        files={"EnergySlotBlockEntity.java","TransporterControllerEntity.java"}
        changed_files=set(files)
        read=stage.source
        def changed(path):
            code=read(path)
            if path.name in changed_files:
                return re.sub(r"(int getSlotLimit\(int slot\)\s*\{\s*return )1;", r"\g<1>3;", code)
            return code
        with tempfile.TemporaryDirectory() as folder,patch.object(stage,"source",changed):
            pack=Path(folder);(pack/"src").mkdir()
            self.assertEqual(stage.stage(JAVA,pack)["energy_slot_limit"],3)
            changed_files.pop()
            with self.assertRaisesRegex(ValueError,"one shared policy"):
                stage.stage(JAVA,pack)

    def test_changed_mod_event_is_not_silently_ignored(self):
        read=stage.source
        def changed(path):
            s=read(path)
            return s.replace("getAffectedBlocks().removeIf","getAffectedBlocks().removeAll") if path.name=="ForgeEvents.java" else s
        with patch.object(stage,"source",changed),self.assertRaisesRegex(ValueError,"onDetonate"):
            stage.stage(JAVA,None)
