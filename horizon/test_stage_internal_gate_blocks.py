import json
from pathlib import Path
import tempfile
import unittest

import stage_internal_gate_blocks as gate
ROOT=Path(__file__).resolve().parents[1]


class GateParts(unittest.TestCase):
    def test_discovered_itemless_states_and_actual_voxel_geometry(self):
        with tempfile.TemporaryDirectory() as folder:
            pack=Path(folder)
            report=gate.stage(ROOT,pack)["shapeVariants"]
            self.assertEqual(len(report),10)
            self.assertNotIn("sgjourney:milky_way_ring",report)
            blocks=pack/"data/sgjourney/horizon/block"
            def read(name):return json.loads((blocks/(name+".json")).read_text())
            shielding=read("milky_way_shielding")
            self.assertFalse(shielding["item"])
            self.assertEqual(shielding["default_state"]["shielding_state"],"open")
            shapes=shielding["shapes"]["values"]
            self.assertEqual(len(shapes),4*3*21*6)
            top=shapes["south,regular,above5,moving_1"]
            full=shapes["south,regular,above5,moving_2"]
            self.assertEqual(top[0][1],0.5)
            self.assertEqual(full,[[0.,0.,7.5/16,1.,1.,8.5/16]])
            self.assertNotEqual(full,shapes["south,upward,above5,moving_2"])
            classic=read("classic_ring")
            self.assertEqual(classic["shapes"]["values"]["south,regular,base"][0][2],4/16)
            tollan=read("tollan_ring")
            self.assertNotEqual(tollan["shapes"]["values"]["south,regular,base"],
                                read("universe_ring")["shapes"]["values"]["south,regular,base"])
            self.assertFalse((pack/"data/sgjourney/horizon/item/classic_ring.json").exists())
            self.assertEqual(json.loads((pack/"data/sgjourney/loot_table/blocks/classic_ring.json").read_text())["pools"],[])

