"""Native hand-device settings track actual registry entries, mode logic and numeric effects."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import stage_kara_kesh


ROOT = Path(__file__).resolve().parents[1] / "src/main"
JAVA = ROOT / "java/net/povstalec/sgjourney"
ASSETS = ROOT / "resources/assets/sgjourney"


class HandDeviceConversion(TestCase):
    def test_source_outputs(self):
        with TemporaryDirectory() as folder:
            pack=Path(folder)
            result=stage_kara_kesh.stage(JAVA,ASSETS,pack)
            self.assertEqual(result["component"],"sgjourney:kara_kesh_mode")
            self.assertEqual(result["declarative_messages"],["sgjourney:call_forwarding_device"])
            self.assertNotIn("dragon",str(result["deferred_target_types"]))
            rust=(pack/"src/kara_kesh_generated.rs").read_text()
            self.assertIn('"Work In Progress","dark_red",false',rust)
            self.assertIn('("minecraft:slowness",200,255)',rust)
            self.assertIn('TICKS:[i32;2]=[50,200]',rust)

    def test_source_effect_and_text_changes_are_regenerated(self):
        read=stage_kara_kesh.source
        def changed(path):
            java=read(path)
            if path.name=="KaraKeshItem.java":
                return java.replace("MobEffects.WITHER, 200, 1","MobEffects.WITHER, 80, 3").replace("0.4F + 0.8F", "0.6F + 0.3F")
            if path.name=="CallForwardingDevice.java":
                return java.replace("Work In Progress","Development build")
            return java
        with TemporaryDirectory() as folder, patch.object(stage_kara_kesh,"source",changed):
            pack=Path(folder)
            stage_kara_kesh.stage(JAVA,ASSETS,pack)
            rust=(pack/"src/kara_kesh_generated.rs").read_text()
            self.assertIn('("minecraft:wither",80,3)',rust)
            self.assertIn('"Development build","dark_red",false',rust)
            self.assertIn("draw() * 0.6_f32 + 0.3_f32",rust)

    def test_sound_moving_before_cooldown_requires_converter_review(self):
        original=stage_kara_kesh.source
        def changed(path):
            code=original(path)
            if path.name=="KaraKeshItem.java":
                sound=next(line.strip() for line in code.splitlines() if "target.playSound(" in line)
                code=code.replace(sound,"").replace("if(getMode(stack) == Mode.KNOCKBACK)", sound+"\nif(getMode(stack) == Mode.KNOCKBACK)",1)
            return code
        with TemporaryDirectory() as folder, patch.object(stage_kara_kesh,"source",changed):
            with self.assertRaisesRegex(ValueError,"order of Kara Kesh"):
                stage_kara_kesh.stage(JAVA,ASSETS,Path(folder))

