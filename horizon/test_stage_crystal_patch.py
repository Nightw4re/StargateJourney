"""Compare the emitted worldgen graph to the original CrystalPatchFeature trial loop."""
import json
from pathlib import Path
import random
import runpy
import shutil
import tempfile
import unittest

from stage_crystal_patch import convert

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "src/main/resources/data/sgjourney/worldgen"
COMMON = ROOT / "src/main/java/net/povstalec/sgjourney/common"
AIR = "minecraft:air"
SAND = "sgjourney:sulfur_sand"
BUDDING = "sgjourney:budding_unity"
CRYSTALS = ["sgjourney:" + name for name in
            ("unity_cluster", "small_unity_bud", "medium_unity_bud", "large_unity_bud")]


class Trial:
    def __init__(self, seed, terrain):
        self.rng = random.Random(seed)
        self.draws = []
        self.terrain = terrain
        self.blocks = {}
        self.writes = []

    def draw(self, bound):
        result = self.rng.randrange(bound)
        self.draws.append((bound, result))
        return result

    def block(self, pos):
        return self.blocks.get(pos, self.terrain(*pos))

    def write(self, pos, block):
        self.writes.append((pos, block))
        self.blocks[pos] = block


def reference(trial, origin, config):
    count = 0
    for _ in range(config["tries"]):
        spreads = [config["xz_spread"], config["y_spread"], config["xz_spread"]]
        pos = tuple(start + trial.draw(width + 1) - trial.draw(width + 1)
                    for start, width in zip(origin, spreads))
        x, y, z = pos
        below = (x, y - 1, z)
        if y <= config["max_height"] and trial.block(below) == SAND:
            crystal = CRYSTALS[trial.draw(4)]
            if trial.block(pos) == AIR:
                trial.write(pos, crystal)
                count += 1
            if trial.draw(10) == 0:
                trial.write(below, BUDDING)
    return count > 0


def execute(trial, node, pos):
    if "placement" in node:
        modifiers = node["placement"]
        def visit(index, pos):
            if index == len(modifiers):
                return execute(trial, node["feature"], pos)
            modifier = modifiers[index]
            kind = modifier["type"].split(":")[1]
            if kind == "count":
                results = [visit(index + 1, pos) for _ in range(modifier["count"])]
                return any(results)
            if kind == "randomly_selected":
                options = modifier["placements"]
                modifier = options[trial.draw(len(options))]
                kind = modifier["type"].split(":")[1]
            if kind == "offset":
                pos = tuple(a + modifier[k] for a, k in zip(pos, "xyz"))
            elif kind == "block_predicate_filter":
                if not predicate(trial, modifier["predicate"], pos):
                    return False
            else:
                raise AssertionError(kind)
            return visit(index + 1, pos)
        return visit(0, pos)
    kind = node["type"].split(":")[1]
    if kind == "overlay":
        return any([execute(trial, child, pos) for child in node["features"]])
    if kind == "sequence":
        return all(execute(trial, child, pos) for child in node["features"])
    if kind == "simple_random_selector":
        choices = node["features"]
        return execute(trial, choices[trial.draw(len(choices))], pos)
    if kind == "simple_block":
        trial.write(pos, node["to_place"]["id"])
        return True
    if kind == "no_op":
        return True
    raise AssertionError(kind)


def predicate(trial, node, pos):
    kind = node["type"].split(":")[1]
    if kind == "height_range":
        assert node["min_inclusive"] == {"above_bottom": 0}
        return -64 <= pos[1] <= node["max_inclusive"]["absolute"]
    if kind == "matching_blocks":
        at = tuple(a + b for a, b in zip(pos, node.get("offset", (0, 0, 0))))
        return trial.block(at) == node["blocks"]
    if kind == "not":
        return not predicate(trial, node["predicate"], pos)
    if kind == "true":
        return True
    raise AssertionError(kind)


class CrystalPatchConversion(unittest.TestCase):
    def setUp(self):
        self.definition = json.loads((PACK / "configured_feature/patch_unity.json").read_text())
        self.provider = runpy.run_path(str(ROOT / "horizon/stage-worldgen.py"))["constant_state_provider"]

    def run_seeds(self, terrain, origin, seeds):
        graph = convert(COMMON, self.definition, self.provider)
        all_writes = set()
        results = []
        for seed in seeds:
            with self.subTest(seed=seed):
                actual, original = Trial(seed, terrain), Trial(seed, terrain)
                expected = reference(original, origin, self.definition["config"])
                self.assertEqual(execute(actual, graph, origin), expected)
                self.assertEqual(actual.draws, original.draws)
                self.assertEqual(actual.writes, original.writes)
                all_writes.update(block for pos, block in actual.writes)
                results.append(expected)
        return results, all_writes

    def test_original_surface_mixed_trials_and_all_variants(self):
        def terrain(x, y, z):
            surface = 68 + (x + z) % 3
            return SAND if y <= surface else AIR
        _, writes = self.run_seeds(terrain, (0, 69, 0), range(48))
        self.assertEqual(writes, {*CRYSTALS, BUDDING})

    def test_support_mutation_on_failed_crystal_and_subsequent_visibility(self):
        self.definition["config"].update(xz_spread=0, y_spread=0)
        results, writes = self.run_seeds(lambda x,y,z: SAND if y == 69 else "minecraft:stone",
                                         (0, 70, 0), range(10))
        self.assertEqual(set(results), {False})
        self.assertEqual(writes, {BUDDING})

    def test_above_max_height_skips_selection_and_support_roll(self):
        self.definition["config"].update(xz_spread=0, y_spread=0)
        results, writes = self.run_seeds(lambda x,y,z: SAND, (0, 71, 0), range(3))
        self.assertEqual(set(results), {False})
        self.assertFalse(writes)

    def test_rebase_reads_new_chance_and_rejects_changed_draw_order(self):
        from stage_crystal_patch import original
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            files = ["init/FeatureInit.java", "world/features/CrystalPatchFeature.java",
                     "world/features/configuration/CrystalPatchConfiguration.java"]
            for name in files:
                target = fixture / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(COMMON / name, target)
            worker = fixture / files[1]
            updated = worker.read_text().replace("BUDDING_CHANCE = 10", "BUDDING_CHANCE = 5")
            worker.write_text(updated)
            self.assertEqual(original(fixture)[1], 5)
            worker.write_text(updated.replace("randomSource.nextInt(ySpread)", "randomSource.nextInt(xzSpread)", 1))
            with self.assertRaisesRegex(ValueError, "RNG"):
                original(fixture)