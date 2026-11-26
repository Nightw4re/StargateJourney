"""Run the real translator and a standalone Rust test, including an upstream edit."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


JAVA = (Path(__file__).resolve().parents[1] /
        "src/main/java/net/povstalec/sgjourney/common/sgjourney/MemoryDisplayRules.java")


class SharedMemoryDisplay(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("SGJ_JAVA2RUST") and shutil.which("rustc"),
                         "Requires the project translator and rustc")
    def test_shared_meter_and_mutated_upstream_formula(self):
        with tempfile.TemporaryDirectory() as folder:
            cwd = Path(folder)
            source = JAVA.read_text(encoding="utf-8")
            for width, code in ((13, source), (10, source.replace("13.0F", "10.0F"))):
                with self.subTest(width=width):
                    input_file = cwd / JAVA.name
                    input_file.write_text(code, encoding="utf-8")
                    output = cwd / "meter.rs"
                    with output.open("wb") as destination:
                        subprocess.run([os.environ["SGJ_JAVA2RUST"], input_file], stdout=destination,
                                       check=True, timeout=60)
                    with output.open("a", encoding="utf-8") as destination:
                        destination.write(f"""
#[test]
fn display() {{
    assert!(!MemoryDisplayRules::visible(0));
    assert!(MemoryDisplayRules::visible(1));
    assert_eq!(MemoryDisplayRules::width(5, 10), {width // 2});
    assert_eq!(MemoryDisplayRules::width(50, 50), {width});
}}
""")
                    binary = cwd / ("meter.exe" if os.name == "nt" else "meter")
                    subprocess.run(["rustc", "--edition=2021", "--test", "-Awarnings", str(output),
                                    "-o", str(binary)], check=True, timeout=60)
                    subprocess.run([binary, "--test-threads=1"], check=True, timeout=30)

