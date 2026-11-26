import tempfile
import unittest
from pathlib import Path

import nbtlib

from stage_assets import read_json, write_json
from stage_gate_structures import BASE, DHD, DHD_MARKER, GATE_MARKER, identifier_path
from stage_nether_temple import FAMILY, stage_nether_temple, supported_states


ROOT = Path(__file__).resolve().parents[1] / "src/main/resources/data"
NAME = "sgjourney:stargate/milky_way/temple/stargate_temple_nether"
DEFINITION = identifier_path(NAME, "worldgen/structure", ".json")


class NetherTempleTest(unittest.TestCase):
    def test_pool_selection_entities_height_and_renamed_blocks(self):
        definition = read_json(ROOT / DEFINITION)
        pool = read_json(ROOT / identifier_path(definition["obstructed_start_pool"], "worldgen/template_pool", ".json"))
        identifier = pool["elements"][0]["element"]["location"]
        path = identifier_path(identifier, "structure", ".nbt")
        template = nbtlib.load(ROOT / path)
        # Minimal target registry for this test. Its state keys and value domains
        # are checked separately against the installed registry during real staging.
        models = {}
        normal_pool = read_json(ROOT / identifier_path(definition["start_pool"], "worldgen/template_pool", ".json"))
        normal = normal_pool["elements"][0]["element"]["location"]
        for candidate in (template, nbtlib.load(ROOT / identifier_path(normal, "structure", ".nbt"))):
            for state in candidate['palette']:
                name = str(state['Name']).replace("minecraft:chain", "minecraft:iron_chain")
                if name.startswith("minecraft:"):
                    schema = models.setdefault(name, {"schema": {}})["schema"]
                    for key, value in state.get("Properties", {}).items():
                        values = schema.setdefault(key, {"named": []})["named"]
                        if str(value) not in values:
                            values.append(str(value))
        report = {"deferred_structure_generation": {DEFINITION.as_posix(): ""}, "deferred_biome_tags": {},
                  "automatic_gate_structures": [], "converted_gate_templates": {}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_json(root / "model-states.json", models)
            code = stage_nether_temple(ROOT, root, root, report)
            staged = nbtlib.load(root / path)
            self.assertEqual(template["size"], staged["size"])
            self.assertEqual([(b["pos"], b["state"]) for b in template["blocks"]],
                             [(b["pos"], b["state"]) for b in staged["blocks"]])
            self.assertEqual(report["nether_temple"]["height"], [33, 70])
            self.assertEqual(report["nether_temple"]["pool"], definition["obstructed_start_pool"])
            self.assertIn("min_y: 33, max_y: 70", code)
            self.assertIn("minecraft:iron_chain", code)
            self.assertIn("minecraft:piston_head", code)
            self.assertIn(f'id: "{normal}"', code)
            self.assertIn(f'id: "{identifier}"', code)
            entities = {str(b["nbt"]["id"]): b["nbt"] for b in staged["blocks"] if "nbt" in b}
            self.assertIn(GATE_MARKER, entities[BASE])
            self.assertIn(DHD_MARKER, entities[DHD])
            self.assertEqual(read_json(root / DEFINITION)["biomes"], definition["biomes"])
            del models["minecraft:piston_head"]
            write_json(root / "model-states.json", models)
            with self.assertRaisesRegex(ValueError, "unavailable block minecraft:piston_head"):
                supported_states(template, root, identifier)

    def test_deferred_biome_keeps_original_definition_pending(self):
        tag = read_json(ROOT / DEFINITION)["biomes"][1:]
        report = {"deferred_biome_tags": {tag: ["minecraft:is_nether"]},
                  "deferred_structure_generation": {DEFINITION.as_posix(): "pending"}}
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("= None", stage_nether_temple(ROOT, Path(tmp), Path(tmp), report))
            self.assertFalse((Path(tmp) / DEFINITION).exists())
            self.assertIn(DEFINITION.as_posix(), report["deferred_structure_generation"])

