"""Run the freshly staged crystal-programming rules without Cargo or Horizon."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_crystal_programming import stage


PROJECT = Path(__file__).resolve().parents[1]

RUST_CASES = r'''
include!("crystal_programming_generated.rs");

#[test]
fn empty_clears_but_zero_programs_a_frequency() {
    assert_eq!(parse_frequency(""), Ok(None));
    for text in ["0", "+0", "-0", "000"] {
        assert_eq!(parse_frequency(text), Ok(Some(0)), "{text:?}");
    }
}

#[test]
fn signed_integer_limits_and_overflow() {
    for (text, value) in [("2147483647", i32::MAX), ("-2147483648", i32::MIN),
                          ("+42", 42), ("-00042", -42)] {
        assert_eq!(parse_frequency(text), Ok(Some(value)), "{text:?}");
    }
    for text in ["2147483648", "+2147483648", "-2147483649", "999999999999"] {
        assert!(parse_frequency(text).is_err(), "{text:?}");
    }
}

#[test]
fn rejects_incomplete_and_malformed_input() {
    for text in ["+", "-", "--1", "++1", "-+1", "1-", " 1", "1 ", "42\n", "1_0", "0x10", "1.5", "−3"] {
        assert!(parse_frequency(text).is_err(), "{text:?}");
    }
}

#[test]
fn java_decimal_digits_are_single_utf16_units() {
    for (text, value) in [("١٢", 12), ("-１２", -12), ("४2", 42), ("+３٤", 34)] {
        assert_eq!(parse_frequency(text), Ok(Some(value)), "{text:?}");
    }
    // Supplementary mathematical digits need a surrogate pair. parseInt(String)
    // uses Character.digit(char, 10) and does not join the two UTF-16 units.
    for text in ["𝟘", "𝟡", "½", "²", "Ⅷ", "二", "🍇"] {
        assert!(parse_frequency(text).is_err(), "{text:?}");
    }
}

#[test]
fn enforces_the_generated_edit_box_length_even_for_leading_zeroes() {
    assert_eq!(parse_frequency(&"０".repeat(MAX_INPUT_LENGTH)), Ok(Some(0)));
    assert!(parse_frequency(&"０".repeat(MAX_INPUT_LENGTH + 1)).is_err());
}

#[test]
fn holder_and_writable_registry_use_the_original_crystal_kinds() {
    for id in ["sgjourney:memory_crystal", "sgjourney:advanced_memory_crystal"] {
        assert!(holder_crystal(id));
        assert!(holder_limit(id) > 0);
        assert!(!writable_crystal(id));
    }
    for id in ["sgjourney:communication_crystal", "sgjourney:advanced_communication_crystal"] {
        assert!(holder_crystal(id));
        assert!(writable_crystal(id));
        assert!(holder_limit(id) >= HOLDER_EXTRACT);
    }
    assert!(!holder_crystal("minecraft:stone"));
    assert!(!writable_crystal("minecraft:stone"));
    assert_eq!(holder_limit("minecraft:stone"), 0);
}
'''


class GeneratedCrystalRust(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "rustc required for standalone Rust unit tests")
    def test_generated_rules(self):
        with tempfile.TemporaryDirectory() as name:
            output = Path(name)
            report = stage(PROJECT, output)
            source = (output / report["generatedModule"]).with_name("frequency_tests.rs")
            source.write_text(RUST_CASES, encoding="utf-8")
            binary = output / ("frequency_tests.exe" if os.name == "nt" else "frequency_tests")
            for command in (
                ["rustc", "--edition=2021", "--test", "-C", "debuginfo=0", str(source), "-o", str(binary)],
                [str(binary), "--test-threads=1"],
            ):
                result = subprocess.run(command, cwd=output, capture_output=True, text=True,
                                        encoding="utf-8", errors="replace", timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
