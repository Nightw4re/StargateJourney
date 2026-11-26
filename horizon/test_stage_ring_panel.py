import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stage_ring_panel import generate


class RingPanelConversionTests(unittest.TestCase):
    def test_original_geometry_energy_and_widget_assets(self):
        main = Path(__file__).resolve().parents[1] / "src/main"
        source = main / "java/net/povstalec/sgjourney"
        assets = main / "resources/assets/sgjourney"
        with TemporaryDirectory() as temp:
            work = Path(temp)
            java = work / "java"
            files = (
                "client/screens/RingPanelScreen.java", "client/widgets/RingPanelButton.java",
                "StargateJourney.java", "common/block_entities/tech/EnergyBlockEntity.java",
                "client/widgets/SGJourneyButton.java", "common/misc/TransporterControllerButton.java",
                "common/block_entities/transporter_controller/GoauldRingPanelEntity.java",
                "common/block_entities/transporter_controller/TransporterControllerEntity.java",
                "common/sgjourney/TransporterID.java", "common/misc/LocatorHelper.java", "common/blocks/transporter_controller/GoauldRingPanelBlock.java",
                "common/block_entities/ProtectedBlockEntity.java", "common/menu/RingPanelMenu.java", "common/config/CommonTransporterConfig.java",
                "common/config/CommonPermissionConfig.java", "common/config/StargateJourneyConfig.java", "common/init/SoundInit.java",
                "common/blocks/transporter_controller/TransporterControllerBlock.java", "common/init/BlockInit.java",
                "common/init/ItemInit.java", "common/items/crystals/CommunicationCrystalItem.java",
            )
            for relative in files:
                (java / relative).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(source / relative, java / relative)
            screen = java / files[0]
            screen.write_text(screen.read_text().replace("new RingPanelButton(x + 51, y + 48,",
                                                         "new RingPanelButton(x + 49, y + 48,"), encoding="utf-8")
            config = java / "common/config/CommonTransporterConfig.java"
            config.write_text(config.read_text().replace('"server.goauld_ring_panel_button_press_energy_cost", 5_000L',
                                                         '"server.goauld_ring_panel_button_press_energy_cost", 7_500L'))
            controller = java / "common/block_entities/transporter_controller/TransporterControllerEntity.java"
            controller.write_text(controller.read_text().replace("CONTROLLER_INFO_DISTANCE = 5","CONTROLLER_INFO_DISTANCE = 11"))
            stage = work / "stage"
            generate(stage, java, assets)
            module = (stage / "src/ring_panel_generated.rs").read_text()
            self.assertIn("[49.0, 48.0, 32.0, 16.0]", module)
            self.assertIn("COST: i64 = 7500;", module)
            self.assertIn("FEEDBACK_RADIUS: f64 = 11.0;", module)
            self.assertIn("POWER_RADIUS: f64 = 3.0;", module)
            self.assertIn('PROTECTED_TAG: &str = "protected";', module)
            self.assertIn('TITLE: &str = "screen.sgjourney.ring_panel";', module)
            self.assertIn("message.sgjourney.ring_remote.error.transport_rings_busy", module)
            menu = java / "common/menu/RingPanelMenu.java"
            original_menu = menu.read_text()
            menu.write_text(original_menu.replace("super(MenuInit.RING_PANEL_PROTECTED.get(), containerId, inventory, entity);",
                                                 "super(MenuInit.RING_PANEL_PROTECTED.get(), containerId, inventory, entity); addSlot(customSlot);"))
            with self.assertRaisesRegex(ValueError,"protected inventory"):
                generate(stage, java, assets)
            menu.write_text(original_menu)
            root = java / "StargateJourney.java"
            original_registration = root.read_text(encoding="utf-8")
            root.write_text(original_registration.replace(
                "BlockEntityInit.GOAULD_RING_PANEL.get(), EnergyBlockEntity::getEnergyHandler",
                "BlockEntityInit.GOAULD_RING_PANEL.get(), UnsupportedEnergy::getEnergyHandler",
            ), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "GOAULD_RING_PANEL"):
                generate(stage, java, assets)
            root.write_text(original_registration, encoding="utf-8")
            self.assertIn('"sgjourney:advanced_memory_crystal"', module)
            self.assertEqual((assets / "textures/gui/ring_panel_widgets.png").read_bytes(),
                             (stage / "assets/sgjourney/textures/gui/ring_panel_widgets.png").read_bytes())
            screen.write_text(screen.read_text().replace("menu.pressButton(0);", "menu.pressButton(1);"))
            with self.assertRaisesRegex(ValueError, "handlers and controller slots"):
                generate(stage, java, assets)

