"""Exercise the command converter on a real and an updated Java command tree."""
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPT = Path(__file__).with_name("stage-commands.py")
SPEC = importlib.util.spec_from_file_location("stage_commands", SCRIPT)
commands = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(commands)
JAVA = SCRIPT.parents[1] / "src/main/java/net/povstalec/sgjourney"


class CommandRegistrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.registration = self.root / "common/init/CommandInit.java"
        self.registration.parent.mkdir(parents=True)
        transporter = Path("common/sgjourney/TransporterID.java")
        (self.root / transporter).parent.mkdir(parents=True)
        shutil.copyfile(JAVA / transporter, self.root / transporter)
        address = Path("common/sgjourney/Address.java")
        shutil.copyfile(JAVA / address, self.root / address)
        helper = Path("common/misc/ComponentHelper.java")
        (self.root / helper).parent.mkdir(parents=True)
        shutil.copyfile(JAVA / helper, self.root / helper)
        shutil.copyfile(JAVA / "StargateJourney.java", self.root / "StargateJourney.java")
        shutil.copyfile(JAVA / "common/init/CommandInit.java", self.registration)
        (self.root / "common/data").mkdir()
        for network in ("StargateNetwork", "TransporterNetwork"):
            relative = Path("common/data") / (network + ".java")
            shutil.copyfile(JAVA / relative, self.root / relative)
        for rel in ("common/sgjourney/SpaceLocation.java", "common/sgjourney/AddressRegion.java", "common/sgjourney/Galaxy.java", "common/data/Universe.java",
                    "common/data/BlockEntityList.java", "common/data/ConduitNetworks.java"):
            shutil.copyfile(JAVA / rel, self.root / rel)
        events = Path("common/events/ForgeEvents.java")
        (self.root / events).parent.mkdir()
        shutil.copyfile(JAVA / events, self.root / events)

    def generate(self):
        with redirect_stdout(io.StringIO()):
            commands.generate(self.root, self.root / "out")
        return (self.root / "out/src/commands_generated.rs").read_text(encoding="utf-8")

    def test_commands_follow_upstream_literals_and_permissions(self):
        before = self.generate()
        self.assertIn('sgjourney stargateNetwork getAllStargates <dimension:id>', before)
        self.assertIn('("sgjourney stargateNetwork settings get",0,None)',before)
        self.assertIn('("sgjourney stargateNetwork settings randomAddressFromSeed set true",2,Some((2,true)))',before)
        source = self.registration.read_text(encoding="utf-8")
        self.registration.write_text(source.replace('"getAllStargates"', '"listGates"')
                                     .replace("hasPermission(2)", "hasPermission(4)"), encoding="utf-8")
        after = self.generate()
        self.assertIn('sgjourney stargateNetwork listGates <dimension:id>', after)
        self.assertIn('handler: Handler::ListGates', after)
        self.assertNotIn('getAllStargates', after)
        self.assertIn('("sgjourney stargateNetwork settings randomAddressFromSeed set true",4,Some((2,true)))',after)
        self.assertEqual(after.count('permission: 4,'), 4)

    def test_ring_command_and_output_follow_java(self):
        rust = self.generate()
        self.assertIn("sgjourney transporterNetwork getAllTransporters <dimension:id>", rust)
        self.assertIn("handler: Handler::ListTransporters", rust)
        message = "message.sgjourney.command.get_transporters.no_transporters"
        self.assertIn(message, (self.root / "out/assets/sgjourney/lang/en_us.json").read_text(encoding="utf-8"))
        self.assertIn(f'RING_EMPTY: &str = "{message}"', rust)
        source = self.registration.read_text(encoding="utf-8")
        self.registration.write_text(source.replace('"getAllTransporters"', '"knownRings"')
                                     .replace("-------------------------", "========"), encoding="utf-8")
        after = self.generate()
        self.assertIn("sgjourney transporterNetwork knownRings <dimension:id>", after)
        self.assertIn('RING_SEPARATOR: &str = "========"', after)
        self.assertNotIn("getAllTransporters", after)

    def test_network_version_commands_follow_source_registration_and_revision(self):
        generated = self.generate()
        self.assertIn('("sgjourney stargateNetwork version", 0, 22, '
                      '"message.sgjourney.command.stargate_network_version", ": ", "green")', generated)
        self.assertIn('("sgjourney transporterNetwork version", 0, 3, '
                      '"message.sgjourney.command.transporter_network_version", ": ", "green")', generated)
        network = self.root / "common/data/TransporterNetwork.java"
        network.write_text(network.read_text(encoding="utf-8").replace("UPDATE_VERSION = 3", "UPDATE_VERSION = 6"),
                           encoding="utf-8")
        text = self.registration.read_text(encoding="utf-8")
        self.registration.write_text(text.replace('"version"', '"revision"').replace("hasPermission(0)", "hasPermission(1)"),
                                     encoding="utf-8")
        self.assertIn('("sgjourney transporterNetwork revision", 1, 6, ', self.generate())
        startup = self.root / "common/events/ForgeEvents.java"
        startup.write_text(startup.read_text(encoding="utf-8").replace("TransporterNetwork.get(server).updateNetwork();", ""),
                           encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "TransporterNetwork startup version lifecycle"):
            self.generate()

    def test_interactive_transporter_style_and_coordinate_labels_update_from_java(self):
        source = self.registration.read_text(encoding="utf-8")
        self.registration.write_text(source.replace("getID().toComponent(true)", "getID().toComponent(false)"),
                                     encoding="utf-8")
        helper = self.root / "common/misc/ComponentHelper.java"
        helper.write_text(helper.read_text(encoding="utf-8").replace('"[X: "', '"[East: "'), encoding="utf-8")
        transporter = self.root / "common/sgjourney/TransporterID.java"
        original = transporter.read_text(encoding="utf-8")
        transporter.write_text(original.replace("ChatFormatting.DARK_AQUA", "ChatFormatting.BLUE"), encoding="utf-8")
        rust = self.generate()
        self.assertIn("RING_COPY: bool = false", rust)
        self.assertIn('RING_ID_COLOR: &str = "blue"', rust)
        self.assertIn('RING_POS_LABELS: [&str; 4] = ["[East: ", " Y: ", " Z: ", "]"]', rust)
        self.assertIn("message.sgjourney.click_to_copy.transporter_id",
                      (self.root / "out/assets/sgjourney/lang/en_us.json").read_text(encoding="utf-8"))
        transporter.write_text(original.replace("Action.COPY_TO_CLIPBOARD", "Action.RUN_COMMAND"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "command text component"):
            self.generate()

    def test_gate_listing_preserves_the_copyable_address_from_java(self):
        self.assertIn("GATE_COPY: bool = true", self.generate())
        source = self.registration.read_text(encoding="utf-8")
        self.registration.write_text(source.replace("get9ChevronAddress().toComponent(true)",
                                                    "get9ChevronAddress().toComponent(false)"), encoding="utf-8")
        self.assertIn("GATE_COPY: bool = false", self.generate())
        address = self.root / "common/sgjourney/Address.java"
        source = address.read_text(encoding="utf-8")
        address.write_text(source.replace("ClickEvent.Action.COPY_TO_CLIPBOARD", "ClickEvent.Action.RUN_COMMAND"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "gate listing address component"):
            self.generate()

    def test_diagnostic_registration_output_and_order_follow_rebased_java(self):
        original = self.registration.read_text(encoding="utf8")
        target = original.index("private static int printDebugInfo(")
        self.registration.write_text(original[:target].replace('"debugInfo"', '"inspect"').replace("hasPermission(2)", "hasPermission(4)") +
            original[target:].replace("Universe.get(server).printAddressRegions();", "TEMP();")
                .replace("Universe.get(server).printGalaxies();", "Universe.get(server).printAddressRegions();")
                .replace("TEMP();", "Universe.get(server).printGalaxies();")
                .replace("Printed info onto the console", "Diagnostics done"), encoding="utf8")
        nested = self.root/"common/data/Universe.java"
        nested.write_text(nested.read_text(encoding="utf8").replace("[Galaxies]", "[Updated galaxies]"),encoding="utf8")
        text = self.generate()
        self.assertIn('("sgjourney inspect", 4)', text)
        self.assertIn('DEBUG_PRINTED: &str = "Diagnostics done"', text)
        self.assertLess(text.index('DebugAction::Heading("[Updated galaxies]")'),text.index("DebugAction::Regions"))
        for key in ("Locations","Galaxies","Regions","Gates","RegionGates","DimensionGates","Connections",
                    "Transporters","DimensionTransporters","Conduits"):
            self.assertEqual(text.count("DebugAction::"+key+"," ) + text.count("DebugAction::"+key+"]"),1)
        self.registration.write_text(original.replace("ConduitNetworks.get(server).printConduits();",
            "ConduitNetworks.get(server).printUnknown();"),encoding="utf8")
        with self.assertRaisesRegex(ValueError, "Unsupported Java debugInfo diagnostic"):
            self.generate()

    def test_removed_or_duplicated_handler_cannot_stage_a_partial_tree(self):
        source = self.registration.read_text(encoding="utf-8")
        for name, error in (("missingHandler", "Missing Java"), ("getAddress", "Duplicate Java")):
            self.registration.write_text(source.replace("CommandInit::getStargates", f"CommandInit::{name}"),
                                         encoding="utf-8")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, error):
                self.generate()
            self.assertFalse((self.root / "out/src/commands_generated.rs").exists())

    def test_region_debug_rows_follow_java_literals_and_verify_provenance(self):
        self.assertIn('DEBUG_REGION_ROW: [&str; 3] = ["- [Generated: ", "] ", " "]', self.generate())
        self.assertIn('DEBUG_GALAXY_REGION_ROW: [&str; 2] = ["--- ", " "]', self.generate())
        java = self.root / "common/data/Universe.java"
        original = java.read_text(encoding="utf-8")
        java.write_text(original.replace("[Generated: ", "[Computed: "), encoding="utf-8")
        self.assertIn('DEBUG_REGION_ROW: [&str; 3] = ["- [Computed: ", "] ", " "]', self.generate())
        java.write_text(original.replace("if(!addressRegion.isGenerated)", "if(addressRegion.isGenerated)"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "generated-region provenance"):
            self.generate()

    def test_callback_census_keeps_new_handlers_and_existing_blockers_visible(self):
        path = self.root / "report.json"
        path.write_text(json.dumps({
            "ata": {"java_callbacks": ["setAncientGene", "setInheritedGene", "setArtificialGene", "removeGene"]},
            "protection_commands": {"java_callbacks": ["setProtected", "unsetProtected"],
                                    "deferred_commands": {"forceStellarUpdate": "Identity hash unavailable"}},
            "stargate_admin_commands": {"handlers": ["setPrimaryStargate"],
                                        "deferred_commands": {"dialStargate": "Immediate result unavailable"}},
        }), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            commands.generate(self.root, self.root / "out", path)
        census = json.loads(path.read_text(encoding="utf-8"))["command_registrations"]
        self.assertEqual(len(census["source_callbacks"]), 25)
        self.assertIn("getStargateNetworkVersion", census["staged_callbacks"])
        self.assertIn("printDebugInfo", census["staged_callbacks"])
        self.assertIn("ConduitNetworks.cableMap", census["deferred_callback_behavior"]["printDebugInfo"])
        self.assertIn("removeGene", census["staged_callbacks"])
        self.assertIn("setPrimaryStargate", census["staged_callbacks"])
        self.assertIn("reloadTransporterNetwork", census["deferred_commands"])
        self.assertEqual(census["blockers_reported_by_other_converters"], ["dialStargate", "forceStellarUpdate"])
        self.assertNotIn("forceStellarUpdate", census["unhandled_callbacks"])
        changed = self.registration.read_text(encoding="utf-8").replace("CommandInit::forceStellarUpdate", "CommandInit::newCallback")
        inventory = commands.command_census(changed, set(census["staged_callbacks"]), {"forceStellarUpdate"})
        self.assertIn("newCallback", inventory["unhandled_callbacks"])
