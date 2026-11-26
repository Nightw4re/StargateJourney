import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_fluid_models as stage

ROOT=Path(__file__).resolve().parents[1]
JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"
ASSETS=ROOT/"src/main/resources/assets/sgjourney"

class FluidModels(unittest.TestCase):
    def test_layer_assets_thresholds_and_holder_follow_original(self):
        with tempfile.TemporaryDirectory() as folder:
            pack=Path(folder)
            result=stage.stage(JAVA,ASSETS,pack)
            defs=pack/"assets/sgjourney"
            self.assertEqual(result["item_model_thresholds"],{"sgjourney:vial":9,"sgjourney:naquadah_power_cell":1})
            model=json.loads((defs/"items/vial.json").read_text())["model"]
            self.assertEqual(model["property"], "minecraft:main_hand")
            self.assertEqual(model["cases"][0]["when"], ["left","right"])
            self.assertEqual(model["fallback"]["model"], "sgjourney:item/vial")
            self.assertEqual(result["sdk_gaps"], [])
            ranges=model["cases"][0]["model"]
            self.assertEqual(ranges["type"],"minecraft:range_dispatch")
            self.assertEqual(ranges["entries"][-1]["threshold"],0.95)
            target=ranges["entries"][0]["model"]["model"].split(":")[1]
            data=json.loads((defs/"models"/(target+".json")).read_text())
            for name in data["textures"].values():
                tex="textures/"+name.split(":")[1]+".png"
                self.assertEqual((ASSETS/tex).read_bytes(),(defs/tex).read_bytes())
            gen=(pack/"src/fluid_models_generated.rs").read_text()
            self.assertIn('"sgjourney:naquadah_power_cell", "sgjourney:liquid_naquadah", true',gen)
            self.assertIn('"sgjourney:vial", "sgjourney:liquid_naquadah", false',gen)

    def test_changed_upstream_threshold_is_used_or_rejected_if_unsorted(self):
        read=stage.read_json
        def changed(path):
            val=read(path)
            if path.name=="vial.json":val["overrides"][0]["predicate"]["sgjourney:liquid_naquadah"]=threshold
            return val
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"read_json",changed):
            pack=Path(folder); threshold=0.07
            stage.stage(JAVA,ASSETS,pack)
            result=read(pack/"assets/sgjourney/items/vial.json")["model"]["cases"][0]["model"]
            self.assertEqual(result["entries"][0]["threshold"],threshold)
            threshold=0.2
            with self.assertRaisesRegex(ValueError,"threshold order"):stage.stage(JAVA,ASSETS,pack)
    
    def test_rebase_that_removes_owner_check_enables_entityless_previews(self):
        read = stage.source
        def changed(path):
            text = read(path)
            if path.name == "FluidPropertyFunction.java":
                return text.replace("entity != null && ", "")
            return text
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"source",changed):
            pack=Path(folder)
            report=stage.stage(JAVA,ASSETS,pack)
            self.assertFalse(report["requires_living_owner"])
            self.assertEqual(stage.read_json(pack/"assets/sgjourney/items/vial.json")["model"]["type"],"minecraft:range_dispatch")

    def test_runtime_fraction_is_generated_from_rebased_original_guard(self):
        read=stage.source
        def changed(path):
            text=read(path)
            if path.name=="FluidItem.java":text=text.replace("getFluidCapacity(stack) <= 0","getFluidCapacity(stack) < 3")
            return text
        with tempfile.TemporaryDirectory() as folder, patch.object(stage,"source",changed):
            pack=Path(folder)
            stage.stage(JAVA,ASSETS,pack)
            self.assertIn("if capacity<3",(pack/"src/fluid_models_generated.rs").read_text())
