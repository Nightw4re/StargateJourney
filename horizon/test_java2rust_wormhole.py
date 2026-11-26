"""Check source-to-Rust translation of the wormhole boundaries without running rustc."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


JAVA = (Path(__file__).resolve().parents[1] /
        "src/main/java/net/povstalec/sgjourney/common/sgjourney/WormholeRules.java")


class WormholeJavaToRustConversion(unittest.TestCase):
    def test_changed_aperture_boundary_and_crossing_direction_reach_generated_rust(self):
        configured = os.environ.get("SGJ_JAVA2RUST")
        if not configured:
            self.skipTest("Set SGJ_JAVA2RUST to run the build's pinned source translator.")
        converter = Path(configured)
        self.assertTrue(converter.is_absolute() and converter.is_file(),
                        f"SGJ_JAVA2RUST does not point to a translator: {converter}")

        source = JAVA.read_text(encoding="utf-8")
        mutant = source.replace("distanceSquared > INNER_RADIUS_SQR",
                                "distanceSquared >= INNER_RADIUS_SQR")
        mutant = mutant.replace("before > 0 && after < 0 && motion < 0",
                                "before < 0 && after > 0 && motion > 0")
        with tempfile.TemporaryDirectory() as directory:
            mutated_file = Path(directory) / JAVA.name
            mutated_file.write_text(mutant, encoding="utf-8")
            for path, boundary, motion in (
                (JAVA, ">", ("before >", "after <", "motion <")),
                (mutated_file, ">=", ("before <", "after >", "motion >")),
            ):
                with self.subTest(source=path):
                    result = subprocess.run([converter, path], capture_output=True, check=True,
                                            encoding="utf-8", timeout=30)
                    rules = result.stdout.split("impl WormholeRules {", 1)[1]
                    self.assertRegex(rules,
                                     rf"pub fn is_outside_opening\([^)]*\) -> bool\s*\{{\s*"
                                     rf"return distance_squared {boundary} (?:Self|WormholeRules)::INNER_RADIUS_SQR;")
                    self.assertRegex(rules,
                                     rf"pub fn crosses_plane\([^)]*\) -> bool\s*\{{\s*"
                                     rf"return {motion[0]} \(0 as f64\) && {motion[1]} \(0 as f64\) "
                                     rf"&& {motion[2]} \(0 as f64\);")
                    self.assertRegex(rules,
                                     r"pub fn can_enter_opening\([^)]*\) -> bool\s*\{\s*return "
                                     r"!(?:Self|WormholeRules)::is_outside_opening\(current_distance_squared\) "
                                     r"&& (?:Self|WormholeRules)::crosses_plane\(before, after, motion\);")
