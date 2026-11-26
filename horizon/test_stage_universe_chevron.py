from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import stage_universe_chevron as chevron
from test_stage_block_models import ASSETS, COMMON, converter


class SourceChevron(TestCase):
    def test_active_block_inherits_native_redstone_behavior_and_uses_java_geometry(self):
        registry=converter.registrations(COMMON/"init/BlockInit.java",r"=\s*(?:register\w+|BLOCKS\.register)")
        init=registry["universe_stargate_chevron"]
        port=chevron.state_port(COMMON/"blocks",init)
        self.assertEqual(port.template,"minecraft:redstone_lamp")
        self.assertEqual(port.definition["collision_shapes"],{"default":[]})
        self.assertEqual(port.definition["state_light"]["values"],{"true":7,"false":0})
        boxes=port.definition["shapes"]["values"]
        self.assertEqual(len(boxes),12)
        self.assertEqual(boxes["east_up"],[[0,0,0,1/16,1,1]])
        self.assertEqual(boxes["up_south"],[[0,0,0,1,1/16,1]])
        self.assertEqual(boxes["down_west"],[[0,15/16,0,1,1,1]])
        with TemporaryDirectory() as tmp:
            stage=Path(tmp)
            result=chevron.stage(COMMON.parent,stage)
            self.assertEqual(result["orientations"],12)
            _,variants,assets,_,decls=converter.convert_blockstates(ASSETS/"blockstates/universe_stargate_chevron.json",ASSETS,
                stage,init,state_port=port,java_blocks=COMMON/"blocks")
            self.assertEqual(decls["default_state"],{"orientation":"up_north","lit":"false","waterlogged":"false"})
            self.assertIn(Path("models/block/universe_stargate_chevron.obj"),assets)

    def test_changed_source_thickness_follows_rebase_and_new_edge_behavior_is_rejected(self):
        original=chevron.source
        def thicker(path):
            return original(path).replace('1.0D, 16.0D, 16.0D);','2.0D, 16.0D, 16.0D);')
        with patch.object(chevron,"source",thicker):
            shapes,_,_=chevron.read(COMMON/"blocks")
            self.assertEqual(shapes["east_up"],[[0,0,0,2/16,1,1]])
        with patch.object(chevron,"source",lambda path:original(path).replace("scheduleTick(pos1, this, 4)","scheduleTick(pos1, this, 9)")):
            with self.assertRaisesRegex(ValueError,"four-tick"):
                chevron.read(COMMON/"blocks")

