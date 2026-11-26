"""Regenerate the pocket computer against upstream data and simulated rebases."""

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from stage_crystal_programming import stage


ROOT = Path(__file__).resolve().parents[1]
JAVA = Path("src/main/java/net/povstalec/sgjourney")


class CrystalProgrammingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "upstream"
        self.output = Path(temp.name) / "stage"
        needed = (
            "StargateJourney.java", "client/screens/crystal_computer/PocketCrystalComputerMainScreen.java",
            "common/init/ItemInit.java", "common/items/CrystalComputerItem.java", "common/items/IHolderItem.java",
            "common/packets/ServerboundCrystalComputerUpdatePacket.java", "common/misc/ComponentHelper.java",
        )
        for part in needed:
            target = self.project / JAVA / part
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / JAVA / part, target)
        crystals = JAVA / "common/items/crystals"
        shutil.copytree(ROOT / crystals, self.project / crystals)
        lang = Path("src/main/resources/assets/sgjourney/lang")
        (self.project / lang).mkdir(parents=True)
        for locale in ("en_us", "cs_cz"):
            shutil.copyfile(ROOT / lang / f"{locale}.json", self.project / lang / f"{locale}.json")

    def modify(self, path, old, new):
        file = self.project / JAVA / path
        src = file.read_text(encoding="utf-8")
        self.assertIn(old, src)
        file.write_text(src.replace(old, new), encoding="utf-8")

    def test_registered_crystals_and_packet(self):
        report = stage(self.project, self.output)
        self.assertEqual(report["updatePacket"], "sgjourney:c2s_crystal_computer_update")
        self.assertEqual(report["maxFrequencyInputLength"], 19)
        self.assertEqual(set(report["frequencyCrystals"]), {"sgjourney:communication_crystal",
                                                          "sgjourney:advanced_communication_crystal"})
        self.assertEqual(set(report["holderCrystals"]) - set(report["frequencyCrystals"]),
                         {"sgjourney:memory_crystal", "sgjourney:advanced_memory_crystal"})
        rust = (self.output / report["generatedModule"]).read_text(encoding="utf-8")
        zeroes = re.search(r"DECIMAL_ZEROES: &\[u32\] = &\[([\d, ]+)\]", rust)
        self.assertIsNotNone(zeroes)
        codepoints = set(map(int, zeroes[1].split(", ")))
        self.assertIn(ord("０"), codepoints)
        self.assertIn(ord("٠"), codepoints)
        self.assertNotIn(ord("𝟘"), codepoints)  # Java parseInt reads one UTF-16 char at a time.

    def test_upstream_registry_and_main_screen_changes_regenerate(self):
        registry = "common/init/ItemInit.java"
        self.modify(registry, '"advanced_communication_crystal"', '"new_crystal"')
        self.modify(registry, '"pocket_crystal_computer"', '"portable_computer"')
        screen = "client/screens/crystal_computer/PocketCrystalComputerMainScreen.java"
        self.modify(screen, "setMaxLength(19)", "setMaxLength(21)")
        packet = "common/packets/ServerboundCrystalComputerUpdatePacket.java"
        self.modify(packet, '"c2s_crystal_computer_update"', '"new_update"')
        report = stage(self.project, self.output)
        self.assertEqual(report["computer"], "sgjourney:portable_computer")
        self.assertEqual(report["maxFrequencyInputLength"], 21)
        self.assertEqual(report["updatePacket"], "sgjourney:new_update")
        self.assertIn("sgjourney:new_crystal", report["frequencyCrystals"])
        self.assertNotIn("sgjourney:advanced_communication_crystal", report["holderCrystals"])
        rust = (self.output / report["generatedModule"]).read_text(encoding="utf-8")
        self.assertIn('pub const UPDATE_PACKET: &str = "sgjourney:new_update"', rust)
        self.assertIn("pub const MAX_INPUT_LENGTH: usize = 21;", rust)

    def test_holder_size_and_extracted_quantity_follow_upstream(self):
        self.modify("common/init/ItemInit.java", ".stacksTo(16)", ".stacksTo(8)")
        self.modify("common/items/IHolderItem.java", "extractItem(0, 1, false)", "extractItem(0, 2, false)")
        report = stage(self.project, self.output)
        self.assertEqual(set(report["holderStackLimits"].values()), {8})
        self.assertEqual(report["holderExtractCount"], 2)
        rust = (self.output / report["generatedModule"]).read_text(encoding="utf-8")
        self.assertIn('"sgjourney:communication_crystal" => 8,', rust)
        self.assertIn("pub const HOLDER_EXTRACT: u32 = 2;", rust)

    def test_changed_numeric_type_stops_conversion(self):
        self.modify("client/screens/crystal_computer/PocketCrystalComputerMainScreen.java",
                    "Integer.parseInt(text)", "Long.parseLong(text)")
        with self.assertRaisesRegex(ValueError, "editBox filter"):
            stage(self.project, self.output)

    def test_tooltip_uses_rebased_range_branch_keys_and_styles(self):
        crystal = "common/items/crystals/CommunicationCrystalItem.java"
        self.modify(crystal, '!hasFrequency ? getRangeIncrease() : 0', '!hasFrequency ? getRangeIncrease() : 7')
        self.modify(crystal, 'append(": " + getFrequency(stack))', 'append(" = " + getFrequency(stack))')
        self.modify("common/misc/ComponentHelper.java", "ChatFormatting.DARK_GRAY", "ChatFormatting.WHITE")
        report = stage(self.project, self.output)
        native = (self.output / report["tooltipModule"]).read_text(encoding="utf-8")
        self.assertIn('if frequency.is_none() { range } else { 7 }', native)
        self.assertIn('format!("{}{}", " = ", value)', native)
        self.assertIn('communication_crystal.description", vec![]), 0xffffffff)', native)
        keys = report["tooltipTranslations"]
        self.assertEqual(len(keys), 5)
        for language in ("en_us", "cs_cz"):
            path = self.output / "assets/sgjourney/lang" / f"{language}.json"
            original = self.project / "src/main/resources/assets/sgjourney/lang" / path.name
            names = json.loads(original.read_text(encoding="utf-8-sig"))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8-sig")),
                             {k: names[k] for k in keys if k in names})

    def test_new_registration_in_known_tier_generates_without_manual_edits(self):
        registry = self.project / JAVA / "common/init/ItemInit.java"
        text = registry.read_text(encoding="utf-8")
        item = re.search(r'public static final DeferredItem<CommunicationCrystalItem> ADVANCED_COMMUNICATION_CRYSTAL\s*=[^;]+;', text)[0]
        added = item.replace("ADVANCED_COMMUNICATION_CRYSTAL", "ANCIENT_CRYSTAL").replace('"advanced_communication_crystal"', '"ancient_crystal"')
        registry.write_text(text.replace(item, item + "\n" + added), encoding="utf-8")
        report = stage(self.project, self.output)
        self.assertIn("sgjourney:ancient_crystal", report["frequencyCrystals"])
        self.assertEqual(report["holderStackLimits"]["sgjourney:ancient_crystal"], 16)

    def test_unrecognized_upstream_range_tier_is_reported(self):
        self.modify("common/init/ItemInit.java", "new CommunicationCrystalItem.Advanced(",
                    "new CommunicationCrystalItem.Dense(")
        with self.assertRaisesRegex(ValueError, "range tier.*advanced_communication_crystal"):
            stage(self.project, self.output)

    def test_unrecognized_upstream_range_policy_is_reported(self):
        self.modify("common/items/crystals/CommunicationCrystalItem.java",
                    "!hasFrequency ? getRangeIncrease()", "hasFrequency ? getRangeIncrease()")
        with self.assertRaisesRegex(ValueError, "frequency/range tooltip branch"):
            stage(self.project, self.output)

    def test_packet_clear_and_computer_clear_must_agree(self):
        self.modify("common/items/CrystalComputerItem.java", "Tag.TAG_BYTE", "Tag.TAG_LONG")
        with self.assertRaisesRegex(ValueError, "server save/remove"):
            stage(self.project, self.output)
