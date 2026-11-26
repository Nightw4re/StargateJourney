"""Boundary cases for the same obstruction mask and footprint consumed by Horizon."""
from pathlib import Path
import shutil
import tempfile
import unittest

from stage_gate_obstruction import obstruction_options, stage_obstruction

JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"
ENTITY = Path("common/block_entities/stargate/AbstractStargateEntity.java")
TOLLAN = ENTITY.with_name("TollanStargateEntity.java")
CONFIG = Path("common/config/CommonStargateConfig.java")


class GateObstructionTests(unittest.TestCase):
    def test_options_follow_both_getters_and_registered_keys_and_bounds(self):
        self.assertEqual(obstruction_options(JAVA / "common"), (
            ("max_obstructive_blocks", 12, 1, 21),
            ("max_obstructive_blocks_tollan", 9, 1, 16)))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for path in (ENTITY, TOLLAN, CONFIG):
                target=root/path
                target.parent.mkdir(parents=True,exist_ok=True)
                text=(JAVA/path).read_text(encoding="utf-8")
                text=text.replace("max_obstructive_blocks_tollan","changed_field")
                if path == CONFIG:
                    text=text.replace('"server.changed_field", 9, 1, 16','"server.tollan_aperture", 10, 2, 18')
                target.write_text(text,encoding="utf-8")
            standard,tollan=obstruction_options(root / "common")
            self.assertEqual(standard,("max_obstructive_blocks", 12, 1, 21))
            self.assertEqual(tollan,("tollan_aperture", 10, 2, 18))

    def test_original_aperture_and_all_block_predicates(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "gate.rs"
            offsets, threshold, mask = stage_obstruction(JAVA, target)
            output = target.read_text(encoding="utf-8")
        self.assertEqual(set(offsets), {(x, y) for x in range(-2, 3) for y in range(1, 6)})
        self.assertEqual(threshold, 12)
        self.assertIn('pub(super) const TOLLAN_BASE: &str = "sgjourney:tollan_stargate";', output.splitlines())
        self.assertIn('pub(super) const LIMIT: usize = 12;', output.splitlines())
        for flags in range(16):
            replaceable, gate, shield, lava = (bool(flags & (1 << bit)) for bit in range(4))
            with self.subTest(flags=flags):
                self.assertEqual(bool(mask & (1 << flags)), lava or not (replaceable or gate or shield))
        for name in ("milky_way_stargate", "milky_way_ring", "milky_way_shielding"):
            self.assertIn(f'"sgjourney:{name}"', output)
        self.assertNotIn('"sgjourney:naquadah_block"', output)

    def test_upstream_config_and_block_predicate_change_the_emitted_rust(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for file in (ENTITY, TOLLAN, CONFIG, Path("StargateJourney.java"), Path("common/init/BlockInit.java")):
                (root / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(JAVA / file, root / file)
            shutil.copytree(JAVA / "common/blocks/stargate", root / "common/blocks/stargate")
            config = (root / CONFIG).read_text(encoding="utf-8")
            (root / CONFIG).write_text(config.replace('"server.max_obstructive_blocks", 12', '"server.max_obstructive_blocks", 9'), encoding="utf-8")
            source = (root / ENTITY).read_text(encoding="utf-8")
            (root / ENTITY).write_text(source.replace(" || state.getFluidState().is(Fluids.LAVA)", ""), encoding="utf-8")
            target = root / "out.rs"
            _, threshold, mask = stage_obstruction(root, target)
            self.assertEqual(threshold, 9)
            self.assertFalse(mask & (1 << 9))  # replaceable source lava
            self.assertTrue(mask & 1)          # regular solid
            before = target.read_bytes()
            (root / ENTITY).write_text(source.replace("Fluids.LAVA", "Fluids.WATER"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "predicate"):
                stage_obstruction(root, target)
            self.assertEqual(target.read_bytes(), before)

