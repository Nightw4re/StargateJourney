import unittest
from pathlib import Path

from stage_ring_tooltips import emit, extract


class RingTooltipConversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/client/screens/RingPanelScreen.java"
        cls.screen = path.read_text(encoding="utf-8-sig")

    def test_original_hotspots_bind_to_live_fields(self):
        groups = extract(self.screen)
        self.assertEqual([rect for rect, _ in groups],
                         [[165, 30, 6, 64], [136, 51, 16, 6], [136, 63, 16, 6],
                          [136, 75, 16, 6], [136, 87, 16, 6]])
        self.assertEqual(groups[0][1], [("tooltip.sgjourney.energy_buffer", "Gauge", "Append")])
        self.assertIn(("tooltip.sgjourney.transporter.connection_range", "Range", "Argument"), groups[1][1])
        self.assertIn(("info.sgjourney.networks", "Networks", "Append"), groups[-1][1])
        self.assertIn(("tooltip.sgjourney.ring_panel.transporter_energy", "Stored", "Append"), groups[2][1])

    def test_upstream_repositioning_and_accessors_drive_rust(self):
        changed = self.screen.replace("136, 87, mouseX", "137, 88, mouseX")
        changed = changed.replace('"info.sgjourney.networks"', '"info.sgjourney.linked_networks"')
        changed = changed.replace("menu.getEnergyTarget()", "menu.getTransporterEnergy()")
        rust = emit(extract(changed))
        self.assertIn("[137.0, 88.0, 16.0, 6.0]", rust)
        self.assertIn('("info.sgjourney.linked_networks", Field::Networks, Style::Append)', rust)
        self.assertIn('("tooltip.sgjourney.energy_target", Field::Stored, Style::Append)', rust)
        with self.assertRaisesRegex(ValueError, "Unknown ring panel tooltip value"):
            extract(changed.replace("menu.getEnergyReach()", "menu.customRange()"))

