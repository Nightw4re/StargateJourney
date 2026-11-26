import tempfile
import unittest
from pathlib import Path

from stage_assets import read_json
from stage_memory_presentation import extract, stage
from stage_mesh import source


ROOT = Path(__file__).resolve().parents[1]
COMMON = ROOT / "src/main/java/net/povstalec/sgjourney/common"


class MemoryDisplayConversion(unittest.TestCase):
    def test_original_meter_and_translations_stage_together(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            report = stage(ROOT, output)
            self.assertTrue((ROOT / report["java2rustSource"]).is_file())
            manifest = (ROOT / "horizon/crates/sgjourney-address/build.rs").read_text(encoding="utf-8")
            self.assertIn(f'("MemoryDisplayRules.java", "{report["java2rustModule"]}")', manifest)
            rust = (output / report["module"]).read_text(encoding="utf-8")
            self.assertIn("const COLOR: u32 = 38399;", rust)
            self.assertIn("const VISIBLE_ENTRIES: usize = 10", rust)
            staged = read_json(output / "assets/sgjourney/lang/en_us.json")
            self.assertTrue(set(report["tooltipKeys"]) <= staged.keys())

    def test_rebase_updates_tooltip_and_requires_shared_meter(self):
        crystal = source(COMMON / "items/crystals/MemoryCrystalItem.java")
        computer = source(COMMON / "items/CrystalComputerItem.java")
        helper = source(COMMON / "misc/ComponentHelper.java")
        spec = extract(crystal.replace("i < 10;", "i < 6;").replace("0x0095ff", "0xff5500"),
                       computer, helper)
        self.assertEqual((spec["limit"], spec["color"]), (6, 0xff5500))
        with self.assertRaisesRegex(ValueError, "crystal bar width"):
            extract(crystal.replace("MemoryDisplayRules.width", "otherWidth"), computer, helper)

