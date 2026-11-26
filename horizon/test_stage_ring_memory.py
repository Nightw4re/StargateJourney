import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_ring_memory import extract, generate


MAIN = Path(__file__).resolve().parents[1] / "src/main"
JAVA = MAIN / "java/net/povstalec/sgjourney/common"
ASSETS = MAIN / "resources/assets/sgjourney"


class RingMemoryConversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.panel = (JAVA / "block_entities/transporter_controller/GoauldRingPanelEntity.java").read_text(encoding="utf-8")
        cls.button = (JAVA / "misc/TransporterControllerButton.java").read_text(encoding="utf-8")

    def test_upstream_frames_and_labels_are_retained(self):
        spec = extract(self.panel.replace("memory_crystal.invalid_id", "memory_crystal.missing_id"),
                       self.button.replace("PAGE_BACK(5,", "PAGE_BACK(17,"))
        self.assertEqual(spec["frames"]["PAGE_BACK"], 17)
        self.assertTrue(spec["labels"]["INVALID_ID"].endswith("missing_id"))

    def test_changed_destination_semantics_rejected(self):
        with self.assertRaisesRegex(ValueError, "destination or action"):
            extract(self.panel.replace("getTransporter(transporterID.entry())", "lookupByPosition(transporterID.entry())"), self.button)

    @unittest.skipUnless(shutil.which("rustc"), "standalone Rust compiler unavailable")
    def test_pagination_for_short_long_empty_and_shrunken_crystals(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            generate(root, self.panel, self.button, ASSETS, 6)
            tests = root / "src/test.rs"
            tests.write_text('''include!("ring_memory_generated.rs");
use Cell::*;
#[test]
fn short_list_leaves_fifth_destination_accessible() {
    assert_eq!(cells(0,0),[Entry(0),Entry(1),Entry(2),Entry(3),Back,Entry(4)]);
    assert_eq!(cells(5,0),cells(0,0));
    assert_eq!(cells(5,99),cells(5,0));
}
#[test]
fn paging_preserves_physical_entry_indices() {
    assert_eq!(cells(6,0),[Entry(0),Entry(1),Entry(2),Entry(3),Back,Next(1,true)]);
    assert_eq!(cells(6,1),[Entry(4),Entry(5),Entry(6),Entry(7),Previous(0),Next(2,false)]);
    assert_eq!(cells(6,99),cells(6,1));
    assert_eq!(cells(8,1)[5],Next(2,false));
    assert_eq!(cells(9,1)[5],Next(2,true));
}
''', encoding="utf-8")
            binary = root / "ring_memory_test.exe"
            for command in (["rustc","--edition=2021","--test", str(tests), "-o",str(binary)], [str(binary)]):
                result = subprocess.run(command, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)

