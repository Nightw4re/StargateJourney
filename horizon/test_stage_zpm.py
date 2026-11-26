"""Check that Zero Point Module data and transfer rules are generated from Java."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_assets import read_json, write_json
import stage_zpm


ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / "src/main/java/net/povstalec/sgjourney"
DEVICES = ("zpm_holder", "zpm_plug", "zpm_port", "zpm_hub")


class ZeroPointModuleTests(unittest.TestCase):
    def test_lightmap_byte_order_for_independent_channels(self):
        from stage_render_light import from_java_light
        for java, expected in ((0, 0), (0xF00000, 0x00F0), (0x0000F0, 0xF000),
                               (0x3000B0, 0xB030), (0xF000F0, 0xF0F0)):
            with self.subTest(java=java):
                self.assertEqual(from_java_light(java), expected)

    def test_registrations_transfer_rates_and_holder_shape(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            (output / "src").mkdir()
            blocks = output / "data/sgjourney/horizon/block"
            for block in DEVICES:
                write_json(blocks / (block + ".json"), {"properties": {"hardness": 5}})
            report = stage_zpm.stage(JAVA, output)
            self.assertEqual(report["holders"], ["sgjourney:" + block for block in DEVICES])
            self.assertEqual(report["energy_per_entropy_level"], 100_000_000_000)
            native = (output / "src/zpm_generated.rs").read_text()
            self.assertIn('role: Role::Plug, reach: 1000000000', native)
            self.assertIn('role: Role::Port, reach: 100000000000', native)
            self.assertIn('EXTERNAL_ITEM_CAPABILITY: bool = false', native)
            self.assertIn("WORKING_LIGHT: u32 = 61680;", native)
            self.assertEqual(native.count("light_sample: None"), 3)
            self.assertIn("light_sample: Some(Direction::Up)", native)
            holder = read_json(blocks / "zpm_holder.json")
            self.assertEqual(holder["properties"], {"hardness": 5, "requires_tool": True})
            self.assertEqual(holder["shapes"]["default"][0],
                             [5.5 / 16, 0.0, 5.5 / 16, 10.5 / 16, 9.0 / 16, 10.5 / 16])
            plug = read_json(blocks / "zpm_plug.json")["shapes"]["values"]
            self.assertEqual(plug["north"], plug["south"])
            self.assertEqual(plug["east"], plug["west"])
            self.assertNotEqual(plug["north"], plug["east"])

            original_source = stage_zpm.source

            def rebased(path):
                text = original_source(path)
                if path.name == "AbstractZPMHolderRenderer.java":
                    return text.replace("WORKING_ZPM_LIGHT = 15728880", f"WORKING_ZPM_LIGHT = {0x3000B0}")
                if path.name == "ZPMHubRenderer.java":
                    return text.replace("Direction.UP", "Direction.SOUTH")
                return text.replace('"server.zpm_energy_per_entropy_level", 100_000_000_000L',
                                    '"server.zpm_energy_per_entropy_level", 90_000L')

            with patch.object(stage_zpm, "source", rebased):
                report = stage_zpm.stage(JAVA, output)
            self.assertEqual(report["energy_per_entropy_level"], 90_000)
            self.assertEqual(report["render_light"]["working_horizon"], 0xB030)
            self.assertIn(f"WORKING_LIGHT: u32 = {0xB030};", (output / "src/zpm_generated.rs").read_text())
            self.assertIn("light_sample: Some(Direction::South)", (output / "src/zpm_generated.rs").read_text())

    def test_optional_vanilla_emissive_rules_follow_source_and_copies(self):
        from stage_zpm_vanilla_light import rules, source_release
        sources = {
            "world/level/block/Blocks.java": """
                public static final Block TEST_BLOCK = register("test_block",
                    new Block(Properties.of().emissiveRendering(Blocks::always)));
                public static final Block SENSOR = register("sensor", new Block(Properties.of().emissiveRendering(
                    (state, level, pos) -> SculkSensorBlock.getPhase(state) == SculkSensorPhase.COOLDOWN)));
                public static final Block COPY = register("copy", new Block(Properties.ofLegacyCopy(SENSOR)));
            """,
            "world/level/block/state/BlockBehaviour.java": """
                static Properties ofLegacyCopy(BlockBehaviour block) {
                    blockbehaviour$properties.emissiveRendering = blockbehaviour$properties1.emissiveRendering;
                    return blockbehaviour$properties;
                }
            """,
            "world/level/block/SculkSensorBlock.java": """
                static final EnumProperty<SculkSensorPhase> PHASE = BlockStateProperties.SCULK_SENSOR_PHASE;
                static SculkSensorPhase getPhase(BlockState state) {return state.getValue(PHASE);}
            """,
            "world/level/block/state/properties/BlockStateProperties.java":
                'SCULK_SENSOR_PHASE = EnumProperty.create("sensor_phase", SculkSensorPhase.class);',
            "world/level/block/state/properties/SculkSensorPhase.java":
                'COOLDOWN("cooled"); String getSerializedName() { return this.name; }',
            "client/renderer/LevelRenderer.java": """
                static int getLightColor(BlockAndTintGetter level, BlockState state, BlockPos pos) {
                    if (state.emissiveRendering(level, pos)) {return 15728880;}
                }
            """,
        }
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = root / "META-INF/MANIFEST.MF"
            manifest.parent.mkdir()
            manifest.write_text("Manifest-Version: 1.0\n\nName: net/neoforged/neoforge/versions/neoform/\n"
                                "Specification-Version: 1.21.1\nImplementation-Version: 1.21.1-test\n")
            self.assertEqual(source_release(root, "1.21.1")["neoform"], "1.21.1-test")
            with self.assertRaisesRegex(ValueError, "Minecraft 1.22"):
                source_release(root, "1.22")
            for path, java in sources.items():
                path = root / "net/minecraft" / path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(java, encoding="utf8")
            light, mapped, digests = rules(root)
            self.assertEqual(light, 15728880)
            self.assertEqual(dict(mapped), {"minecraft:test_block": None,
                                            "minecraft:sensor": ("sensor_phase", "cooled"),
                                            "minecraft:copy": ("sensor_phase", "cooled")})
            self.assertEqual(set(digests), sources.keys())
            path = root / "net/minecraft/world/level/block/state/BlockBehaviour.java"
            path.write_text(sources["world/level/block/state/BlockBehaviour.java"]
                            .replace(".emissiveRendering", ".differentProperty"), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "original vanilla ZPM light source"):
                rules(root)

    @unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "Java toolchain unavailable")
    def test_extracted_original_java_rule_across_final_entropies(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            test = output / "ZeroPointProbe.java"
            test.write_text("""import java.util.Arrays;
import net.povstalec.sgjourney.common.sgjourney.EnergyRules;

final class ZeroPointProbe {
    public static void main(String[] args) {
        check(3, 3, 5, 0);
        check(8, 8, 10, 1);
        check(23, 23, 5, 2);
        check(99, 28, 0, 3);
    }

    static void check(long request, long moved, long balance, long entropy) {
        long[] result = EnergyRules.depleteZeroPointEnergy(8L, 0, request, 10L, 3);
        if (!Arrays.equals(result, new long[] {moved, balance, entropy})) {
            throw new AssertionError(Arrays.toString(result));
        }
    }
}
""", encoding="utf-8")
            rules = JAVA / "common/sgjourney/EnergyRules.java"
            for command in (["javac", "-d", str(output), str(test), str(rules)],
                            ["java", "-cp", str(output), "ZeroPointProbe"]):
                result = subprocess.run(command, cwd=output, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
