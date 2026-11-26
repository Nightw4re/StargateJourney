from pathlib import Path
import tempfile
import unittest

from stage_vial_holders import extract, stage


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class VialHolderTests(unittest.TestCase):
    def test_registered_holders_and_display_match_java(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out / "src").mkdir()
            result = stage(JAVA, out)
            self.assertEqual(result["holders"], ["sgjourney:matok", "sgjourney:naquadah_power_cell"])
            self.assertEqual(result["colors"]["heavy_liquid_naquadah"], "dark_green")
            self.assertEqual(result["empty"], "[-]")
            self.assertEqual(result["cell_buffer"], "tooltip.sgjourney.energy_buffer")
            self.assertEqual(result["cell_buffer_color"], "dark_red")
            self.assertEqual(result["cell_description_color"], "dark_gray")
            self.assertEqual(result["cell_usage"], "tooltip.sgjourney.naquadah_power_cell.reload")
            self.assertIn("tooltip.sgjourney.holding", (out / "src/vial_holders_generated.rs").read_text())

    def test_rebased_holder_registration_and_bar_width(self):
        with tempfile.TemporaryDirectory() as folder:
            import shutil
            root = Path(folder)
            common = root / "common"
            for name in ("items/FluidItem.java", "items/StaffWeaponItem.java", "items/PowerCellItem.java",
                         "init/ItemInit.java", "init/FluidInit.java", "misc/ComponentHelper.java", "capabilities/SingleItemHandler.java"):
                dst = common / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(JAVA / "common" / name, dst)
            item = common / "items/FluidItem.java"
            item.write_text(item.read_text().replace("13.0F", "11.0F"))
            ids = common / "init/ItemInit.java"
            ids.write_text(ids.read_text().replace('register("matok"', 'register("renamed_staff"'))
            data = extract(root)
            self.assertEqual(data["width"], 11)
            self.assertIn("sgjourney:renamed_staff", data["holders"])

