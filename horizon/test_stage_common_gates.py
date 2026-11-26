"""Verify independent common-gate variants and the source default toggle."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_assets import read_json
from stage_common_gates import SET, generate
from stage_gate_structures import BASE, GATE_MARKER, identifier_path, unique_entry

SOURCE=Path(__file__).resolve().parents[1]/"src/main/resources/data"


class CommonGates(unittest.TestCase):
    def test_common_templates_keep_their_own_flags_and_original_weights(self):
        key=identifier_path(SET,"worldgen/structure_set",".json")
        original=read_json(SOURCE/key)
        for setting in (True,False):
            pending={identifier_path(m["structure"],"worldgen/structure",".json").as_posix():"pending" for m in original["structures"]}
            standalone = [ns+":stargate/milky_way/pedestal/stargate_pedestal_deep_dark" for ns in ("sgjourney","common_stargates")]
            pending.update({identifier_path(id,"worldgen/structure",".json").as_posix():"pending" for id in standalone})
            pending[key.as_posix()]="pending"
            report={"deferred_biome_tags":{},"deferred_structure_generation":pending}
            def palette(t,_,id,extra):
                gate=unique_entry(t["blocks"],t["palette"],BASE)["nbt"]
                if str(gate[GATE_MARKER]["structure"]).startswith("common_stargates:"):
                    self.assertEqual((int(gate["display_id"]),int(gate["upgraded"])),(1,1))
                    self.assertEqual(int(gate[GATE_MARKER]["primary"]),0)
                else:
                    self.assertEqual(int(gate[GATE_MARKER]["primary"]),1)
                return {str(s["Name"]) for s in t["palette"]}
            with tempfile.TemporaryDirectory() as folder, patch("stage_common_gates.supported_states",side_effect=palette):
                dest=Path(folder)
                rust=generate(SOURCE,dest,dest,report,setting)
                converted=read_json(dest/key)
                self.assertEqual(original["placement"],converted["placement"])
                self.assertEqual(converted["structures"],[m for m in original["structures"] if "/milky_way/" in m["structure"]])
                self.assertEqual(len(converted["structures"]),10)
                self.assertEqual(report["standalone_gate_structures"],sorted(standalone))
                for id in standalone:
                    path=identifier_path(id,"worldgen/structure",".json")
                    self.assertTrue((dest/path).is_file())
                    self.assertNotIn(id,[row["structure"] for row in converted["structures"]])
                self.assertEqual(len(list(dest.rglob("*.nbt"))),0)
                for row in converted["structures"]:
                    name=row["structure"]
                    path=identifier_path(name,"worldgen/structure",".json")
                    d=read_json(SOURCE/path)
                    block=read_json(dest/path)
                    self.assertEqual(block["biomes"],d["biomes"] if setting else "#common_stargates:horizon_common_disabled")
                    values=d["start_height"]
                    lo=values["absolute"] if "absolute" in values else values["min_inclusive"]["absolute"]
                    hi=values["absolute"] if "absolute" in values else values["max_inclusive"]["absolute"]
                    heightmap = 'Some(HeightmapType::OceanFloorWg)' if 'project_start_to_heightmap' in d else 'None'
                    self.assertIn(f'(\"{name}\",{lo},{hi},{heightmap},true),',rust)
                    src=read_json(SOURCE/identifier_path(d["start_pool"],"worldgen/template_pool",".json"))
                    self.assertTrue(all(f'("{name}@{e["element"]["location"]}",{e["weight"]})' in rust for e in src["elements"]))

