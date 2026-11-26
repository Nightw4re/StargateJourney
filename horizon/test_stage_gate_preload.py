"""Verify the original StargateNetwork search bounds, order and inputs without a server."""
import json
from pathlib import Path
from shutil import copy2
import tempfile
import unittest
from stage_gate_preload import generate


MAIN=Path(__file__).resolve().parents[1]/"src/main"
COMMON=MAIN/"java/net/povstalec/sgjourney/common"


class GatePreloadTest(unittest.TestCase):
    def test_built_in_dimension_tags_and_original_scan(self):
        locations=MAIN/"resources/data"
        tags={path.stem:json.loads(path.read_text())["preload_stargate_structures"]
              for path in locations.glob("*/sgjourney/space_location/*.json")
              if "preload_stargate_structures" in json.loads(path.read_text())}
        self.assertEqual(tags["destiny"],["sgjourney:has_stargate"])
        self.assertEqual(tags["overworld"],["sgjourney:buried_stargate","sgjourney:terra_stargate"])
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/"generated.rs"
            flags=generate(COMMON,output)
            self.assertEqual(flags,{"dial_tag":"sgjourney:network_stargate","config_key":"common_stargate_search","search_radius":150,"origin":[0,0,0],"perimeter_cells":25})
            self.assertIn("(1, -1, 1), (1, 0, 1), (1, 1, 1), (1, 1, 0)",output.read_text())

    def test_source_changes_move_search_origin_and_expand_its_radius(self):
        with tempfile.TemporaryDirectory() as tmp:
            common=Path(tmp)/"common"
            for rel in ("data/StargateNetwork.java","config/CommonGenerationConfig.java","world/UniqueStructurePlacement.java","init/TagInit.java","sgjourney/StargateInfo.java","sgjourney/Dialing.java","../StargateJourney.java"):
                (common/rel).parent.mkdir(parents=True,exist_ok=True)
                copy2(COMMON/rel,common/rel)
            config=common/"config/CommonGenerationConfig.java"
            config.write_text(config.read_text().replace('center_x_chunk_offset", 0,','center_x_chunk_offset", -3,'))
            java=common/"data/StargateNetwork.java"
            java.write_text(java.read_text().replace("radius <= 2;","radius <= 3;"))
            result=generate(common,common/"generated.rs")
            self.assertEqual(result["origin"],[-48,0,0])
            self.assertEqual(result["perimeter_cells"],49)
            original = common/"world.toml"
            original.write_text("[server]\ncommon_stargate_search = true\nstargate_generation_center_x_chunk_offset = 2\n")
            self.assertEqual(generate(common, common/"generated.rs", original)["origin"], [32,0,0])
            self.assertIn('DIAL_TAG:&str="sgjourney:has_stargate"',(common/"generated.rs").read_text())
            java.write_text(java.read_text().replace("TagInit.Structures.HAS_STARGATE :", "TagInit.Structures.BURIED_STARGATE :"))
            self.assertEqual(generate(common, common/"generated.rs", original)["dial_tag"], "sgjourney:buried_stargate")
            original.write_text('[server]\ncommon_stargate_search = "true"\n')
            with self.assertRaisesRegex(ValueError, "must be a boolean"):
                generate(common, common/"generated.rs", original)
