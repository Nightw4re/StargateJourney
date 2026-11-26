"""Exercise actual Ma'Tok staging after a simulated upstream balance and model change."""
import json
import runpy
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


converter = runpy.run_path(str(Path(__file__).with_name("stage-matok.py")))


class MatokConversion(unittest.TestCase):
    def test_first_tick_event_uses_original_registry_identifier_when_sources_are_available(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            owner = root / "net/minecraft/world/entity/projectile/Projectile.java"
            events = root / "net/minecraft/world/level/gameevent/GameEvent.java"
            owner.parent.mkdir(parents=True)
            events.parent.mkdir(parents=True)
            owner.write_text("if (!this.hasBeenShot) { this.gameEvent(GameEvent.FIRE_ONCE, this.getOwner()); this.hasBeenShot = true; }",
                             encoding="utf-8")
            events.write_text('FIRE_ONCE = register("first_tick");', encoding="utf-8")
            event, hashes = converter["projectile_shoot_event"](root)
            self.assertEqual(event, "minecraft:first_tick")
            self.assertEqual(set(hashes), {owner.relative_to(root).as_posix(), events.relative_to(root).as_posix()})
            self.assertEqual(converter["projectile_shoot_event"](None), ("minecraft:projectile_shoot", {}))

    def test_rebase_changes_rust_parameters_and_plasma_mesh(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            java = root / "java"
            for source in ("StargateJourney.java", "common/init/ItemInit.java", "common/init/EntityInit.java",
                           "common/init/DataComponentInit.java", "common/init/TagInit.java", "common/init/FluidInit.java",
                           "common/init/SoundInit.java", "common/entities/PlasmaProjectile.java",
                           "common/items/StaffWeaponItem.java", "common/items/properties/WeaponStatePropertyFunction.java", "client/render/entity/PlasmaProjectileRenderer.java"):
                (java / source).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(converter["JAVA"] / source, java / source)

            def stage():
                out = root / "stage"
                report = converter["stage_matok"](out, java, converter["RESOURCES"])
                rust = (out / "src/matok_generated.rs").read_text(encoding="utf8")
                mesh = (out / "assets/sgjourney/models/block/horizon/jaffa_plasma.obj").read_text(encoding="utf8")
                return report, rust, mesh

            def change(source, old, new):
                path = java / source
                content = path.read_text(encoding="utf8")
                self.assertEqual(1, content.count(old))
                path.write_text(content.replace(old, new), encoding="utf8")

            original, rust, mesh = stage()
            model_path = root / "stage/assets/sgjourney/items/matok.json"
            held = json.loads(model_path.read_text())["model"]["fallback"]
            self.assertEqual((held["property"], held["cases"][0]["when"]), ("minecraft:main_hand", ["left","right"]))
            self.assertEqual(held["fallback"]["model"], original["models"]["closed"])
            self.assertEqual(held["cases"][0]["model"]["on_true"]["model"], original["models"]["open"])
            self.assertEqual(1, original["fuel"]["regular"]["depletion"])
            self.assertEqual(5, original["fuel"]["heavy"]["depletion"])
            self.assertIn("HEAVY_EXPLOSION: f32 = 1.0;", rust)
            self.assertIn("PLASMA_RESTORED_EXPLOSION: f32 = 0.0;", rust)
            self.assertIn("PLASMA_DAMAGE: f32 = 14.0;", rust)
            self.assertIn("PLASMA_HIT_MARGIN: f32 = 0.3;", rust)
            self.assertIn("PLASMA_HIT_SEARCH_PADDING: f64 = 1.0;", rust)
            self.assertIn("PLASMA_OWNER_SEARCH_PADDING: f64 = 1.0;", rust)
            self.assertIn("v -0.5 -0.375 0", mesh.splitlines())
            staff = "common/items/StaffWeaponItem.java"
            change(staff, "HEAVY_LIQUID_NAQUADAH_DEPLETION = 5;", "HEAVY_LIQUID_NAQUADAH_DEPLETION = 7;")
            change(staff, "HEAVY_LIQUID_NAQUADAH_EXPLOSION_POWER = 1;", "HEAVY_LIQUID_NAQUADAH_EXPLOSION_POWER = 2;")
            change("common/entities/PlasmaProjectile.java", "entity.hurt(source, 14.0F)", "entity.hurt(source, 19.5F)")
            change("common/entities/PlasmaProjectile.java", "float explosionPower = 0;", "float explosionPower = 0.5F;")
            change("client/render/entity/PlasmaProjectileRenderer.java", "SIZE = 0.5F;", "SIZE = 0.75F;")
            change("common/items/properties/WeaponStatePropertyFunction.java", "entity != null && ", "")
            updated, rust, mesh = stage()
            self.assertEqual(json.loads(model_path.read_text())["model"]["fallback"]["type"], "minecraft:condition")
            self.assertEqual(original["fuel"]["regular"], updated["fuel"]["regular"])
            self.assertIn("HEAVY_DEPLETION: i32 = 7;", rust)
            self.assertIn("HEAVY_EXPLOSION: f32 = 2.0;", rust)
            self.assertIn("PLASMA_DAMAGE: f32 = 19.5;", rust)
            self.assertIn("PLASMA_RESTORED_EXPLOSION: f32 = 0.5;", rust)
            self.assertIn("v -0.75 -0.625 0", mesh.splitlines())
            self.assertEqual(["f 1/1 2/2 3/3 4/4", "f 4/4 3/3 2/2 1/1"], mesh.splitlines()[-2:])

            registration = "common/init/EntityInit.java"
            builder = '.build(StargateJourney.sgjourneyLocation("jaffa_plasma").toString())'
            change(registration, builder, f".noSave()\n{builder}")
            with self.assertRaisesRegex(ValueError, "saveable plasma entity type"):
                stage()
            change(registration, f".noSave()\n{builder}", builder)

            change("common/entities/PlasmaProjectile.java", "this.hitTargetOrDeflectSelf(hitresult)",
                   "this.handleImpact(hitresult)")
            with self.assertRaisesRegex(ValueError, "collision, movement and gravity order"):
                stage()
