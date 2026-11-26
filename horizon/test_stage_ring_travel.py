"""Detect changed Java clearance and traveler-volume semantics during conversion."""
import importlib.util
from pathlib import Path
import unittest

from stage_mesh import source


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("stage_transport_rings", HERE / "stage-transport-rings.py")
RINGS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RINGS)


class RingTravelConversion(unittest.TestCase):
    def test_upstream_geometry_and_predicates(self):
        java = HERE.parent / "src/main/java/net/povstalec/sgjourney"
        entity = source(java / "common/block_entities/transporter/AbstractTransportRingsEntity.java")
        changed = entity.replace("i <= 16", "i <= 20").replace("transportPos.getX() - 1", "transportPos.getX() - 2")
        rust = "\n".join(RINGS.travel_geometry(java, changed))
        self.assertIn("[-2, 0, -1, 2, 3, 2]", rust)
        self.assertIn("(4, 20, 1,", rust)
        self.assertIn("(1, 20, 0,", rust)
        with self.assertRaisesRegex(ValueError, "clearance predicate"):
            RINGS.travel_geometry(java, entity.replace("if(!level.getBlockState(pos.below(i))", "if(isSpecial() && !level.getBlockState(pos.below(i))"))
