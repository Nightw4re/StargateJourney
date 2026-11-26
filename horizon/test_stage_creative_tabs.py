import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_creative_tabs as tabs

JAVA = Path(__file__).resolve().parent.parent / "src/main/java/net/povstalec/sgjourney"


class CreativeRegistryTests(unittest.TestCase):
    def compile(self, substitutions=()):
        original = tabs.source

        def changed(path):
            text = original(path)
            for name, before, after in substitutions:
                if path.name == name:
                    self.assertIn(before, text)
                    text = text.replace(before, after)
            return text

        with tempfile.TemporaryDirectory() as directory, patch.object(tabs, "source", changed):
            pack = Path(directory)
            (pack/"src").mkdir()
            with (pack/"src/creative_tabs_generated.rs").open("w"):
                pass
            report = tabs.stage(JAVA, pack)
            source = (pack/"src/creative_tabs_generated.rs").read_text()
            descriptors = {p.stem: json.loads(p.read_text()) for p in
                           (pack/"data/sgjourney/horizon/creative_tab").glob("*.json")}
            local = json.loads((pack/"assets/sgjourney/lang/en_us.json").read_text(encoding="utf8"))
            return report, source, descriptors, local

    def test_original_membership_order_and_factories(self):
        report, source, descriptors, lang = self.compile()
        self.assertEqual(set(descriptors), {"stargate_items","stargate_stuff","stargate_blocks"})
        self.assertEqual(descriptors["stargate_items"], {"title":"itemGroup.stargate_items","icon":"sgjourney:naquadah","items":[]})
        self.assertTrue(all(row["title"] in lang for row in descriptors.values()))
        self.assertEqual(report["source_entries"]["minecraft:op_blocks"],14)
        items, rest = source.split('"sgjourney:stargate_stuff" =>')
        self.assertLess(items.index("sgjourney:raw_naquadah"),items.index("sgjourney:refined_naquadah"))
        self.assertLess(items.index('Entry::Syringe("prototype_ata")'),items.index('Entry::Syringe("ata")'))
        self.assertIn("Entry::Shield",items)
        stuff, blocks = rest.split('"sgjourney:stargate_blocks" =>')
        self.assertIn('Guard::Upgrades, Entry::Upgrade("sgjourney:milky_way_stargate")',stuff)
        self.assertIn('Guard::Variants, Entry::VariantCatalog',stuff)
        self.assertIn('"sgjourney:large_control_crystal"',stuff)
        self.assertIn('Entry::Entity("sgjourney:classic_dhd"',stuff)
        self.assertIn('("dynamic_symbols".into(), Tag::Byte(0))',stuff)
        self.assertIn('("local_address".into(), Tag::Byte(9))',blocks)
        op = blocks.split('"minecraft:op_blocks" if operator =>')[1]
        self.assertIn('("generation_step".into(), Tag::Byte(2))',op)
        self.assertIn('Entry::Entity("sgjourney:goauld_ring_panel"',op)
        self.assertEqual(len(report["original_tab_order_constraints"]),2)

    def test_upstream_registry_rename_and_dhd_slot_changes(self):
        _, code, _, _ = self.compile([
            ("ItemInit.java", 'register("raw_naquadah"', 'register("new_raw_resource"'),
            ("MilkyWayDHDBlock.java", 'addItem(registries, 7,', 'addItem(registries, 8,'),
        ])
        self.assertIn('Entry::Plain("sgjourney:new_raw_resource")',code)
        dhd = next(line for line in code.splitlines() if 'Entry::Entity("sgjourney:milky_way_dhd"' in line)
        self.assertIn('("Slot".into(), Tag::Int(8))',dhd)

    def test_unknown_factory_stops_conversion(self):
        with self.assertRaisesRegex(ValueError,"Unconverted TabInit"):
            self.compile([("TabInit.java","PersonalShieldItem.personalShieldSetup()","NewItem.charge()")])
