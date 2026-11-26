import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_archeology_table as stage

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"

class TableTest(unittest.TestCase):
    def descriptor(self,pack):
        path=pack/"data/sgjourney/horizon/block/archeology_table.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"template":"minecraft:white_glazed_terracotta","default_state":{"facing":"north"},"properties":{"hardness":2.0}}))
        return path

    def test_original_surface_supports_and_empty_space_below(self):
        with tempfile.TemporaryDirectory() as folder:
            pack=Path(folder)
            path=self.descriptor(pack)
            report=stage.stage(JAVA,pack)
            block=json.loads(path.read_text())
            self.assertEqual(report["sgjourney:archeology_table"]["original_collision_boxes"],5)
            self.assertEqual(block["properties"],{"hardness":2.0,"sounds":"minecraft:oak_planks","occludes":False})
            self.assertEqual(block["shapes"],block["collision_shapes"])
            boxes=block["collision_shapes"]["default"]
            def solid(x,y,z):
                return any(a<=x<b and c<=y<d and e<=z<f for a,c,e,b,d,f in boxes)
            self.assertTrue(solid(.5,.95,.5))
            self.assertTrue(solid(.1,.2,.1))
            self.assertFalse(solid(.5,.2,.5))

    def test_rebased_separate_foot_and_changed_component_order(self):
        read=stage.source
        def changed(path):
            s=read(path)
            if path.name=="ArcheologyTableBlock.java":
                return s.replace("Shapes.or(TOP, LEG_1, LEG_2, LEG_3, LEG_4)","Shapes.or(LEG_4, TOP)").replace("14.0D, 15.0D","12.0D, 15.0D")
            return s
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"source",changed):
            pack=Path(folder)
            path=self.descriptor(pack)
            stage.stage(JAVA,pack)
            boxes=json.loads(path.read_text())["shapes"]["default"]
            self.assertEqual(len(boxes),2)
            self.assertEqual(boxes[0],[13/16,0,13/16,15/16,12/16,15/16])
