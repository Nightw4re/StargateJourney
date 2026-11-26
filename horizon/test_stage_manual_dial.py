import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from stage_mesh import source
import stage_manual_dial as stage

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"


def generate():
    with tempfile.TemporaryDirectory() as folder:
        pkg=Path(folder)
        (pkg/"src").mkdir()
        stage.stage(JAVA,pkg)
        return (pkg/"src/manual_dial_generated.rs").read_text()


class ManualDialTests(unittest.TestCase):
    def test_both_rotating_block_and_entity_are_required_for_registration(self):
        generated=generate()
        for name in ("classic","milky_way","universe"):
            self.assertIn(f'base:"sgjourney:{name}_stargate",ring:"sgjourney:{name}_ring"',generated)
        for name in ("andromeda","pegasus","tollan"):
            self.assertNotIn(f'"sgjourney:{name}_stargate"',generated)
        self.assertIn("if current == 0 && previous == 15",generated)
        self.assertIn("return Edge::Close;",generated)

    def test_world_config_key_default_and_guard_follow_upstream(self):
        from stage_dhd_memory import import_policy
        common = JAVA/"common"
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source_config = directory/"sgjourney-common.toml"
            world_policy = directory/"stargate-system-policy.tsv"
            source_config.write_text("[server]\nenable_redstone_dialing = false\n")
            import_policy(common, source_config, world_policy)
            self.assertEqual(world_policy.read_text(), "enable_redstone_dialing\tfalse\n")
            source_config.write_text('[server]\nenable_redstone_dialing = "false"\n')
            with self.assertRaisesRegex(ValueError, "Expected boolean"):
                import_policy(common, source_config, directory/"invalid.tsv")
            self.assertFalse((directory/"invalid.tsv").exists())
            for subfolder in ("config", "block_entities/stargate"):
                (directory/subfolder).mkdir(parents=True)
            config = directory/"config/CommonStargateConfig.java"
            gate = directory/"block_entities/stargate/RotatingStargateEntity.java"
            config.write_text('switch_field = server.define("server.new_gate_input_option", false);')
            gate.write_text(source(common/"block_entities/stargate/RotatingStargateEntity.java")
                            .replace("enable_redstone_dialing.get()", "switch_field.get()"), encoding="utf8")
            self.assertEqual(stage.redstone_policy(directory), ("new_gate_input_option", False))
            gate.write_text(gate.read_text(encoding="utf8").replace("!CommonStargateConfig", "CommonStargateConfig"), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "configuration guard"):
                stage.redstone_policy(directory)

    def test_upstream_changes_to_symbol_index_and_direction_regenerate(self):
        def change(path):
            code=source(path)
            if path.name=="UniverseStargateEntity.java":
                return code.replace("int segment6 = rotation / 6;","int segment6 = rotation / 3;")
            if path.name=="RotatingStargateEntity.java":
                return code.replace("this.signalStrength > 7","this.signalStrength > 5")
            return code
        with patch.object(stage,"source",change):
            generated=generate()
        self.assertIn("let segment6 = rotation / 3",generated)
        self.assertIn("else if signal>5",generated)


if __name__=="__main__":
    unittest.main()
