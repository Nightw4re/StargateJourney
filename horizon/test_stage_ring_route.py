"""Exercise the real route converter against modified upstream Java files."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from stage_ring_route import generate_route


class RingRouteConversion(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        main = Path(__file__).resolve().parents[1] / "src/main"
        java = Path("java/net/povstalec/sgjourney")
        self.java = root / java
        self.stage = root / "out"
        (self.stage / "src").mkdir(parents=True)
        for relative in (
            "common/menu/TransportRingsMenu.java", "client/screens/TransportRingsScreen.java",
            "common/init/BlockEntityInit.java", "common/init/ItemInit.java", "common/init/MenuInit.java",
            "common/config/CommonTransporterConfig.java", "common/config/StargateJourneyConfig.java",
            "common/config/CommonPermissionConfig.java", "common/sgjourney/TransporterID.java",
            "common/data/BlockEntityList.java", "common/sgjourney/TransporterConnection.java",
            "common/block_entities/transporter_controller/TransporterControllerEntity.java",
        ):
            target = self.java / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(main / java / relative, target)
        rings = java / "common/block_entities/transporter"
        shutil.copytree(main / rings, root / rings)
        textures = Path("resources/assets/sgjourney/textures/gui/transporter")
        shutil.copytree(main / textures, root / textures)

    def replace(self, relative, old, new):
        path = self.java / relative
        original = path.read_text(encoding="utf-8")
        self.assertIn(old, original, f"Fixture input changed in {relative}")
        path.write_text(original.replace(old, new), encoding="utf-8")

    def convert(self):
        generate_route(self.java, self.stage)
        return (self.stage / "src/ring_route_generated.rs").read_text(encoding="utf-8")

    def test_rebase_updates_cost_and_drawer_layout(self):
        self.replace("common/config/CommonTransporterConfig.java",
                     '"server.transporter_transport_distance_energy_cost", 400L',
                     '"server.transporter_transport_distance_energy_cost", 217L')
        menu = "common/menu/TransportRingsMenu.java"
        self.replace(menu, "energyItemHandler, 0, 142, 17", "energyItemHandler, 0, 98, 71")
        output = self.convert()
        self.assertIn("DISTANCE_COST: i64 = 217;", output)
        self.assertIn("[98.0,71.0]", output)
        self.replace(menu, "energyItemHandler, 0, 98, 71", "energyItemHandler, 7, 98, 71")
        with self.assertRaisesRegex(ValueError, "inventory mapping changed"):
            self.convert()

    def test_identity_tag_tracks_java_and_new_sampler_requires_review(self):
        source = "common/sgjourney/TransporterID.java"
        self.replace(source, '"transporter_id"', '"ring_id_v2"')
        self.assertIn('ID_TAG: &str = "ring_id_v2";', self.convert())
        self.replace(source, "MAX_SYMBOL + 1, seed, false", "MAX_SYMBOL + 1, seed, true")
        with self.assertRaisesRegex(ValueError, "ID sampler"):
            self.convert()

    def test_removal_of_duplicate_retry_requires_review(self):
        self.replace("common/data/BlockEntityList.java", "while(containsTransporter(transporterID))", "while(false)")
        with self.assertRaisesRegex(ValueError, "ID uniqueness"):
            self.convert()

    def test_changed_chunk_lifetime_requires_review(self):
        self.replace("common/block_entities/transporter/AbstractTransportRingsEntity.java",
                     "loadChunk(connected);", "loadChunk(true);")
        with self.assertRaisesRegex(ValueError, "chunk lifetime"):
            self.convert()

    def test_zero_cost_and_capacity_limits_are_kept_per_platform(self):
        config = "common/config/CommonTransporterConfig.java"
        for key, old, new in (
            ("transporter_transport_distance_energy_cost", "400L", "0L"),
            ("transporter_transport_energy_cost", "5_000L", "0L"),
            ("ancient_transport_rings_energy_capacity", "1_000_000", "9_223_372_036_854_775_807L"),
            ("ancient_transport_rings_max_energy_receive", "1_000_000", "0L"),
            ("goauld_transport_rings_energy_capacity", "1_000_000", "0L"),
            ("goauld_transport_rings_max_energy_receive", "1_000_000", "4_294_967_295L"),
        ):
            self.replace(config, f'"server.{key}", {old},', f'"server.{key}", {new},')
        self.replace("common/config/StargateJourneyConfig.java", 'false,\n\t\t\t\t"Disable energy requirements',
                     'true,\n\t\t\t\t"Disable energy requirements')
        output = self.convert()
        for declaration in (
            "DISTANCE_COST: i64 = 0;", "BASE_COST: i64 = 0;", "REQUIRE_ENERGY: bool = false;",
            '("sgjourney:ancient_transport_rings", 0, 9223372036854775807)',
            '("sgjourney:goauld_transport_rings", 1, 0)',
            '("sgjourney:ancient_transport_rings", 0)', '("sgjourney:goauld_transport_rings", 4294967295)',
        ):
            with self.subTest(declaration=declaration):
                self.assertIn(declaration, output)

    def test_receive_limit_matches_horizon_energy_handler(self):
        relative = "common/config/CommonTransporterConfig.java"
        setting = '"server.ancient_transport_rings_max_energy_receive"'
        previous = "1_000_000"
        for value in [4294967294, 4294967295, 4294967296]:
            with self.subTest(value=value):
                literal = f"{value:_}L"
                self.replace(relative, f"{setting}, {previous},", f"{setting}, {literal},")
                previous = literal
                if value <= 4294967295:
                    self.assertIn(f'("sgjourney:ancient_transport_rings", {value}),', self.convert())
                else:
                    before = (self.stage / "src/ring_route_generated.rs").read_bytes()
                    with self.assertRaisesRegex(ValueError, (
                        r"server\.ancient_transport_rings_max_energy_receive=4294967296 "
                        r"for sgjourney:ancient_transport_rings exceeds Horizon's u32 energy transfer limit \(4294967295\)"
                    )):
                        self.convert()
                    self.assertEqual((self.stage / "src/ring_route_generated.rs").read_bytes(), before)

    def test_system_wide_route_uses_java_surcharge_crystal_slot_and_relay_policy(self):
        self.replace("common/config/CommonTransporterConfig.java",
                     '"server.transporter_dimension_transport_energy_cost", 50_000L',
                     '"server.transporter_dimension_transport_energy_cost", 53_247L')
        output = self.convert()
        self.assertIn("DIMENSION_COST: i64 = 53247;", output)
        self.assertIn("MATERIALIZATION_SLOT: i32 = 0;", output)
        self.assertIn("RELAY_AVAILABLE: bool = false;", output)
        self.replace("common/sgjourney/TransporterConnection.java", "//TODO Relay logic\n\t\treturn false;",
                     "return checkRemoteStargate(server);")
        with self.assertRaisesRegex(ValueError, "isRelayed"):
            self.convert()

    def test_registration_network_and_link_distance_change_together(self):
        self.replace("common/block_entities/transporter/AncientTransportRingsEntity.java",
                     "pos, state, 0);", "pos, state, 42);")
        self.replace("common/block_entities/transporter_controller/TransporterControllerEntity.java",
                     "DEFAULT_CONNECTION_DISTANCE = 16;", "DEFAULT_CONNECTION_DISTANCE = 0;")
        output = self.convert()
        self.assertIn('("sgjourney:ancient_transport_rings", 42,', output)
        self.assertIn("LINK_RANGE: i32 = 0;", output)

