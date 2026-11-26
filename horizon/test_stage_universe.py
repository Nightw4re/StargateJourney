"""Universe conversion checks that run without a native build or installed launcher."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("stage-universe.py")
SPEC = importlib.util.spec_from_file_location("stage_universe", SCRIPT)
universe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(universe)
MAIN = SCRIPT.parents[1] / "src/main"


class UniverseTests(unittest.TestCase):
    def test_all_original_registry_entries_reach_rust(self):
        source = MAIN / "resources/data"
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "universe.rs"
            report = universe.generate(source, MAIN / "java/net/povstalec/sgjourney/common", output)
            rust = output.read_text(encoding="utf-8")
        self.assertIn('("rftoolsdim:", "rftools:rftoolsdim")', rust)
        self.assertIn("DEFAULT_GENERATED_ADDRESS_TABLE: bool = true;", rust)
        for size, route in (("7", "Galactic"), ("8", "Extragalactic"), ("9", "Direct")):
            self.assertIn(f"pub(super) const ROUTE_{size}: super::AddressRoute = super::AddressRoute::{route};",
                          rust.splitlines())
        for registry, section in (("galaxy", "galaxies"), ("address_region", "address_regions"),
                                  ("space_location", "space_locations")):
            rows = universe.indexed_resources(source, "sgjourney", registry)
            self.assertEqual(report[section], len(rows))
            for key, (path, _) in rows.items():
                with self.subTest(registry=registry, key=key):
                    self.assertIn(f'id: "{key}"', rust)
                    self.assertIn(path, report["source_resources"])

    def test_addresses_keep_randomization_and_normalize_optional_origin(self):
        constants = {"point_of_origin": 0, "total_symbols": 39}
        for symbols in ([1, 38, 3], [1, 38, 3, 0]):
            for randomized in (True, False):
                parsed = universe.address({"symbols": symbols, "randomizable": randomized},
                                          3, constants, "address", {})
                self.assertEqual(parsed, {"symbols": [1, 38, 3], "randomizable": randomized})
        for symbols in ([1, 1, 2], [1, 0, 2], [1, 2, 39], [True, 2, 3], [1, 2], []):
            with self.subTest(symbols=symbols), self.assertRaises(ValueError):
                universe.address({"symbols": symbols, "randomizable": True}, 3, constants, "address", {})

    def test_overlapping_dimension_prefixes_follow_java_priority(self):
        policy = (MAIN / "java/net/povstalec/sgjourney/common/sgjourney/SpaceLocation.java").read_text(encoding="utf-8")
        locations = {key: {"pattern": {"prefix": prefix}} for key, prefix in
                     (("generic", "compat:"), ("deep", "compat:deep/"))}
        locations["exact"] = {"pattern": None}
        self.assertEqual(universe.prefix_locations(policy, locations)[0], ("compat:deep/", "deep"))
        changed = policy.replace("prefix.length() < prefix.length()", "prefix.length() > prefix.length()")
        self.assertEqual(universe.prefix_locations(changed, locations)[0], ("compat:", "generic"))
        with self.assertRaisesRegex(ValueError, "Unsupported SpaceLocation"):
            universe.prefix_locations(policy.replace("dimLocation.startsWith(prefix)", "dimLocation.endsWith(prefix)"), locations)
        locations["duplicate"] = locations["generic"]
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            universe.prefix_locations(policy, locations)

    def test_dial_dispatch_follows_java_and_rejects_unknown_lookup(self):
        path = MAIN / "java/net/povstalec/sgjourney/common/sgjourney/Dialing.java"
        source = path.read_text(encoding="utf-8")
        self.assertEqual(universe.address_routes(source), {"7": "Galactic", "8": "Extragalactic", "9": "Direct"})
        changed = source.replace("case ADDRESS_7_CHEVRON -> get7ChevronStargate(",
                                 "case ADDRESS_7_CHEVRON -> get8ChevronStargate(")
        self.assertEqual(universe.address_routes(changed)["7"], "Extragalactic")
        with self.assertRaisesRegex(ValueError, "Unsupported Java get7ChevronStargate lookup"):
            universe.address_routes(source.replace(".getSameGalaxyAddressRegion(", ".newGalacticLookup("))

    def test_gate_preferences_follow_rebased_java_defaults_and_generation_order(self):
        import shutil
        common = MAIN / "java/net/povstalec/sgjourney/common"
        files = ("config/CommonStargateNetworkConfig.java", "config/CommonStargateConfig.java",
                 "block_entities/stargate/MilkyWayStargateEntity.java", "sgjourney/StargateInfo.java",
                 "init/StargateInit.java")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in files:
                (root / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(common / name, root / name)
            defaults = universe.network_defaults(root / "config")
            self.assertFalse(defaults["primary_stargate"])
            self.assertFalse(defaults["disable_dhd_preference"])
            self.assertEqual(defaults["milky_way_network"], 2)
            self.assertEqual(defaults["milky_way_generation"], 2)
            config = root / files[0]
            original = config.read_text(encoding="utf-8")
            import re
            changed, n = re.subn(r'("server\.(?:primary_stargate|disable_dhd_preference)",\s*)false',
                                 r'\g<1>true', original)
            self.assertEqual(n, 2)
            config.write_text(changed, encoding="utf-8")
            gate = root / files[2]
            gate.write_text(gate.read_text(encoding="utf-8").replace("TOTAL_SYMBOLS, 2, MAX_ROTATION",
                            "TOTAL_SYMBOLS, 42, MAX_ROTATION"), encoding="utf-8")
            defaults = universe.network_defaults(root / "config")
            self.assertTrue(defaults["primary_stargate"])
            self.assertTrue(defaults["disable_dhd_preference"])
            self.assertEqual(defaults["milky_way_network"], 42)

            config.write_text(changed.replace("server.disable_dhd_preference", "server.ignore_dialer"), encoding="utf-8")
            options, keys = universe.network_options(root / "config")
            self.assertEqual(keys["disable_dhd_preference"], "ignore_dialer")
            original_config = root / "common.toml"
            original_config.write_text("[server]\nignore_dialer = false\nprimary_stargate = true\n", encoding="utf-8")
            out = root / "network.tsv"
            from stage_creative_settings import import_config
            import_config(options.rows, original_config, out)
            self.assertEqual(out.read_text(encoding="utf-8"), "ignore_dialer\tfalse\nprimary_stargate\ttrue\n")
            rust = root / "universe_config_generated.rs"
            saved_config = (common / "data/StargateNetworkSettings.java").read_text(encoding="utf-8")
            universe.write_network_options(rust, options, keys, saved_config)
            text = rust.read_text(encoding="utf-8")
            index = sorted(options.rows).index("ignore_dialer")
            self.assertIn(f'key:"ignore_dialer", boolean:true, default:1', text)
            self.assertIn(f"cfg.disable_dhd_preference = values.value(&OPTIONS[{index}]) != 0;", text)
            rebased_save = saved_config.replace("CommonStargateNetworkConfig.primary_stargate.get()",
                                                "CommonStargateNetworkConfig.disable_dhd_preference.get()")
            universe.write_network_options(rust, options, keys, rebased_save)
            self.assertIn("cfg.primary_stargate = saved[3].unwrap_or(common.disable_dhd_preference);",
                          rust.read_text(encoding="utf-8"))

    def test_galactic_collision_is_scoped_to_its_galaxy(self):
        def region(galaxy, extra):
            return {"extragalactic_address": {"symbols": extra},
                    "galactic_addresses": [{"galaxy": galaxy, "address": {"symbols": [1, 2]}}]}
        regions = {"first": region("one", [3, 4]), "second": region("two", [5, 6])}
        universe.check_unique_addresses(regions)
        for galaxy, address in (("one", [5, 6]), ("two", [3, 4])):
            regions["second"] = region(galaxy, address)
            with self.subTest(galaxy=galaxy), self.assertRaisesRegex(ValueError, "first and second"):
                universe.check_unique_addresses(regions)
