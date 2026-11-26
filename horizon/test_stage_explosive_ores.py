import importlib.util
import tempfile
import unittest
from pathlib import Path

from stage_block_states import read_block_state_port
from stage_explosive_ores import explosion_drop_rules, stage_explosive_ores


HERE = Path(__file__).resolve().parent
BLOCKS = HERE.parent / "src/main/java/net/povstalec/sgjourney/common/blocks"
spec = importlib.util.spec_from_file_location("stage_data_ores", HERE / "stage-data.py")
stage_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage_data)


class ExplosiveOresTest(unittest.TestCase):
    def test_inherited_behavior_in_registered_blocks(self):
        registrations = stage_data.registrations(BLOCKS.parent / "init/BlockInit.java", r"=\s*(?:register\w+|BLOCKS\.register)")
        rules = explosion_drop_rules(registrations, BLOCKS)
        ores = {f"sgjourney:{prefix}{kind}_ore" for prefix in ("", "nether_", "deepslate_")
                for kind in ("naquadria", "naquadah")}
        expected = ores | {"sgjourney:raw_naquadria_block", "sgjourney:raw_naquadah_block", "sgjourney:pure_naquadah_block"}
        self.assertEqual(rules, dict.fromkeys(expected, False))
        for name in rules:
            port = read_block_state_port(registrations[name.split(":")[1]], BLOCKS)
            self.assertEqual(port.definition["default_state"]["unstable"], "false")
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            (stage / "src").mkdir()
            selected = {"sgjourney:naquadah_ore"}
            self.assertEqual(stage_explosive_ores(stage, registrations, BLOCKS, selected), dict.fromkeys(selected, False))
            self.assertIn('("sgjourney:naquadah_ore", false)', (stage / "src/explosive_ores_generated.rs").read_text())

    def test_new_subclass_can_override_rule_and_unknown_conditions_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            blocks = Path(directory)
            (blocks / "ExplosiveBlock.java").write_text("class ExplosiveBlock extends Block { boolean canDropFromExplosion() { return false; } }")
            new = blocks / "NewOre.java"
            new.write_text("class NewOre extends ExplosiveBlock { boolean canDropFromExplosion() { return true; } }")
            registration = {"new": "() -> new NewOre()"}
            self.assertEqual(explosion_drop_rules(registration, blocks), {"sgjourney:new": True})
            new.write_text(new.read_text().replace("return true", "return condition()"))
            with self.assertRaisesRegex(ValueError, "NewOre.canDropFromExplosion"):
                explosion_drop_rules(registration, blocks)

