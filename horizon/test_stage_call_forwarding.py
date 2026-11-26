from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stage_call_forwarding as converter


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"


class CallForwardingSource(unittest.TestCase):
    def generate(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "rules.rs"
            converter.stage(JAVA, target)
            return target.read_text(encoding="utf-8")

    def test_both_original_candidate_scopes_and_traveler_policy(self):
        rust = self.generate()
        self.assertIn("exists && !is_receiver && !is_sender && !connected() && !forwarding()", rust)
        self.assertIn("living && !spectator", rust)
        self.assertIn("FIRST_ALTERNATE: usize = 1", rust)

    def test_drawer_slots_and_item_id_are_extracted_from_java(self):
        rust = self.generate()
        self.assertIn("DRAWER_SLOTS: std::ops::Range<u32> = 1..9", rust)
        self.assertIn('DRAWER_ITEM: &str = "sgjourney:call_forwarding_device"', rust)
        source = converter.source

        def changed(path):
            value = source(path)
            if path.name == "CrystalDHDEntity.java":
                return value.replace("for(int i = 1; i < 9; i++)", "for(int i = 2; i < 8; i++)")
            if path.name == "ItemInit.java":
                return value.replace('"call_forwarding_device"', '"rebased_call_forwarding_device"')
            return value

        with patch.object(converter, "source", changed):
            rust = self.generate()
        self.assertIn("DRAWER_SLOTS: std::ops::Range<u32> = 2..8", rust)
        self.assertIn('DRAWER_ITEM: &str = "sgjourney:rebased_call_forwarding_device"', rust)

    def test_candidate_rebase_follows_both_branches_in_source_order(self):
        source = converter.source

        def changed(path):
            value = source(path)
            if path.name == "SGJourneyStargate.java":
                return value.replace("!reroutedStargate.isConnected() && !reroutedStargate.doCallForwarding()",
                                     "!reroutedStargate.doCallForwarding() && !reroutedStargate.isConnected()")
            return value

        with patch.object(converter, "source", changed):
            self.assertIn("!forwarding() && !connected()", self.generate())

    def test_receiver_termination_threshold_is_regenerated(self):
        self.assertIn("sending || receiver_count == 1", self.generate())
        source = converter.source

        def changed(path):
            value = source(path)
            if path.name == "StargateConnection.java":
                return value.replace("if(this.dialedStargates.size() == 1)", "if(this.dialedStargates.size() == 2)")
            return value

        with patch.object(converter, "source", changed):
            self.assertIn("sending || receiver_count == 2", self.generate())

    def test_donor_policy_preserves_original_short_circuit_order(self):
        self.assertIn("allows() && can_extract()", self.generate())
        source = converter.source

        def changed(path):
            value = source(path)
            if path.name == "StargateConnection.java":
                return value.replace("dialedStargate.canPowerFromOtherSide() && dialedStargate.canExtract(energyDraw)",
                                     "dialedStargate.canExtract(energyDraw) && dialedStargate.canPowerFromOtherSide()")
            return value

        with patch.object(converter, "source", changed):
            self.assertIn("can_extract() && allows()", self.generate())

    def test_changed_region_lookup_is_not_silently_accepted(self):
        source = converter.source

        def changed(path):
            value = source(path)
            if path.name == "SGJourneyStargate.java":
                return value.replace("connectionType == StargateConnection.Type.SYSTEM_WIDE",
                                     "connectionType == StargateConnection.Type.EXTRAGALACTIC")
            return value

        with patch.object(converter, "source", changed):
            with self.assertRaisesRegex(ValueError, "same-region scope"):
                self.generate()

    def test_unknown_different_branch_is_refused(self):
        source = converter.source

        def changed(path):
            value = source(path)
            if path.name == "SGJourneyStargate.java":
                return value.replace("!reroutedStargate.isConnected()", "reroutedStargate.isConnected()", 1)
            return value

        with patch.object(converter, "source", changed):
            with self.assertRaisesRegex(ValueError, "acceptance differ"):
                self.generate()
