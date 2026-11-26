"""Data bindings for native arrows and the required Horizon impact hook opt-in."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import stage_trinium_arrow as converter

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent/"src/main"
JAVA=ROOT/"java/net/povstalec/sgjourney"
RES=ROOT/"resources"
ITEM=Path("data/sgjourney/horizon/item/trinium_arrow.json")


class TriniumArrowConversion(TestCase):
    def prepare(self,root):
        (root/ITEM).parent.mkdir(parents=True)
        (root/ITEM).write_text('{"template":"minecraft:paper","components":{"minecraft:max_stack_size":64}}')

    def test_vanilla_carrier_retains_the_original_item_properties_and_block_tag(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            self.prepare(root)
            result=converter.stage(JAVA,RES,root)
            self.assertEqual(result["tag"],"sgjourney:trinium_arrow_can_break")
            self.assertEqual(json.loads((root/ITEM).read_text()), {
                "template":"minecraft:arrow","components":{"minecraft:max_stack_size":64}})
            self.assertIn('const BREAKABLE:&str="sgjourney:trinium_arrow_can_break"',(root/"src/trinium_arrow_generated.rs").read_text())

    def test_rebase_changing_break_behavior_is_reported(self):
        read=converter.source
        def changed(path):
            text=read(path)
            return text.replace("destroyBlock(blockHitResult.getBlockPos(), true)",
                                "destroyBlock(blockHitResult.getBlockPos(), false)") if path.name=="TriniumArrow.java" else text
        with TemporaryDirectory() as folder, patch.object(converter,"source",changed):
            self.prepare(Path(folder))
            with self.assertRaisesRegex(ValueError,"Unconverted trinium arrow"):
                converter.stage(JAVA,RES,Path(folder))

