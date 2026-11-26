import json
from pathlib import Path
import tempfile
import unittest
from PIL import Image
from stage_live_surface import registration,opposite
from test_stage_engraving import ROOT

JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"
ASSETS=JAVA.parents[3]/"resources/assets/sgjourney"

class LiveViews(unittest.TestCase):
    def test_native_setting_is_registered_with_source_metadata_and_samples_both_original_faces(self):
        with tempfile.TemporaryDirectory() as tmp:
            package=Path(tmp)
            (package/"src").mkdir()
            registration(JAVA,ASSETS,package)
            text=(package/"src/client_gate_settings_generated.rs").read_text()
            self.assertIn('"shiny_event_horizons","Shiny Event Horizons"',text)
            self.assertIn("true)",text)
            setting=next(row for row in text.splitlines() if "const MOVIE_MODEL:" in row)
            self.assertIn('"use_movie_stargate_model","Use Movie Stargate Model"',setting)
            self.assertTrue(setting.endswith(",false);"))

            for const,key in (("MOVIE_PRIMARY","movie_primary_chevron_opens"),("MOVIE_LOCKING","alternate_movie_chevron_locking")):
                row=next(line for line in text.splitlines() if f"const {const}:" in line)
                self.assertIn('"'+key+'"',row)
                self.assertTrue(row.endswith(",false);"))
            v=json.loads((ASSETS/"sgjourney/stargate_variant/pegasus/atlantis.json").read_text())
            code,choice=opposite(JAVA,ASSETS,v,package)
            self.assertIn("other_surface::VALUE",choice)
            self.assertTrue(any("UNSTABLE_CLOSE_FRONT" in line for line in code))
            rendered=next((package/"assets/sgjourney/textures").rglob("stable_front_0.png"))
            for side in ("front","back"):
                sheet=v["wormhole"]["event_horizon"][side]
                with Image.open(rendered.with_name(f"stable_{side}_0.png")) as actual, Image.open(ASSETS/sheet["texture"].split(":")[1]) as original:
                    xy=(actual.width//2,actual.height//2)
                    self.assertEqual(actual.getpixel(xy)[:3],original.convert("RGBA").getpixel(xy)[:3])
            v["shiny_wormhole"]=v["wormhole"]
            self.assertEqual(opposite(JAVA,ASSETS,v,package),([],"None"))

    def test_three_client_settings_bind_both_source_model_materials_and_all_stock_poses(self):
        from stage_gate_defaults import stock
        from stage_gate_models import gate_model
        from stage_rear_cases import stage
        with tempfile.TemporaryDirectory() as tmp:
            package=Path(tmp); (package/"src").mkdir()
            registration(JAVA,ASSETS,package)
            settings=(package/"src/client_gate_settings_generated.rs").read_text()
            for kind,default in (("MilkyWay",False),("Pegasus",True),("Andromeda",True)):
                line=next(row for row in settings.splitlines() if f"const {kind.upper()}:" in row)
                self.assertTrue(line.endswith(","+str(default).lower()+");"))
                original,other=[stock(JAVA,ASSETS,kind,opposite=v) for v in (False,True)]
                self.assertNotEqual(original["texture"],other["texture"])
                if kind=="MilkyWay":
                    self.assertNotEqual(original["stargate_model"]["raise_back_chevrons"],other["stargate_model"]["raise_back_chevrons"])
                    continue
                resource=package/"assets/sgjourney"
                name=kind.lower()+"_stargate"
                source=ASSETS/"blockstates"/(name+".json")
                models=gate_model(source,ASSETS,f"new {kind}StargateBlock(")[2]
                for rel,value in models.items():
                    path=resource/rel;path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_bytes(value if isinstance(value,bytes) else json.dumps(value).encode())
            stage(JAVA,ASSETS,package)
            result=(package/"src/rear_cases_generated.rs").read_text()
            stage(JAVA,ASSETS,package)
            self.assertEqual(result,(package/"src/rear_cases_generated.rs").read_text())
            self.assertEqual(result.count("_rear_option"),12)
            for kind in ("Pegasus","Andromeda"):
                base=kind.lower()+"_stargate"
                variants=json.loads((resource/"blockstates"/(base+".json")).read_text())["variants"]
                self.assertTrue(all(v["model"]=="sgjourney:block/"+base+"_client" for k,v in variants.items() if "skin=pegasus_atlantis" not in k))
                self.assertTrue(all("atlantis" in v["model"] for k,v in variants.items() if "skin=pegasus_atlantis" in k))
                for path in (resource/"models/block").glob(base+"*_rear_option.json"):
                    modified=json.loads(path.read_text())
                    original=json.loads(path.with_name(path.name.replace("_rear_option","")).read_text())
                    self.assertEqual(modified["model"],original["model"])
                    self.assertNotEqual(modified["textures"]["atlas"],original["textures"]["atlas"])
                    self.assertGreater((resource/modified["model"].split(":")[1]).read_bytes().count(b"\nf "),0)
