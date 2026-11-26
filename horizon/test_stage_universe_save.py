"""Java SavedData to native address storage, without either game."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import nbtlib
from stage_universe_save import migrate, migrate_primaries, migrate_settings


def java_universe():
    tag = nbtlib
    extra = tag.IntArray([2, 3, 4, 5, 6, 7, 8])
    def compound(entries):
        return tag.Compound({key: compound(value) if type(value) is dict else value
                             for key, value in entries.items()})

    return tag.File({"data": compound({
        "address_regions": {
            "-2-3-4-5-6-7-8-": {
                "location": tag.String("sgjourney:terra"),
                "symbols":tag.String("sgjourney:terra"),
                "point_of_origin":tag.String("sgjourney:terra"),
                "is_generated": tag.Byte(0),
                "extragalactic_address": extra,
                "space_locations": tag.List[tag.String](["minecraft:overworld", "test:changed"]),
            },
            "-2-3-4-5-6-7-9-": {
                "location": tag.String("sgjourney:p17-19"),
                "is_generated": tag.Byte(0),
                "extragalactic_address": tag.IntArray([2,3,4,5,6,7,9]),
                "space_locations": tag.List[tag.String](["test:extra"]),
            },
            "-2-3-4-5-6-7-10-": {
                "location": tag.String("sgjourney:debug_only"),
                "is_generated": tag.Byte(1),
            },
        },
        "galaxies": {
            "sgjourney:milky_way": {"address_region": {"-8-7-6-5-4-3-": extra,"-1-2-3-4-5-6-": tag.IntArray([2,3,4,5,6,7,9])}},
            "other:missing": {"address_region": {}},
        },
    })})


class UniverseSaveMigration(unittest.TestCase):
    def test_preserves_well_known_saved_addresses(self):
        result, report = migrate(java_universe())
        self.assertEqual(result, "sgjourney-regions-v2\n"
                         "sgjourney:p17-19\t\t2,3,4,5,6,7,9\n"
                         "sgjourney:p17-19\tsgjourney:milky_way\t1,2,3,4,5,6\n"
                         "sgjourney:terra\t\t2,3,4,5,6,7,8\n"
                         "sgjourney:terra\tsgjourney:milky_way\t8,7,6,5,4,3\n"
                         "@dimension\ttest:changed\tsgjourney:terra\n@dimension\ttest:extra\tsgjourney:p17-19\n")
        self.assertEqual(report["generated_regions"], ["sgjourney:debug_only"])
        self.assertEqual(report["imported_datapack_regions"], ["sgjourney:p17-19"])
        self.assertEqual(report["unregistered_galaxies"], ["other:missing"])
        self.assertEqual(report["location_memberships"], ["test:changed -> sgjourney:terra","test:extra -> sgjourney:p17-19"])

    def test_modern_network_flag_overrides_legacy_and_unset_values_stay_unset(self):
        settings = nbtlib.Compound({
            "use_datapack_addresses": nbtlib.Byte(0),
            "prioritize_primary_stargates": nbtlib.Byte(1),
            "primary_addresses": nbtlib.Compound({"sgjourney:terra": nbtlib.IntArray(range(1, 10))}),
        })
        saved = nbtlib.File({"data": settings})
        output, report = migrate_settings(saved)
        self.assertEqual(output, "randomize_addresses\ttrue\nprioritize_primary_stargates\ttrue\n")
        self.assertEqual(report["pending_primary_gate_records"], ["sgjourney:terra"])
        settings["randomize_addresses"] = nbtlib.Byte(0)
        self.assertTrue(migrate_settings(saved)[0].startswith("randomize_addresses\tfalse\n"))

    def test_primary_overrides_use_the_current_native_gate_registry_format(self):
        original = nbtlib.File({"data": nbtlib.Compound({"primary_addresses": nbtlib.Compound({
            "sgjourney:terra": nbtlib.IntArray(range(1, 9)),
            "sgjourney:abydos": nbtlib.IntArray([1, 2, 3, 4, 5, 6, 2, 8, 0]),
        })})})
        output, report = migrate_primaries(original)
        self.assertEqual(output, "sgjourney-stargates-v4\nprimary\tsgjourney:terra\t-1-2-3-4-5-6-7-8-0-\n")
        self.assertEqual(report, {"primary_gates": 1, "ignored_addresses": ["sgjourney:abydos"]})

    def test_missing_and_replaced_stock_glyphs_follow_java_saved_data(self):
        saved=java_universe()
        data=saved["data"]["address_regions"]["-2-3-4-5-6-7-8-"]
        del data["point_of_origin"]
        data["symbols"]=nbtlib.String("custom:new")
        text,_=migrate(saved)
        self.assertTrue(text.startswith("sgjourney-regions-v4\n"))
        self.assertIn("@origin\tsgjourney:terra\t-\n",text)
        self.assertIn("@symbols\tsgjourney:terra\tcustom:new\n",text)

    def test_region_names_round_trip_without_confusing_the_tsv_columns(self):
        saved = java_universe()
        records = saved["data"]["address_regions"]
        name = "přejmenovaný\tregion\n二"
        records["-2-3-4-5-6-7-8-"]["name"] = nbtlib.String(name)
        records["-2-3-4-5-6-7-9-"]["name"] = nbtlib.String("")
        records["-2-3-4-5-6-7-10-"]["name"] = nbtlib.String("generated-clone")
        text, report = migrate(saved)
        self.assertTrue(text.startswith("sgjourney-regions-v5\n"))
        self.assertEqual(report["imported_region_names"], 2)
        self.assertIn(f"@name\tsgjourney:terra\t{name.encode('utf-8').hex()}\n", text)
        self.assertIn("@name\tsgjourney:p17-19\t\n", text)
        self.assertNotIn("@name\tsgjourney:debug_only", text)

    def test_saved_galaxy_replaces_current_datapack_membership(self):
        saved=java_universe()
        galaxies=saved["data"]["galaxies"]
        original=galaxies["sgjourney:milky_way"]["address_region"].pop("-8-7-6-5-4-3-")
        galaxies["sgjourney:pegasus"]=nbtlib.Compound({"address_region":nbtlib.Compound({"-31-30-29-28-27-26-":original})})
        text,report=migrate(saved)
        self.assertTrue(text.startswith("sgjourney-regions-v4\n"))
        self.assertIn("@omit\tsgjourney:terra\tsgjourney:milky_way\n",text)
        self.assertIn("sgjourney:terra\tsgjourney:pegasus\t31,30,29,28,27,26\n",text)
        self.assertEqual(report["additional_galaxy_memberships"],["sgjourney:pegasus/sgjourney:terra"])
        self.assertEqual(report["removed_galaxy_memberships"],["sgjourney:milky_way/sgjourney:terra"])

    def test_saved_glyph_keys_of_custom_datapack_region_are_preserved(self):
        saved=java_universe()
        data=saved["data"]["address_regions"]["-2-3-4-5-6-7-9-"]
        data["point_of_origin"]=nbtlib.String("other:custom_sun")
        data["symbols"]=nbtlib.String("other:sky")
        text,report=migrate(saved)
        self.assertTrue(text.startswith("sgjourney-regions-v3\n"))
        self.assertIn("@origin\tsgjourney:p17-19\tother:custom_sun\n",text)
        self.assertIn("@symbols\tsgjourney:p17-19\tother:sky\n",text)
        self.assertEqual(report["imported_glyph_resources"],2)

    def test_saved_datapack_memberships_use_saved_extragalactic_address_and_validate_duplicates(self):
        saved = java_universe()
        generated = saved["data"]["address_regions"]["-2-3-4-5-6-7-9-"]
        generated["space_locations"] = nbtlib.List[nbtlib.String](["minecraft:overworld"])
        with self.assertRaisesRegex(ValueError, "two regions"):
            migrate(saved)
        generated["space_locations"] = nbtlib.List[nbtlib.String](["test:extra"])
        generated["extragalactic_address"] = nbtlib.IntArray([1,2,3,4,5,6,7])
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            migrate(saved)

    def test_key_must_match_the_original_address_array(self):
        saved = java_universe()
        saved["data"]["address_regions"]["-2-3-4-5-6-7-8-"]["extragalactic_address"] = \
            nbtlib.IntArray([2, 3, 4, 5, 6, 7, 9])
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            migrate(saved)

    def test_cli_reads_compressed_saved_data_and_preserves_existing_destination(self):
        script = Path(__file__).with_name("stage_universe_save.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            origin = root / "sgjourney-universe.dat"
            destination = root / "universe-address-regions.tsv"
            java_universe().save(origin, gzipped=True)
            args = [sys.executable, "-B", str(script), str(origin), str(destination)]
            subprocess.run(args, check=True, capture_output=True, timeout=15)
            self.assertEqual(destination.read_text(), migrate(java_universe())[0])
            destination.write_text("existing world data")
            result = subprocess.run(args, check=False, capture_output=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(destination.read_text(), "existing world data")

    def test_cli_imports_network_options_without_overwriting_the_horizon_config(self):
        script = Path(__file__).with_name("stage_universe_save.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "sgjourney-common.toml"
            original.write_text("[server]\ngenerate_random_solar_systems = false\n"
                                "disable_stargate_generation_preference = true\nunrelated_option = true\n")
            destination = root / "config/stargatejourney_dev/stargate-network-common.tsv"
            args = [sys.executable, "-B", str(script), "--common-config", str(original), str(destination)]
            subprocess.run(args, check=True, capture_output=True, timeout=15)
            expected = "disable_stargate_generation_preference\ttrue\ngenerate_random_solar_systems\tfalse\n"
            self.assertEqual(destination.read_text(), expected)
            original.write_text("[server]\ngenerate_random_solar_systems = true\n")
            result = subprocess.run(args, check=False, capture_output=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(destination.read_text(), expected)
