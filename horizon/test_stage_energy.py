"""Regression checks for source-defined vial contents and Power Cell settings."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("stage-energy.py")
SPEC = importlib.util.spec_from_file_location("stage_energy", SCRIPT)
energy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(energy)
JAVA = SCRIPT.parents[1] / "src/main/java/net/povstalec/sgjourney"


class PowerCellConversion(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "energy.rs"

    def generate(self, filename=None, replacements=()):
        original = energy.read

        def read(path):
            text = original(path)
            if path.name == filename:
                for before, after in replacements:
                    self.assertIn(before, text)
                    text = text.replace(before, after)
            return text

        with patch.object(energy, "read", read):
            return energy.generate(JAVA, self.output)

    def test_imports_only_source_bound_world_settings_and_preserves_defaults(self):
        keys = self.generate()["java_config_keys"]
        settings = energy.world_settings({"server": {
            "vial_capacity": 480, "energy_from_heavy_liquid_naquadah": 99_000,
            "naquadah_liquidizer_energy_capacity": 1,
        }}, keys)
        self.assertEqual(settings, "sgjourney-power-cell-settings-v1\n"
                         "energy_from_heavy_liquid_naquadah\t99000\nvial_capacity\t480\n")
        for bad in (True, 0, 2**31):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "server.vial_capacity"):
                energy.world_settings({"server": {"vial_capacity": bad}}, keys)
        self.assertIn('CAPACITY_KEY: &str = "naquadah_power_cell_buffer_capacity";',
                      self.output.read_text(encoding="utf-8"))

    @unittest.skipUnless(importlib.util.find_spec("tomllib") or importlib.util.find_spec("tomli"),
                         "an optional TOML parser is required for CLI import")
    def test_import_preserves_an_existing_world_settings_file(self):
        source = self.output.with_suffix(".toml")
        destination = self.output.with_suffix(".tsv")
        source.write_text("[server]\nvial_capacity = 480\n", encoding="utf-8")
        energy.import_world_settings(JAVA, source, destination)
        original = destination.read_bytes()
        source.write_text("[server]\nvial_capacity = 490\n", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            energy.import_world_settings(JAVA, source, destination)
        self.assertEqual(destination.read_bytes(), original)

    def test_original_fuelling_and_configuration_reach_rust(self):
        report = self.generate()
        self.assertEqual(report["energy_per_fluid_unit"], {
            "sgjourney:liquid_naquadah": 10_000,
            "sgjourney:heavy_liquid_naquadah": 50_000,
        })
        self.assertEqual(set(report["vial_fluids"]), set(report["energy_per_fluid_unit"]))
        self.assertEqual(report["java_defaults"], {"capacity": 50_000, "max_transfer": 200_000,
                                                  "vial_capacity": 250})
        rust = self.output.read_text(encoding="utf-8")
        for fluid, value in report["energy_per_fluid_unit"].items():
            self.assertIn(f'id: "{fluid}", energy_per_unit: {value}', rust)
            for cell in ("true", "false"):
                self.assertIn(f'({cell}, "{fluid}")', rust)

    def test_technology_energy_permission_comes_from_java(self):
        self.assertTrue(self.generate()["tech_accepts_zero_point"])
        report = self.generate("CommonZPMConfig.java", [
            ('"server.tech_uses_zero_point_energy", true', '"server.tech_uses_zero_point_energy", false'),
        ])
        self.assertFalse(report["tech_accepts_zero_point"])
        self.assertIn("TECH_ACCEPTS_ZERO_POINT: bool = false;", self.output.read_text(encoding="utf-8"))

    def test_unit_prefixes_follow_the_original_energy_formatter(self):
        self.generate("SGJourneyEnergy.java", [("'Q'", "'X'")])
        self.assertIn('ENERGY_PREFIXES: &[u8] = b"kMGTPEZYRX";',
                      self.output.read_text(encoding="utf-8"))

    def test_independent_changes_follow_the_corresponding_java_config(self):
        mutations = [
            ('"server.vial_capacity", 250', '"server.vial_capacity", 180'),
            ('"server.energy_from_liquid_naquadah", 10_000L', '"server.energy_from_liquid_naquadah", 111L'),
            ('"server.energy_from_heavy_liquid_naquadah", 50_000L', '"server.energy_from_heavy_liquid_naquadah", 999L'),
            ('"server.naquadah_power_cell_buffer_capacity", 50_000L', '"server.naquadah_power_cell_buffer_capacity", 360L'),
            ('"server.naquadah_power_cell_max_transfer", 200_000L', '"server.naquadah_power_cell_max_transfer", 17L'),
        ]
        self.generate("CommonTechConfig.java", mutations)
        rust = self.output.read_text(encoding="utf-8")
        self.assertIn('capacity: 360, max_transfer: 17, vial_capacity: 180', rust)
        self.assertIn('"sgjourney:liquid_naquadah", energy_per_unit: 111', rust)
        self.assertIn('"sgjourney:heavy_liquid_naquadah", energy_per_unit: 999', rust)

    def test_changed_handler_or_unrecognised_fuel_dispatch_preserves_last_output(self):
        self.generate()
        last_output = self.output.read_bytes()
        for source, before, after, reason in [
            ("VialItem.java", "return isCorrectFluid(fluidStack);", "return false;", "vial isFluidValid"),
            ("PowerCellItem.java", "return convertFluidToEnergy(maxExtract, CommonTechConfig.energy_from_heavy_liquid_naquadah.get(), simulate);",
             "return 17;", "fluid-to-energy bindings changed"),
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, reason):
                self.generate(source, [(before, after)])
            self.assertEqual(last_output, self.output.read_bytes())
