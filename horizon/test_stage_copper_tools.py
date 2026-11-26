from pathlib import Path
import json
import tempfile
import unittest

from stage_copper_tools import rules, stage


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"


class CopperInteractions(unittest.TestCase):
    def test_java_wax_criterion_and_order_are_regenerated(self):
        from stage_copper_tools import waxing_effects
        from stage_mesh import source
        original=source(JAVA/"common/blocks/SGJourneyWeatheringBlock.java")
        self.assertEqual(waxing_effects(original), (True, True))
        before="if(player instanceof ServerPlayer serverPlayer)"
        criterion="CriteriaTriggers.ITEM_USED_ON_BLOCK.trigger(serverPlayer, pos, stack);"
        self.assertEqual(waxing_effects(original.replace(before,"").replace(criterion,"")), (False, True))
        self.assertEqual(waxing_effects(original.replace("waxedState.get(), 11","waxedState.get(), 3")), (True,False))
        with self.assertRaisesRegex(ValueError,"criterion"):
            waxing_effects(original.replace("ITEM_USED_ON_BLOCK","PLACED_BLOCK"))

    def test_ordinary_axe_actions_are_extracted_from_the_registered_block_classes(self):
        from stage_copper_tools import tool_bindings
        states={"sgjourney:exposed_naquadah_copper_lamp","sgjourney:waxed_exposed_naquadah_copper_lamp"}
        self.assertEqual(tool_bindings(JAVA,states),["AxeScrape","AxeWaxOff"])

    def test_forward_inverse_and_terminal_transitions(self):
        states = ["sgjourney:" + wax + age + "naquadah_copper_lamp"
                  for wax in ("", "waxed_") for age in ("", "exposed_", "weathered_", "oxidized_")]
        wax, scrape, unwax, event = rules(JAVA, set(states))
        self.assertEqual(len(wax), 4)
        self.assertEqual(len(scrape), 3)
        self.assertEqual(event, 3003)
        self.assertNotIn(states[0], scrape)
        self.assertNotIn(states[7], scrape)
        for i in range(4):
            self.assertEqual(wax[states[i]], states[4+i])
            self.assertEqual(unwax[states[4+i]], states[i])
            if i:
                self.assertEqual(scrape[states[i]], states[i-1])
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            (out / "src").mkdir()
            blocks = out / "data/sgjourney/horizon/block"
            blocks.mkdir(parents=True)
            base = blocks / "naquadah_copper_lamp.json"
            base.write_text('{"properties":{"hardness":5}}')
            report = stage(JAVA, out, {states[0], states[1]})
            self.assertEqual(report["weathering"], {states[0]: states[1]})
            self.assertEqual(json.loads(base.read_text())["properties"], {"hardness": 5, "random_ticks": True})
            generated = (out / "src/copper_tools_generated.rs").read_text()
            self.assertIn("WEATHERING_PROBABILITY: f32 = 0.05688889", generated)
            self.assertIn("AGE_MODIFIERS: &[f32] = &[0.5, 0.5, 0.125, 0.0]", generated)
            self.assertFalse(report["wax"])
            self.assertEqual(report["scrape"], {states[1]: states[0]})

