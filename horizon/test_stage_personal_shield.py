import shutil
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import stage_personal_shield as shield
from stage_assets import read_json


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class PersonalShieldConversion(unittest.TestCase):
    def test_registered_fuel_locale_and_changed_impact_behavior(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp)
            read = shield.source
            def changed(path):
                text = read(path)
                return text.replace("reverse().scale(0.2)", "reverse().scale(0.35)") if path.stem == "ForgeEvents" else text
            with patch.object(shield, "source", changed):
                result = shield.stage(JAVA, pack)
            self.assertEqual(result["reflection"], 0.35)
            self.assertEqual(result["reflection_paths"], ["native_projectile", "sgjourney:jaffa_plasma"])
            self.assertEqual(result["fuel"], "sgjourney:heavy_liquid_naquadah")
            self.assertIn("fluid_type.sgjourney.heavy_liquid_naquadah", read_json(pack / "assets/sgjourney/lang/en_us.json"))

    def test_shield_wear_tracks_the_original_override(self):
        original = shield.source
        def changed(path):
            text=original(path)
            return text.replace("return 0;", "return amount;") if path.stem=="PersonalShieldItem" else text
        with tempfile.TemporaryDirectory() as tmp, patch.object(shield, "source", changed):
            pack=Path(tmp)
            shield.stage(JAVA,pack)
            generated=(pack/"src/personal_shield_generated.rs").read_text()
            self.assertIn("fn wear(_amount: i32) -> i32 { _amount }", generated)

    def test_unrelated_melee_handler_cannot_mask_projectile_change(self):
        read = shield.source
        def changed(path):
            original = read(path)
            if path.stem != "ForgeEvents":
                return original
            before, after = original.split("void onProjectileHit", 1)
            return before + "void onProjectileHit" + after.replace("EquipmentSlot.CHEST", "EquipmentSlot.HEAD")
        with tempfile.TemporaryDirectory() as tmp, patch.object(shield, "source", changed):
            with self.assertRaisesRegex(ValueError, "shield equipment slot"):
                shield.stage(JAVA, Path(tmp))

    def test_debit_requires_the_original_mutating_fluid_operation(self):
        read = shield.source
        def changed(path):
            original = read(path)
            if path.stem == "PersonalShieldItem":
                return original.replace("cap.drain(amount, IFluidHandler.FluidAction.EXECUTE)",
                                        "cap.drain(amount, IFluidHandler.FluidAction.SIMULATE)")
            return original
        with tempfile.TemporaryDirectory() as tmp, patch.object(shield, "source", changed):
            with self.assertRaisesRegex(ValueError, "drainNaquadah"):
                shield.stage(JAVA, Path(tmp))

    @unittest.skipUnless(shutil.which("rustc"), "standalone rustc unavailable")
    def test_generated_projectile_response_and_partial_fuel(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp)
            shield.stage(JAVA, pack)
            test = pack / "src/test.rs"
            test.write_text('''include!("personal_shield_generated.rs");
#[test]
fn capacity_and_wear() {
    assert_eq!(wear(80), 0);
    assert_eq!(valid_capacity(0), None);
    assert_eq!(valid_capacity(-10), None);
    assert_eq!(valid_capacity(600), Some(600));
    assert_eq!(meter_width(150,300), 7);
    assert_eq!(meter_width(150,600), 3);
}
#[test]
fn impact() {
    assert_eq!(reflect([3.,0.,4.], 0), None);
    let (reversed, fuel) = reflect([3.,0.,4.], 20).unwrap();
    assert!((reversed[0] + 0.6).abs() < 1e-10);
    assert_eq!((reversed[2], fuel), (-0.8,15));
    assert_eq!(reflect([3.,0.,4.], 1).unwrap().1, 0);
    assert_eq!(reflect([0.9,0.,0.], 1).unwrap().1, 1);
}''', encoding="utf-8")
            binary = pack / "shield_test.exe"
            subprocess.run(["rustc", "--test", str(test), "-o", str(binary)], check=True, timeout=60)
            subprocess.run([binary], check=True, timeout=30, capture_output=True)

