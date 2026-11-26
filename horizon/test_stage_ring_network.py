import unittest
from pathlib import Path

from stage_ring_network import extract


class NetworkPageConversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        java = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"
        cls.panel = (java / "block_entities/transporter_controller/GoauldRingPanelEntity.java").read_text(encoding="utf8")
        cls.buttons = (java / "misc/TransporterControllerButton.java").read_text(encoding="utf8")

    def test_original_layout(self):
        spec = extract(self.panel, self.buttons)
        self.assertEqual([0, 1, 2, 3, 5], spec["slots"])
        self.assertEqual(4, spec["return_slot"])

    def test_rebased_sprite_and_tooltip_are_used(self):
        buttons = self.buttons.replace("NETWORK(2,", "NETWORK(17,")
        panel = self.panel.replace("tooltip.sgjourney.ring_panel.button.no_transporter_in_network", "test.changed")
        spec = extract(panel, buttons)
        self.assertEqual(17, spec["network_sprite"])
        self.assertEqual("test.changed", spec["no_target"])

    def test_unknown_search_policy_is_reported(self):
        panel = self.panel.replace("findNearestTransportersInDimension", "findNearestTransportersInRegion")
        with self.assertRaisesRegex(ValueError, "Unrecognized ring network page"):
            extract(panel, self.buttons)
