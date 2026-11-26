"""Check physical gate registry migration against original SaveData fields."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import nbtlib

from stage_gate_registry_save import migrate


MILKY_WAY = "-1-2-3-4-5-6-7-8-"
ABYDOS = "-2-3-4-5-6-7-8-9-0-"
SPAWNER = "-3-4-5-6-7-8-9-10-0-"


def physical_gate(kind, dimension, coords, networks):
    return nbtlib.Compound({
        "stargate_type": nbtlib.String(kind),
        "Dimension": nbtlib.String(dimension),
        "coordinates": nbtlib.IntArray(coords),
        "HasDHD": nbtlib.Byte(1),
        "TimesOpened": nbtlib.Int(17),
        "network_restrictions": nbtlib.Byte(1),
        "networks": nbtlib.IntArray(networks),
    })


def source_world():
    physical = physical_gate("sgjourney:milky_way", "minecraft:overworld", [-18, 62, 6], [42, 4, 42])
    legacy = physical_gate("sgjourney:universe", "sgjourney:abydos", [2, 63, -33], [])
    legacy["Coordinates"] = legacy.pop("coordinates")
    spawner = nbtlib.Compound({"stargate_type": nbtlib.String("sgjourney:milky_way_spawner")})
    return nbtlib.File({"data": nbtlib.Compound({"stargates": nbtlib.Compound({
        MILKY_WAY: physical, ABYDOS: legacy, SPAWNER: spawner,
    })})})


def source_settings():
    return nbtlib.File({"data": nbtlib.Compound({"primary_addresses": nbtlib.Compound({
        "sgjourney:terra": nbtlib.IntArray([1, 2, 3, 4, 5, 6, 7, 8, 0]),
    })})})


class GateRegistryMigration(unittest.TestCase):
    def test_preserves_physical_families_rank_empty_networks_and_primary(self):
        text, report = migrate(source_world(), source_settings())
        self.assertEqual(text,
                         "sgjourney-stargates-v4\n"
                         "minecraft:overworld\t-18\t62\t6\t-1-2-3-4-5-6-7-8-0-\ttrue\t17\ttrue\t4,42\tsgjourney:milky_way_stargate\n"
                         f"sgjourney:abydos\t2\t63\t-33\t{ABYDOS}\ttrue\t17\ttrue\t\tsgjourney:universe_stargate\n"
                         "primary\tsgjourney:terra\t-1-2-3-4-5-6-7-8-0-\n")
        self.assertEqual(report["physical_gates"], 2)
        self.assertEqual(report["primary_gates"], 1)
        self.assertIn("no converted physical block", report["unresolved_gates"][SPAWNER])

    def test_legacy_network_value_takes_precedence_when_saved_with_modern_fields(self):
        world = source_world()
        world["data"]["stargates"][MILKY_WAY]["Network"] = nbtlib.Int(-3)
        text, _ = migrate(world)
        self.assertIn("\t-3\tsgjourney:milky_way_stargate", text)

    def test_conflicting_canonical_addresses_are_refused(self):
        world = source_world()
        world["data"]["stargates"]["-1-2-3-4-5-6-7-8-0-"] = physical_gate(
            "sgjourney:pegasus", "sgjourney:lantea", [0, 0, 0], [3])
        with self.assertRaisesRegex(ValueError, "Duplicate physical gate or address"):
            migrate(world)

    def test_cli_does_not_replace_an_existing_native_registry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original, settings, target = (root / name for name in ("block_entities.dat", "settings.dat", "stargates.tsv"))
            source_world().save(original, gzipped=True)
            source_settings().save(settings, gzipped=True)
            script = Path(__file__).with_name("stage_gate_registry_save.py")
            command = [sys.executable, "-B", str(script), str(original), str(target), "--network-settings", str(settings)]
            subprocess.run(command, check=True, capture_output=True)
            expected, _ = migrate(source_world(), source_settings())
            self.assertEqual(target.read_text(), expected)
            refused = subprocess.run(command, capture_output=True)
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(target.read_text(), expected)

