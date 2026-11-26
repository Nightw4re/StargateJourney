"""Post-rebase checks at the same entry point used by run-dev."""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).with_name("report-conversion.py")
SPEC = importlib.util.spec_from_file_location("report_conversion", SCRIPT)
coverage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(coverage)


class RebaseCoverageTests(unittest.TestCase):
    def compare(self, old, new, mutate_stage=None):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            report, baseline, result = (root / n for n in ("report.json", "before.json", "after.json"))
            args = [str(SCRIPT), "--report", str(report), "--stage", str(root / "stage"), "--output"]
            with patch.object(coverage, "ROOT", root), redirect_stdout(io.StringIO()):
                report.write_text(json.dumps(old), encoding="utf-8")
                with patch.object(sys, "argv", args + [str(baseline)]):
                    self.assertEqual(coverage.main(), 0)
                if mutate_stage is not None:
                    mutate_stage(root / "stage")
                report.write_text(json.dumps(new), encoding="utf-8")
                with patch.object(sys, "argv", args + [str(result), "--compare", str(baseline),
                                                       "--fail-on-new-gaps"]):
                    status = coverage.main()
            return status, json.loads(result.read_text(encoding="utf-8"))

    def test_release_identity_records_and_validates_the_staged_manifests(self):
        checkout = SCRIPT.parents[1]
        native = checkout / "horizon/native-dev"
        base = json.loads((checkout / "horizon/upstream-base.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder)
            for name in ("Cargo.toml", "horizon-mod.toml"):
                (stage / name).write_bytes((native / name).read_bytes())
            compiler = stage / "java2rust.exe"
            compiler.write_bytes(b"fixture")
            with patch.dict("os.environ", {"SGJ_JAVA2RUST": str(compiler)}):
                identity = coverage.build_identity(checkout, stage)
            self.assertTrue(identity["release"].startswith(base["release"] + "-horizon."))
            self.assertEqual(identity["upstream_commit"], base["commit"])
            self.assertEqual(identity["java2rust_revision"], base["java2rust"])
            self.assertEqual(identity["java2rust_binary_sha256"], coverage.fingerprint(compiler))
            self.assertEqual(set(identity["native_target"]), {"game", "horizon", "mixins"})
            manifest = stage / "Cargo.toml"
            manifest.write_text(manifest.read_text().replace(identity["release"], "0.6.0"))
            with self.assertRaisesRegex(ValueError, "versions must match"):
                coverage.build_identity(checkout, stage)

    def test_data_only_still_reports_generated_rust_after_rebase(self):
        def generate(stage):
            source = stage / "src"
            source.mkdir(parents=True)
            (source / "crystal_programming_generated.rs").write_text("pub const SLOTS: u8 = 1;")
            (source / "lib.rs").write_text("mod crystal_programming_generated;")

        status, snapshot = self.compare({}, {}, generate)
        self.assertEqual(status, 0)
        delta = snapshot["comparison"]["generated_stage_rust"]
        self.assertEqual(delta["added"], ["src/crystal_programming_generated.rs"])
        self.assertEqual(snapshot["comparison"]["staged_build_files"]["added"],
                         ["src/crystal_programming_generated.rs", "src/lib.rs"])

    def test_distinguishes_changed_converter_from_changed_upstream_sources(self):
        def add_converter(stage):
            horizon = stage.parent / "horizon"
            horizon.mkdir()
            (horizon / "stage_sound.py").write_text("# converter")
            (horizon / "test_stage_sound.py").write_text("# test")

        status, snapshot = self.compare({}, {}, add_converter)
        self.assertEqual(status, 0)
        self.assertEqual(snapshot["comparison"]["converter_sources"]["added"], ["horizon/stage_sound.py"])
        self.assertFalse(snapshot["comparison"]["source_files"]["changed"])

    def test_embedded_worldgen_paths_are_counted_from_the_existing_fingerprints(self):
        resource = Path("data/sgjourney/worldgen/biome/test.json")
        staged = Path("assets/sgjourney/datapacks/worldgen") / resource

        def add_worldgen(stage):
            for file in (stage.parent / "src/main/resources" / resource, stage / staged):
                file.parent.mkdir(parents=True)
                file.write_text("{}", encoding="utf-8")

        with patch.object(coverage, "fingerprint", wraps=coverage.fingerprint) as fingerprint:
            _, snapshot = self.compare({}, {}, add_worldgen)
        self.assertIn(staged.as_posix(), snapshot["staged_pack_files"])
        self.assertEqual(snapshot["resource_inventory"]["data/sgjourney/worldgen/biome"],
                         {"source_files": 1, "matching_staged_paths": 1})
        self.assertEqual(sum(call.args[0].as_posix().endswith(staged.as_posix())
                             for call in fingerprint.call_args_list), 1)

    def test_added_feature_in_already_tracked_biome_fails_rebase_check(self):
        before = {"worldgen": {"deferred_biome_features": {"abydos": ["old_spire"]}}}
        after = {"worldgen": {"deferred_biome_features": {"abydos": ["old_spire", "new_spire"]}}}
        status, snapshot = self.compare(before, after)
        self.assertEqual(status, 1)
        self.assertEqual(snapshot["new_gap_details"], ["worldgen/deferred_biome_features/abydos: new_spire"])
        self.assertEqual(self.compare(after, before)[0], 0)

    def test_gap_counts_show_key_replacement_even_when_total_stays_constant(self):
        previous = {"worldgen": {"deferred_features": {"previous": "old", "shared": "old evidence"}}}
        current = {"worldgen": {"deferred_features": {"new": "SDK bound", "shared": "new evidence"}}}
        status, snapshot = self.compare(previous, current)
        self.assertEqual(status, 1)
        self.assertEqual(snapshot["reported_gap_counts"], {
            "current": 2, "baseline": 2, "compared_with": "before.json", "shared_keys": 1,
            "added_keys": 1, "absent_baseline_keys": 1, "changed_shared_keys": 1,
        })

    def test_existing_gap_group_reports_new_nested_limitations(self):
        before = {"universe": {"deferred_runtime": {"world_features": {
            "parent_gravity": "original explanation",
            "datapack_overrides": {"unsupported": ["origin"]},
        }}}}
        after = {"universe": {"deferred_runtime": {"world_features": {
            "parent_gravity": "updated evidence for the same limitation",
            "datapack_overrides": {"unsupported": ["origin", "glyph"]},
            "structure_preload": "SDK bound",
        }}}}
        status, snapshot = self.compare(before, after)
        self.assertEqual(status, 1)
        self.assertEqual(snapshot["new_gap_details"], [
            "universe/deferred_runtime/world_features/structure_preload: SDK bound",
            "universe/deferred_runtime/world_features/datapack_overrides/unsupported: glyph",
        ])
        self.assertEqual(self.compare(after, before)[0], 0)

    def test_rebase_reports_new_java_registrations_by_constant(self):
        relative = Path("src/main/java/net/povstalec/sgjourney/common/init/ItemInit.java")

        def new_registration(stage):
            path = stage.parent / relative
            path.parent.mkdir(parents=True)
            path.write_text('public static final Item TABLET = registerItem("tablet", new TabletItem());')

        _, snapshot = self.compare({}, {}, new_registration)
        self.assertEqual(snapshot["comparison"]["java_registrations"]["added"],
                         [relative.as_posix() + "#TABLET"])
        entry = snapshot["java_inventory"]["literal_registrations"][relative.as_posix()][0]
        self.assertEqual(entry["java_implementations"], ["TabletItem"])
        self.assertIsNone(entry["staged_definition"])

    def test_registry_census_uses_exact_converter_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            registry = root / "src/main/resources/data/sgjourney/sgjourney"
            region = registry / "address_region/earth.json"
            variant = registry / "stargate_variant/new_gate.json"
            for path in (region, variant):
                path.parent.mkdir(parents=True)
                path.write_text("{}")
            reported = {
                "deferred_data": {"sgjourney": 2, "worldgen": 3},
                "universe": {"converted_registry_sources": [
                    "sgjourney/sgjourney/address_region/earth.json",
                    "other/sgjourney/address_region/earth.json",
                ]},
            }
            result = coverage.registry_coverage(reported, root)
            self.assertEqual(reported["deferred_data"], {"sgjourney": 1, "worldgen": 3})
            self.assertEqual(result["unconverted"], ["sgjourney/sgjourney/stargate_variant/new_gate.json"])
            self.assertEqual(result["converted"], ["sgjourney/sgjourney/address_region/earth.json"])

    def test_larger_count_fails_but_rewording_a_reason_passes(self):
        self.assertEqual(self.compare({"deferred_data": {"worldgen": 3}},
                                      {"deferred_data": {"worldgen": 4}})[0], 1)
        self.assertEqual(self.compare({"skipped_recipes": {"crystal": "custom"}},
                                      {"skipped_recipes": {"crystal": "requires a callback"}})[0], 0)
        self.assertEqual(self.compare({}, {"skipped_recipes": {"new": "unhandled"}})[0], 1)
