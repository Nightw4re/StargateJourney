import json
from pathlib import Path
import shutil
import tempfile
import unittest
from stage_gate_variants import catalog,stage
from stage_gate_models import gate_model
from stage_family_portal import generate
from test_stage_engraving import ROOT

JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"
ASSETS=JAVA.parents[3]/"resources/assets/sgjourney"

class Variants(unittest.TestCase):
    def test_server_registry_uses_original_client_names_and_changed_data(self):
        entries=catalog(JAVA)
        self.assertEqual({v[2] for v in entries.values()},{"milky_way","classic","pegasus"})
        self.assertEqual(entries["sgjourney:milky_way_sg-1"][1],"sgjourney:sg-1")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);java=root/"java/net/povstalec/sgjourney"
            for f in ["common/sgjourney/StargateVariant.java"]:
                dst=java/f;dst.parent.mkdir(parents=True);shutil.copyfile(JAVA/f,dst)
            src=JAVA.parents[3]/"resources/data/sgjourney/sgjourney/stargate_variant/classic_milky_way.json"
            dst=root/"resources/data/sgjourney/sgjourney/stargate_variant/new_classic.json"
            dst.parent.mkdir(parents=True);shutil.copyfile(src,dst)
            self.assertEqual(catalog(java)["sgjourney:new_classic"][:3],entries["sgjourney:classic_milky_way"][:3])
    def test_classic_material_selection_every_orientation_and_live_render_atlas(self):
        name="classic_milky_way";_,_,_,path=catalog(JAVA)["sgjourney:"+name]
        original=json.loads(path.read_text())
        _,states,output,_,defaults=gate_model(ASSETS/"blockstates/classic_stargate.json",ASSETS,"new ClassicStargateBlock(")
        self.assertEqual(defaults["default_state"]["skin"],"stock")
        self.assertEqual(states["skin"],{"stock",name})
        selected=output[Path("blockstates/classic_stargate.json")]["variants"]
        for k,model in selected.items():
            if not k.endswith("skin="+name):continue
            t=Path("models")/(model["model"].split(":")[1]+".json")
            desc=output[t];self.assertEqual(desc["textures"]["atlas"],original["texture"].replace("textures/","")[:-4])
            self.assertIn(Path(desc["model"].split(":")[1]),output)
            self.assertIn(k.replace("skin="+name,"skin=stock"),selected)
        with tempfile.TemporaryDirectory() as tmp:
            package=Path(tmp);(package/"src").mkdir();stage(JAVA,package)
            generate(JAVA,package,"Classic","sgjourney:classic_stargate",(name,path))
            native=(package/"src/classic_milky_way_portal_generated.rs").read_text()
            self.assertIn(original["rotation_sounds"]["rotation_sound"],native)
            self.assertIn('Some(super::FamilyGlyphs',native)
            self.assertIn("("+str(48<<16|49<<8|63)+",false,true)",native)
            self.assertTrue(any((package/"assets/sgjourney/textures/entity/stargate/classic/baked"/name/"glyph").rglob("*.png")))

    def test_atlantis_uses_subido_and_pegasus_even_on_another_planet(self):
        name="pegasus_atlantis";_,client,kind,path=catalog(JAVA)["sgjourney:"+name]
        self.assertEqual((client,kind),("sgjourney:atlantis","pegasus"))
        _,states,assets,_,_=gate_model(ASSETS/"blockstates/pegasus_stargate.json",ASSETS,"new PegasusStargateBlock(")
        self.assertEqual(states["skin"],{"stock",name})
        blockstates=assets[Path("blockstates/pegasus_stargate.json")]["variants"]
        for key,new in blockstates.items():
            if not key.endswith("skin="+name):continue
            old=blockstates[key.replace("skin="+name,"skin=stock")]
            def model(row):
                return assets[Path("models")/(row["model"].split(":")[1]+".json")]
            self.assertEqual(model(old)["model"],model(new)["model"])
            self.assertNotEqual(model(old)["textures"]["atlas"],model(new)["textures"]["atlas"])
        with tempfile.TemporaryDirectory() as tmp:
            package=Path(tmp);(package/"src").mkdir()
            generate(JAVA,package,"Pegasus","sgjourney:pegasus_stargate",(name,path))
            text=(package/"src/pegasus_atlantis_portal_generated.rs").read_text()
            self.assertIn('("sgjourney:subido",true),("sgjourney:galaxy_pegasus",true)',text)
            self.assertIn('pegasus_boot:Some(',text)
            glyphs=text.split("const GLYPHS:",1)[1].split("fn glyph_sprite",1)[0]
            self.assertEqual(glyphs.count("[["),37)
            self.assertIn("const GLYPH_STYLES:&[(u32,bool,bool);9]",text)

    def test_sg1_matches_stock_model_and_audio_with_fixed_original_glyphs(self):
        from stage_milky_variants import compile_profiles,stage as stage_milky
        stock=json.loads((ASSETS/"sgjourney/stargate_variant/milky_way/milky_way.json").read_text())
        ready,rest=compile_profiles(JAVA,stock)
        self.assertIn("sgjourney:milky_way_sg-1",ready)
        self.assertEqual(rest["sgjourney:milky_way_movie"]["chevron_flags"]["raise_back"],True)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);(p/"src").mkdir()
            out=p/"assets/sgjourney/textures/entity/stargate/milky_way/baked";out.mkdir(parents=True)
            report=stage_milky(JAVA,ASSETS,p,out,stock)
            self.assertIn("sgjourney/sgjourney/stargate_variant/milky_way_sg-1.json",report["converted_registry_sources"])
            code=(p/"src/milky_variants_generated.rs").read_text()
            self.assertIn('("sgjourney:tauri",true),("sgjourney:galaxy_milky_way",true)',code)
            self.assertEqual(code.count("fn glyph_sprite("),1)
            self.assertEqual(code.split("const GLYPHS:",1)[1].split("fn glyph_sprite",1)[0].count("[["),40)
            self.assertIn("sgjourney/sgjourney/stargate_variant/milky_way_promo.json",report["converted_registry_sources"])
            self.assertIn("static CHEVRONS:",code)
            self.assertIn("mesh:&MOVIE_FACES,locking:true",code)
            self.assertNotIn("primary_opens:",code)
            available=code.split("fn locking_mesh(",1)[1].split("_=>None",1)[0]
            default=code.split("fn movie(",1)[1].split("_=>None",1)[0]
            self.assertIn('"sgjourney:milky_way_sg-1"',available)
            self.assertNotIn('"sgjourney:milky_way_sg-1"',default)
            choices=code.split("pub(super) fn model_choice(",1)[1]
            self.assertIn('"#base"=>([None,None]',choices)
            self.assertIn('"#other"=>([None,None]',choices)
            self.assertIn('"sgjourney:milky_way_sg-1"=>([Some(false),Some(false)]',choices)
            self.assertIn('"sgjourney:milky_way_movie"=>([Some(true),Some(true)]',choices)
            self.assertTrue(any((out/"variant/settings").rglob("lit_*.png")))
            self.assertTrue(any((out/"variant/milky_way_sg-1").glob("base_*.png")))

            # The movie primary replaces the front mesh and keeps a separate lit material.
            def faces(i,lit):
                return code.split(f"const MESH_{i}_{lit}:",1)[1].split("];",1)[0].count('("sgjourney:')
            self.assertGreater(faces(4,0),faces(0,0))
            self.assertEqual(faces(4,0),faces(4,1))
            self.assertTrue(any((out/"variant/milky_way_promo").glob("lit_*.png")))
            self.assertTrue((out/"variant/milky_way_movie/other/strudel_front_159.png").is_file())

            film=out/"variant/milky_way_movie"
            self.assertIn("sgjourney/sgjourney/stargate_variant/milky_way_movie.json",report["converted_registry_sources"])
            self.assertFalse(report["deferred_variants"])
            self.assertIn('static VORTEX:',code)
            self.assertIn('"sgjourney:movie_wormhole_open"',code)
            self.assertEqual(len(list(film.glob("strudel_front_*.png"))),160)
            self.assertEqual(len(list(film.glob("strudel_back_*.png"))),160)
            self.assertEqual(len(list(film.glob("stable_front_*.png"))),32)
            self.assertTrue(any(film.glob("shell_faces_*.png")))
            from PIL import Image
            with Image.open(film/"strudel_front_0.png") as front,Image.open(film/"strudel_back_0.png") as back:
                self.assertEqual(front.size,back.size)
                self.assertGreater(front.getchannel("A").getextrema()[1],back.getchannel("A").getextrema()[1])
            from stage_film_vortex import geometry
            points,depths,thresholds,_,_,_,_=geometry(JAVA)
            self.assertEqual([len(layer) for layer in points],[36]*6)
            self.assertEqual(len(thresholds),len(points)-1)
            self.assertLess(depths[-1][-1][1],-1)

