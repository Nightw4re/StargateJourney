"""A new item registered with an upstream crystal class inherits its tier."""
import tempfile
import unittest
from pathlib import Path

from stage_dhd_crystals import effect_constants, effect_slots, registered_items


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class CrystalTierConversion(unittest.TestCase):
    def test_original_effect_scan_and_protocol_slot_follow_java(self):
        holder = (JAVA / "common/block_entities/dhd/CrystalDHDEntity.java").read_text(encoding="utf-8")
        self.assertEqual(effect_slots(holder, 9), (1, 9, 0))
        rebased = holder.replace("for(int i = 1; i < 9; i++)", "for(int i = 2; i < 8; i++)")
        rebased = rebased.replace("advancedProtocolsActive = !crystalHandler.getStackInSlot(0)",
                                  "advancedProtocolsActive = !crystalHandler.getStackInSlot(1)")
        self.assertEqual(effect_slots(rebased, 9), (2, 8, 1))
        with self.assertRaisesRegex(ValueError, "outside"):
            effect_slots(holder, 8)

    def test_additional_registration_shares_energy_and_range_tiers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = Path("common/init/ItemInit.java")
            (root / source).parent.mkdir(parents=True)
            upstream = (JAVA / source).read_text(encoding="utf-8")
            additions = [
                'ITEMS.register("relay_mk_two", () -> new CommunicationCrystalItem.Advanced(properties));',
                'ITEMS.register("small_cell", () -> new EnergyCrystalItem(properties));',
            ]
            (root / source).write_text(upstream + "\n" + "\n".join(additions), encoding="utf-8")
            lines = effect_constants(JAVA, registered_items(root), 9)
        self.assertTrue(any('"sgjourney:relay_mk_two"' in line and '=> Some(1)' in line for line in lines))
        self.assertTrue(any('"sgjourney:small_cell"' in line and '=> Some(0)' in line for line in lines))

