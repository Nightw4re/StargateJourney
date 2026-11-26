import json
import tempfile
import unittest
from pathlib import Path

from stage_fire_pits import audit_fire_pit_worldgen, fire_pit_emitters, fire_pit_interactions, fire_pit_template_support, stage_fire_pits


class FirePitConversionTests(unittest.TestCase):
    blocks = (Path(__file__).resolve().parents[1]
              / "src/main/java/net/povstalec/sgjourney/common/blocks")

    def test_registration_and_original_interactions(self):
        with tempfile.TemporaryDirectory() as output:
            stage = Path(output)
            (stage / "src").mkdir()
            stage_fire_pits(stage, ["sgjourney:fire_pit"], self.blocks)
            generated = (stage / "src/fire_pits_generated.rs").read_text()
            self.assertIn('"sgjourney:fire_pit"', generated)
            self.assertIn('"minecraft:flint_and_steel"', generated)
            self.assertIn('"minecraft:fire_charge"', generated)
            self.assertIn("Payment::Wear(1)", generated)
            self.assertIn("Payment::Consume(1)", generated)
            pack = json.loads((stage / "assets/sgjourney/polytone/block_modifiers/fire_pit.json").read_text())
            self.assertEqual(pack["targets"], ["sgjourney:fire_pit"])
            particles = pack["particle_emitters"]
            self.assertEqual([particle["particle"] for particle in particles],
                             ["minecraft:smoke", "minecraft:flame"])
            for particle in particles:
                self.assertEqual(particle["tick_source"], "animate_tick")
                self.assertEqual(particle["spawn_location"], "lower_corner")
                self.assertEqual([particle[key] for key in ("x", "y", "z")], ["0.5", "0.3", "0.5"])
                self.assertEqual([particle[key] for key in ("dx", "dy", "dz")], ["0.0"] * 3)
                self.assertEqual(particle["state_predicate"], {
                    "predicate_type": "minecraft:blockstate_match",
                    "block_state": {"Name": "sgjourney:fire_pit", "Properties": {"lit": "true"}},
                })

    def test_rebased_particle_registration_order_and_height(self):
        source = (self.blocks / "FirePitBlock.java").read_text(encoding="utf-8-sig")
        registrations = (self.blocks.parent / "init/BlockInit.java").read_text(encoding="utf-8-sig")
        converted = fire_pit_emitters(
            source.replace("pos.getY() + 0.3D", "pos.getY() + 0.2D"),
            registrations.replace("15, ParticleTypes.FLAME", "15, ParticleTypes.SOUL_FIRE_FLAME"),
            "LIT", "lit", ["sgjourney:fire_pit"],
        )
        particles = converted["sgjourney:fire_pit"]["particle_emitters"]
        self.assertEqual([particle["particle"] for particle in particles],
                         ["minecraft:smoke", "minecraft:soul_fire_flame"])
        self.assertEqual([particle["y"] for particle in particles], ["0.2", "0.2"])
        with self.assertRaisesRegex(ValueError, "emitting block"):
            fire_pit_emitters(source.replace("pos.getY() + 0.3D", "pos.getY() + 1.2D"),
                              registrations, "LIT", "lit", ["sgjourney:fire_pit"])

    def test_original_template_pits_have_centered_wall_posts(self):
        data = Path(__file__).resolve().parents[1] / "src/main/resources/data"
        report = audit_fire_pit_worldgen(data, ["sgjourney:fire_pit"])
        self.assertEqual(report["deferred_support"], {})
        self.assertEqual(sum(report["template_placements_with_center_support"].values()), 166)

    def test_missing_or_lowered_post_stays_unverified(self):
        palette = [
            {"Name": "sgjourney:fire_pit"},
            {"Name": "minecraft:sandstone_wall", "Properties": {"up": "false"}},
        ]
        template = {"palette": palette, "blocks": [
            {"pos": [0, 1, 0], "state": 0},
            {"pos": [0, 0, 0], "state": 1},
        ]}
        self.assertEqual(fire_pit_template_support(template, {"sgjourney:fire_pit"}), (1, [[0, 1, 0]]))
        palette[1]["Properties"]["up"] = "true"
        self.assertEqual(fire_pit_template_support(template, {"sgjourney:fire_pit"}), (1, []))

    def test_changed_java_cost_and_unsupported_action(self):
        source = (self.blocks / "FirePitBlock.java").read_text(encoding="utf-8-sig")
        flags, changed = fire_pit_interactions(source.replace("shrink(1)", "shrink(3)"), "LIT")
        self.assertEqual(3, flags)
        self.assertEqual([rule[0] for rule in changed], ["false", "false"])
        _, reversed_guard = fire_pit_interactions(source.replace("== false", "== true", 1), "LIT")
        self.assertEqual([rule[0] for rule in reversed_guard], ["true", "false"])
        self.assertEqual(("Consume", "3"), changed[-1][-2:])
        with self.assertRaisesRegex(ValueError, "ignition rule"):
            fire_pit_interactions(source.replace("shrink(1)", "replaceItem(1)"), "LIT")


if __name__ == "__main__":
    unittest.main()
