"""Upstream buried placement, original gate links and independent config bounds."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import nbtlib

from stage_assets import read_json
from stage_buried_gates import SET, NATIVE, buried_bounds, generate
from stage_gate_structures import BASE, DHD, GATE_MARKER, DHD_MARKER, identifier_path, unique_entry

SOURCE = Path(__file__).resolve().parents[1] / "src/main/resources/data"
JAVA = SOURCE.parents[1] / "java/net/povstalec/sgjourney/common"


class BuriedGates(unittest.TestCase):
    def test_buried_bounds_can_differ_from_surface_bounds(self):
        with tempfile.TemporaryDirectory() as root:
            java = Path(root)
            for name in ("world/UniqueStructurePlacement.java","config/CommonGenerationConfig.java"):
                path = java/name
                path.parent.mkdir()
                source = (JAVA/name).read_text(encoding="utf-8")
                if name.startswith("config"):
                    for key, value in [("stargate_generation_center_x_chunk_offset",-4),("stargate_generation_center_z_chunk_offset",9),
                                       ("buried_stargate_generation_x_bound",13),("buried_stargate_generation_z_bound",21)]:
                        source,count = re.subn(r'("server\.'+key+r'",\s*)-?\d+',lambda m:m[1]+str(value),source)
                        self.assertEqual(count,1)
                path.write_text(source,encoding="utf-8")
            self.assertEqual(buried_bounds(java),[[-4,13],[9,21]])

    def test_seed_guarded_original_members_heights_offsets_and_persisted_entities(self):
        set_path = identifier_path(SET,"worldgen/structure_set",".json")
        original = read_json(SOURCE/set_path)
        pending = {identifier_path(entry["structure"],"worldgen/structure",".json").as_posix():"pending"
                   for entry in original["structures"]}
        pending[set_path.as_posix()] = "pending"
        report = {"deferred_biome_tags":{},"deferred_structure_generation":pending,"converted_gate_templates":{}}
        seen = []
        def palette(template, prepared, id, extra):
            seen.append(template)
            return {str(s["Name"]) for s in template["palette"]}
        with tempfile.TemporaryDirectory() as target, patch("stage_buried_gates.supported_states", side_effect=palette):
            stage = Path(target)
            rust = generate(SOURCE,stage,stage,report)
            converted = read_json(stage/set_path)
            self.assertEqual(converted["structures"],original["structures"])
            self.assertEqual(converted["placement"]["locate_offset"],original["placement"]["locate_offset"])
            self.assertEqual(converted["placement"]["salt"],original["placement"]["salt"])
            self.assertEqual(rust.count("start_height: -5,"),3)
            self.assertEqual(rust.count("beard: false,"),3)
            self.assertEqual(len(seen),3)
            for entry, t in zip(original["structures"], seen):
                name = entry["structure"]
                path = identifier_path(name,"worldgen/structure",".json")
                upstream = read_json(SOURCE/path)
                out = read_json(stage/path)
                self.assertEqual(out, {"pedestal":name,"type":NATIVE, **{k:upstream[k] for k in ("biomes","step","spawn_overrides")}})
                self.assertIn(f'("{name}",Some(0),',rust)
                base = unique_entry(t["blocks"],t["palette"],BASE)
                dhd = unique_entry(t["blocks"],t["palette"],DHD)
                self.assertEqual(str(t["palette"][int(base["state"])]["Properties"]["orientation"]),"upward")
                self.assertEqual(list(base["nbt"][GATE_MARKER]["dhd_offset"]),[0,0,3])
                self.assertEqual(list(dhd["nbt"][DHD_MARKER]["gate_offset"]),[0,0,-3])
                cartouche = next(b["nbt"] for b in t["blocks"] if "address_table" in b.get("nbt",{}))
                self.assertEqual(cartouche["generation_step"],nbtlib.Byte(1))
            self.assertFalse(pending)

