"""Keep the equipment placed by a creative ring item in sync with upstream."""

import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nbtlib import parse_nbt
import stage_ring_creative as creative


HERE = Path(__file__).resolve().parent
ENERGY_SPEC = importlib.util.spec_from_file_location("stage_energy", HERE / "stage-energy.py")
ENERGY = importlib.util.module_from_spec(ENERGY_SPEC)
ENERGY_SPEC.loader.exec_module(ENERGY)


class RingCreativeTests(unittest.TestCase):
    def test_changed_capacity_and_crystal_slot_propagate(self):
        java = HERE.parent / "src/main/java/net/povstalec/sgjourney"
        read_original = creative.source

        def changed(path):
            text = read_original(path)
            if path.name == "CommonTransporterConfig.java":
                return text.replace('"server.ancient_transport_rings_energy_capacity", 1_000_000',
                                    '"server.ancient_transport_rings_energy_capacity", 720_000')
            if path.name == "AncientTransportRingsBlock.java":
                return text.replace("registries, 2, new ItemStack", "registries, 7, new ItemStack")
            return text

        with TemporaryDirectory() as directory:
            stage = Path(directory)
            power = ENERGY.generate(java, stage / "src/energy_config_generated.rs")
            with patch.object(creative, "source", changed):
                variants = creative.ring_creative(java, stage, power)
            stacks = {v["item"]: parse_nbt(v["block_entity_data"]) for v in variants}
            ancient = stacks["sgjourney:ancient_transport_rings"]
            self.assertEqual(int(ancient["energy"]), 720_000)
            self.assertEqual(int(ancient["crystal_inventory"]["Items"][2]["Slot"]), 7)
            for stack in stacks.values():
                cell = stack["energy_inventory"]["Items"][0]
                self.assertEqual(str(cell["id"]), power["power_cell_item"])
                vial = cell["components"]["minecraft:container"][0]["item"]
                self.assertEqual(int(vial["components"][power["components"]["fluid"]]["amount"]),
                                 power["java_defaults"]["vial_capacity"])
