"""Exercise the pack checks before any launcher or compiler runs."""

import hashlib
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

SCRIPT = Path(__file__).with_name("check-native-metadata.py")
SPEC = importlib.util.spec_from_file_location("check_native_metadata", SCRIPT)
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


class InstalledSnapshot(unittest.TestCase):
    def test_complete_snapshot_detects_stale_manifest_and_extra_generated_source(self):
        with TemporaryDirectory() as folder:
            package = Path(folder)
            inputs = {"Cargo.toml": b"cargo", "horizon-mod.toml": b"mod", "src/lib.rs": b"entry",
                      "src/address.rs": b"shared adapter", "src/dhd_generated_loadouts.rs": b"loadouts"}
            assets = {"assets/sgjourney/test.png": b"asset"}
            for name, contents in (inputs | assets).items():
                path = package / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(contents)
            snapshot = {"schema": 1,
                        "staged_pack_files": {name: hashlib.sha256(data).hexdigest() for name, data in assets.items()},
                        "staged_build_files": {name: hashlib.sha256(data).hexdigest() for name, data in inputs.items()}}
            self.assertEqual(check.verify_install(package, snapshot)[0], 6)
            with self.assertRaisesRegex(ValueError, "-ConvertOnly package"):
                check.verify_prepared(package, snapshot)
            snapshot["java2rust_modules"] = {
                "AddressRules.java": {"module": "address.rs", "sha256": "stale"},
            }
            with self.assertRaisesRegex(ValueError, "no matching build entry for address.rs"):
                check.verify_prepared(package, snapshot)
            snapshot["java2rust_modules"]["AddressRules.java"]["sha256"] = snapshot["staged_build_files"]["src/address.rs"]
            self.assertEqual(check.verify_prepared(package, snapshot), check.verify_install(package, snapshot))
            duplicate = package / "src/stale_generated.rs"
            duplicate.write_text("stale")
            with self.assertRaisesRegex(ValueError, "unexpected src/stale_generated.rs"):
                check.verify_install(package, snapshot)
            duplicate.unlink()
            (package / "horizon-mod.toml").write_text("wrong native pin")
            with self.assertRaisesRegex(ValueError, "differs at horizon-mod.toml"):
                check.verify_install(package, snapshot)

    def test_checks_translated_rules_and_native_adapters_with_assets(self):
        with TemporaryDirectory() as folder:
            package = Path(folder)
            atlas = package / "assets/sgjourney/test.png"
            atlas.parent.mkdir(parents=True)
            atlas.write_bytes(b"test asset")
            rust = package / "src"
            rust.mkdir()
            (rust / "shared.rs").write_bytes(b"translated")
            (rust / "native.rs").write_bytes(b"adapter")
            snapshot = {
                "schema": 1,
                "staged_pack_files": {"assets/sgjourney/test.png": hashlib.sha256(b"test asset").hexdigest()},
                "generated_stage_rust": {},
                "java2rust_modules": {"Rule.java": {"module": "shared.rs",
                                                   "sha256": hashlib.sha256(b"translated").hexdigest()}},
                "native_adapter_sources": {"horizon/native-dev/src/native.rs":
                                               hashlib.sha256(b"adapter").hexdigest()},
            }
            count, fingerprint = check.verify_install(package, snapshot)
            self.assertEqual(count, 3)
            self.assertEqual(len(fingerprint), 64)
            self.assertEqual(check.verify_install(package, snapshot), (count, fingerprint))
            (rust / "shared.rs").write_bytes(b"stale")
            with self.assertRaisesRegex(ValueError, "differs at src/shared.rs"):
                check.verify_install(package, snapshot)


class NativeMenuSchema(unittest.TestCase):
    def test_keypad_requires_one_reserved_slot_and_rejects_out_of_range_values(self):
        with TemporaryDirectory() as folder:
            package = Path(folder)
            menu = package / "data/sgjourney/horizon/menu/transceiver.json"
            menu.parent.mkdir(parents=True)
            for invalid, key in (({"slots": 0, "data_slots": 19}, "slots"),
                                 ({"slots": True}, "slots"),
                                 ({"slots": 257}, "slots"),
                                 ({"slots": 1, "data_slots": 257}, "data_slots")):
                with self.subTest(menu=invalid):
                    menu.write_text(json.dumps(invalid), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, f"transceiver.json: {key}"):
                        check.check_menu_schemas(package)
            for valid in ({"slots": 1, "data_slots": 19}, {"slots": 256, "data_slots": 256},
                          {"slots": 1}):
                menu.write_text(json.dumps(valid), encoding="utf-8")
                check.check_menu_schemas(package)
