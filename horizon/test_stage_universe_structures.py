"""Universe templates, unique placement coordinates and upstream structure modifiers."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import nbtlib

from stage_assets import read_json, write_json
from stage_gate_structures import GATE_MARKER, identifier_path
from stage_universe_structures import BASE, axes, generate

SOURCE=Path(__file__).resolve().parents[1]/"src/main/resources/data"
JAVA=SOURCE.parents[1]/"java/net/povstalec/sgjourney/common"


class UniqueUniverseStructures(unittest.TestCase):
    def test_source_codec_ignores_destiny_y_but_honors_optional_fixed_z(self):
        placement=read_json(SOURCE/"sgjourney/worldgen/structure_set/destiny.json")["placement"]
        self.assertEqual(axes(JAVA, placement),[(0,0,0,64),(None,0,0,64)])
        self.assertEqual(axes(JAVA,{**placement,"y":12,"z":24})[1],(24,0,0,64))
        end=read_json(SOURCE/"sgjourney/worldgen/structure_set/end_stargate_pedestal.json")["placement"]
        self.assertEqual(axes(JAVA,end),[(None,0,8,12),(None,0,8,12)])

    def test_pool_toggle_keeps_original_redstone_entities_and_address(self):
        destiny="sgjourney:stargate/universe/destiny"
        end="sgjourney:stargate/universe/pedestal/universe_stargate_pedestal_island_end"
        def ids(t,*_): return {str(state["Name"]) for state in t["palette"]}
        for obstructed in (True,False):
            with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"SGJ_GENERATE_OBSTRUCTED_STARGATES":str(obstructed)}), patch("stage_universe_structures.target_states",side_effect=ids):
                stage=Path(folder)
                pending={}
                for kind in ("structure","structure_set"):
                    for p in (SOURCE/"sgjourney/worldgen"/kind).rglob("*.json"):
                        pending[p.relative_to(SOURCE).as_posix()]="pending"
                write_json(stage/identifier_path("sgjourney:pegasus_stargate","horizon/block",".json"),{"default_state":{"connected":"false"}})
                report={"deferred_structure_generation":pending,"automatic_gate_structures":[],"deferred_biome_tags":{},"converted_gate_templates":{}}
                generated=generate(SOURCE,stage,stage,stage,report)
                outpost="sgjourney:stargate/pegasus/outpost/lantean_outpost_ocean"
                self.assertEqual(set(report["automatic_gate_structures"]),{destiny,end,outpost})
                self.assertEqual(report["unique_gate_sites"][outpost]["project_start_to_heightmap"],"WORLD_SURFACE_WG")
                self.assertIn("Some(HeightmapType::WorldSurfaceWg)",generated)
                self.assertEqual(report["unique_gate_sites"][end]["template"].endswith("_obstructed"),obstructed)
                for name in (destiny,end):
                    site=report["unique_gate_sites"][name]
                    path=identifier_path(site["template"],"structure",".nbt")
                    original, converted=nbtlib.load(SOURCE/path),nbtlib.load(stage/path)
                    self.assertEqual(original["size"],converted["size"])
                    self.assertEqual([(b["pos"],b["state"]) for b in original["blocks"]],[(b["pos"],b["state"]) for b in converted["blocks"]])
                    gate=next(b["nbt"] for b in converted["blocks"] if b.get("nbt",{}).get("id")==BASE)
                    marker=gate[GATE_MARKER]
                    self.assertEqual(marker["primary"],1)
                    self.assertEqual(marker["protected"],1)
                    self.assertEqual(gate["generation_step"],1)
                    self.assertTrue(any(b.get("nbt",{}).get("id")=="sgjourney:basic_interface" for b in converted["blocks"]))
                    self.assertTrue(any(b.get("nbt",{}).get("id")=="minecraft:comparator" for b in converted["blocks"]))
                    self.assertIn(site["template"],generated)
                    definition=read_json(SOURCE/identifier_path(name,"worldgen/structure",".json"))
                    if "address" in definition["stargate_modifiers"]:
                        self.assertEqual(list(marker["requested_address"]),definition["stargate_modifiers"]["address"]["symbols"])
                        self.assertTrue(marker["randomizable"])
                        self.assertIn("dhd_offset",marker)
                    else:
                        self.assertNotIn("requested_address",marker)
                        self.assertNotIn("dhd_offset",marker)

