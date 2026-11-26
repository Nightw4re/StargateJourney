import json
import shutil
import tempfile
import unittest
from pathlib import Path
from stage_universe_dial import motion_values
from stage_gate_models import gate_mesh

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"


class UniverseMotionTests(unittest.TestCase):
    def test_dual_side_variant_only_bakes_internal_faces_when_front_can_move_alone(self):
        for side in ("front","back"):
            stock=list(gate_mesh(JAVA,"Universe","ring_"+side,False))
            split=list(gate_mesh(JAVA,"Universe","ring_"+side,True))
            self.assertGreater(len(stock),0)
            self.assertGreater(len(split),len(stock))
        self.assertFalse(motion_values(JAVA,{})[0])
        self.assertTrue(motion_values(JAVA,{"only_front_rotates":True})[0])

    def test_updated_java_stop_phase_and_target_formula_reach_the_generated_code(self):
        with tempfile.TemporaryDirectory() as temp:
            java=Path(temp)
            for name in ("common/block_entities/stargate/UniverseStargateEntity.java","common/block_entities/stargate/RotatingStargateEntity.java",
                         "common/config/CommonStargateConfig.java","common/config/ClientStargateConfig.java",
                         "client/resourcepack/stargate_variant/UniverseStargateVariant.java",
                         "client/models/block_entity/UniverseStargateModel.java","common/sgjourney/RotationDirection.java","common/sgjourney/SymbolMap.java"):
                dest=java/name
                dest.parent.mkdir(exist_ok=True,parents=True)
                shutil.copyfile(JAVA/name,dest)
            entity=java/"common/block_entities/stargate/UniverseStargateEntity.java"
            before=motion_values(java,{})
            code=entity.read_text().replace("getChevronWaitTicks() * 8","getChevronWaitTicks() * 5").replace("desiredSymbol / 4","desiredSymbol / 3")
            entity.write_text(code)
            after=motion_values(java,{})
            self.assertEqual((before[6],after[6]),(8,5))
            self.assertIn("symbol / 3",after[-2])


if __name__=="__main__":
    unittest.main()
