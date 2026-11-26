"""Test the live Java harvest converter and the native snapshot hand-off."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_machine_harvest import stage


HERE = Path(__file__).resolve().parent
JAVA = HERE.parent / "src/main/java/net/povstalec/sgjourney"
RES = HERE.parent / "src/main/resources"


class MachineHarvest(unittest.TestCase):
    def test_machine_registrations_produce_one_carrier_per_drop(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            result = stage(JAVA, RES, dest)
            self.assertEqual(set(result["drops"]), {"crystallizer", "advanced_crystallizer",
                                                    "naquadah_liquidizer", "heavy_naquadah_liquidizer", "large_naquadah_battery"})
            generated = (dest / "src/machine_harvest_generated.rs").read_text(encoding="utf-8")
            self.assertIn('LIQUIDIZER_ENERGY_LABEL: &str = "tooltip.sgjourney.energy"', generated)
            self.assertIn('LIQUIDIZER_ENERGY_COLOR: &str = "dark_red"', generated)
            for block, target in result["drops"].items():
                loot = json.loads((dest / f"data/sgjourney/loot_table/blocks/{block}.json").read_text())
                self.assertEqual(loot["pools"], [{"rolls": 1, "entries": [{"type":"minecraft:item",
                                                                          "name": f"sgjourney:{target}"}]}])

    def test_battery_uses_original_limits_order_and_gui(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            battery = stage(JAVA, RES, target)["battery"]
            self.assertEqual((battery["capacity"], battery["transfer"], battery["slots"]),
                             (1_000_000_000, 100_000, [0, 1]))
            self.assertEqual(battery["quick_move_slots"], 0)
            self.assertEqual(battery["unregistered_source_classes"], ["BatteryItem"])
            source = (target / "src/battery_generated.rs").read_text()
            self.assertIn("[[8.0,36.0],[152.0,36.0]]", source)
            self.assertIn("[44.0,18.0,0.0,166.0,88.0,52.0]", source)
            for item in ("energy_crystal","advanced_energy_crystal","naquadah_power_cell","zero_point_module"):
                self.assertIn('"sgjourney:' + item + '"',source)
            art = Path("assets/sgjourney/textures/gui/battery.png")
            self.assertEqual((target / art).read_bytes(), (RES / art).read_bytes())

    @unittest.skipUnless(shutil.which("rustc"), "standalone Rust compiler unavailable")
    def test_generated_item_charge_preserves_signed_java_long(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            stage(JAVA, RES, p)
            entry = p / "tests.rs"
            entry.write_text("""include!("src/battery_generated.rs");
#[test]
fn energy_block_item_reads_only_preferred_present_value() {
    assert_eq!(item_charge(None,None),0);
    assert_eq!(item_charge(Some(i64::MAX),Some(7)),i64::MAX);
    assert_eq!(item_charge(Some(-17),Some(7)),-17);
    assert_eq!(item_charge(None,Some(CAPACITY+22)),CAPACITY+22);
    assert_eq!(item_charge(Some(0),Some(CAPACITY)),0);
}""")
            binary = p / "tests.exe"
            subprocess.run(["rustc", "--test", entry, "-o", binary], check=True, capture_output=True)
            subprocess.run([binary], check=True, capture_output=True)

    def test_shift_click_policy_tracks_java_counted_slots_and_overrides(self):
        from stage_battery import quick_move_slots
        from stage_machine_harvest import method
        from stage_mesh import source
        root = JAVA / "common/menu"
        menu, inventory = source(root/"BatteryMenu.java"), source(root/"InventoryMenu.java")
        self.assertEqual(quick_move_slots(menu, inventory, method), 0)
        with self.assertRaisesRegex(ValueError, "reachable quick-move slots"):
            quick_move_slots(menu.replace("this.addSlot(", "this.addBlockEntitySlot("), inventory, method)
        with self.assertRaisesRegex(ValueError, "overrides quickMoveStack"):
            quick_move_slots(menu + " public ItemStack quickMoveStack(Player p, int slot) { }", inventory, method)

    def test_explosion_policy_follows_player_only_drops_and_flags_new_java_callbacks(self):
        from stage_machine_harvest import direct_harvest_only
        with tempfile.TemporaryDirectory() as folder:
            result=stage(JAVA,RES,Path(folder))
            self.assertEqual(set(result["explosion_removal_without_inventory_spill"]),set(result["drops"]))
            self.assertEqual(result["battery"]["slot_limit"],1)
            for owner in result["drops"]:
                with self.assertRaisesRegex(ValueError,"onExplosionHit"):
                    direct_harvest_only("public void onExplosionHit(Level level) {}",owner)

    def test_upstream_change_to_saved_contents_requires_new_mapping(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            for name in ("StargateJourney.java", "common/init/BlockInit.java", "common/blocks/tech/AbstractLiquidizerBlock.java"):
                dest = data / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(JAVA / name, dest)
            dest.write_text(dest.read_text().replace("blockentity.saveToItem(", "saveEnergyOnly("), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "AbstractLiquidizerBlock"):
                stage(data, RES, data / "stage")
            self.assertFalse((data / "stage").exists())

    @unittest.skipUnless(shutil.which("rustc"), "standalone Rust compiler unavailable")
    def test_saved_contents_can_only_be_consumed_once_by_the_matching_harvest(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            shutil.copyfile(HERE / "native-dev/src/machine_harvest_pending.rs", dest / "pending.rs")
            test = dest / "test.rs"
            test.write_text('''mod pending;
#[test]
fn consume_and_expire() {
    let mut state = pending::Pending::default();
    let pos = [5, 74, 9];
    let data = (42_i64, 5, [Some("vial"), None], "naquadah");
    state.store("abydos", pos, 1, data);
    assert!(state.take("earth", pos, 1).is_none());
    assert!(state.take("abydos", pos, 2).is_none());
    assert_eq!(state.take("abydos", pos, 1), Some(data));
    assert!(state.take("abydos", pos, 1).is_none());
    state.store("earth", pos, 1, data);
    state.store("abydos", pos, 1, data);
    state.expire("abydos");
    assert!(state.take("abydos", pos, 1).is_none());
    assert_eq!(state.take("earth", pos, 1), Some(data));
}
''', encoding="utf-8")
            binary = dest / "harvest_test.exe"
            subprocess.run(["rustc", "--test", "--edition=2021", test, "-o", binary], check=True,
                           capture_output=True, timeout=60)
            subprocess.run([binary, "--test-threads=1"], check=True, capture_output=True, timeout=30)

