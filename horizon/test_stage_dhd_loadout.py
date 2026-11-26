"""Check the original generated crystal layouts and READY transition."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import nbtlib
from stage_assets import read_json
import stage_dhd_loadout


ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / "src/main/java/net/povstalec/sgjourney"


class DhdLoadoutTests(unittest.TestCase):
    def stage(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            (package / "src").mkdir()
            report = stage_dhd_loadout.stage(JAVA, package)
            return report, (package / "src/dhd_generated_loadouts.rs").read_text(encoding="utf-8")

    def test_loadouts_use_original_crystals_and_inclusive_fuel_ranges(self):
        report, generated = self.stage()
        self.assertEqual(report, {"registered_loadouts": 5, "ready_step": 1})
        classic = next(line for line in generated.splitlines() if '"sgjourney:classic_dhd"' in line)
        pegasus = next(line for line in generated.splitlines() if '"sgjourney:pegasus_dhd"' in line)
        milky_way = next(line for line in generated.splitlines() if '"sgjourney:milky_way_dhd"' in line)
        self.assertIn('(0, "sgjourney:large_control_crystal", None)', classic)
        self.assertIn('(1, "sgjourney:naquadah_fuel_rod", Some(("sgjourney:naquadah_fuel", 128, 256)))', classic)
        self.assertIn('(6, "sgjourney:advanced_communication_crystal", None)', pegasus)
        self.assertIn('Some(("sgjourney:fusion_fuel", 32768, 65536))', pegasus)
        self.assertIn('Some(("sgjourney:fusion_fuel", 21845, 65536))', milky_way)

    def test_source_explicit_drop_does_not_generate_a_second_loot_stack(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            (package / "src").mkdir()
            stage_dhd_loadout.stage(JAVA, package)
            for name in ("classic", "milky_way", "pegasus", "andromeda", "universe"):
                loot = package / f"data/sgjourney/loot_table/blocks/{name}_dhd.json"
                self.assertEqual(read_json(loot), {"type": "minecraft:block", "pools": []})
            source = (package / "src/dhd_generated_loadouts.rs").read_text(encoding="utf-8")
            self.assertIn('("sgjourney:milky_way_dhd", "sgjourney:milky_way_dhd", &[', source)
            self.assertIn('["generation_step", "energy", "protected", "point_of_origin", "symbols"]', source)

    def test_mutated_java_fuel_range_is_regenerated(self):
        original = stage_dhd_loadout.source

        def changed(path):
            text = original(path)
            if path.name == "CommonTechConfig.java":
                return text.replace('"server.fusion_core_fuel_capacity", 65_536',
                                    '"server.fusion_core_fuel_capacity", 96_000')
            return text

        with patch.object(stage_dhd_loadout, "source", changed):
            _, generated = self.stage()
        self.assertIn('Some(("sgjourney:fusion_fuel", 48000, 96000))', generated)
        self.assertIn('Some(("sgjourney:fusion_fuel", 32000, 96000))', generated)

    def test_structure_step_does_not_refill_a_generated_inventory(self):
        ready = nbtlib.Compound({"generation_step": nbtlib.Byte(2), "energy_inventory": nbtlib.Compound()})
        self.assertTrue(stage_dhd_loadout.advance(nbtlib, ready, JAVA / "common"))
        self.assertEqual(ready["generation_step"], nbtlib.Byte(1))
        self.assertIn("energy_inventory", ready)
        self.assertFalse(stage_dhd_loadout.advance(nbtlib, ready, JAVA / "common"))
        for value in [nbtlib.Byte(0), nbtlib.Int(2)]:
            saved = nbtlib.Compound({"generation_step": value})
            self.assertFalse(stage_dhd_loadout.advance(nbtlib, saved, JAVA / "common"))
            self.assertEqual(saved["generation_step"], value)
