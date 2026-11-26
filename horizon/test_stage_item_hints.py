from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stage_assets import read_json
import stage_item_hints
from stage_item_hints import classes, resolve, stage


class ItemHints(unittest.TestCase):
    def test_inheritance_and_super_order_follow_java(self):
        java = """class Tool extends Item {
          void appendHoverText(ItemStack s, TooltipContext ctx, List<Component> lines, TooltipFlag f) {
            lines.add(ComponentHelper.description("first"));
          }
          class NewTool extends Tool {
            void appendHoverText(ItemStack s, TooltipContext ctx, List<Component> rows, TooltipFlag f) {
              rows.add(ComponentHelper.usage("before"));
              super.appendHoverText(s,ctx,rows,f);
              rows.add(ComponentHelper.usage("after"));
            }
          }
        }"""
        types = classes(java)
        self.assertEqual([text for _, text in resolve("Tool.NewTool", types)], ["before", "first", "after"])
        with self.assertRaisesRegex(ValueError, "specialized"):
            resolve("Tool.NewTool", classes(java.replace("rows.add(", "if (enabled) rows.add(")))

    def test_staged_items_and_translations_from_working_tree(self):
        main = Path(__file__).resolve().parents[1] / "src/main"
        with tempfile.TemporaryDirectory() as folder:
            pack = Path(folder)
            result = stage(main / "java/net/povstalec/sgjourney", main / "resources/assets/sgjourney", pack)
            self.assertIn("sgjourney:golden_graver", result["items"]["GraverItem"])
            rust = (pack / "src/item_hints_generated.rs").read_text(encoding="utf-8")
            self.assertIn('"sgjourney:advanced_materialization_crystal"', rust)
            self.assertNotIn('"sgjourney:memory_crystal"', rust)
            self.assertIn("tooltip.sgjourney.charcoal_stick.description",
                          read_json(pack / "assets/sgjourney/lang/en_us.json"))

    def test_large_crystal_timer_retains_source_duration_separator_and_order(self):
        main = Path(__file__).resolve().parents[1] / "src/main"
        original = stage_item_hints.source

        def changed(path):
            value = original(path)
            if path.name == "ControlCrystalItem.java":
                return value.replace("AUTOCLOSE_SECONDS = 10", "AUTOCLOSE_SECONDS = 12")
            if path.name == "ComponentHelper.java":
                return value.replace('append(": " + Conversion.ticksToString(ticks)).withStyle(formatting)',
                                     'append(" – " + Conversion.ticksToString(ticks)).withStyle(formatting)')
            return value

        with tempfile.TemporaryDirectory() as folder, patch.object(stage_item_hints, "source", changed):
            pack = Path(folder)
            result = stage(main / "java/net/povstalec/sgjourney", main / "resources/assets/sgjourney", pack)
            self.assertEqual(result["items"]["ControlCrystalItem.Large"], ["sgjourney:large_control_crystal"])
            rust = (pack / "src/item_hints_generated.rs").read_text(encoding="utf-8")
            expected_timer = '("tooltip.sgjourney.control_crystal_large.autoclose", 0xaa00aaff, false, Some((" – ", 240)))'
            row = next(line for line in rust.splitlines() if '"sgjourney:large_control_crystal"' in line)
            self.assertIn(expected_timer, row)
            self.assertLess(row.index(expected_timer), row.index("tooltip.sgjourney.control_crystal_large.description"))
            self.assertIn("tooltip.sgjourney.control_crystal_large.autoclose",
                          read_json(pack / "assets/sgjourney/lang/en_us.json"))

