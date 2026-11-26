"""Typecheck ore hooks and execute generated ore reaction bounds without the game."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from test_stage_explosive_ores import stage_data,BLOCKS
from stage_explosive_ores import stage_explosive_ores,explosion_drop_rules
from test_stage_engraving import H,SDK,COMPILER

class OreReactions(unittest.TestCase):
    def test_java_rebase_changes_probability_grade_and_fuse(self):
        registry=stage_data.registrations(BLOCKS.parent/"init/BlockInit.java",r"=\s*(?:register\w+|BLOCKS\.register)")
        from stage_ore_reactions import emit
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);(p/"src").mkdir();java=p/"common/blocks";java.mkdir(parents=True)
            (java.parent/"init").mkdir()
            shutil.copy(BLOCKS.parent/"init/BlockInit.java",java.parent/"init/BlockInit.java")
            for name in ["ExplosiveBlock","NaquadahOreBlock","NaquadriaOreBlock"]:
                shutil.copy(BLOCKS/(name+".java"),java)
            ore=java/"NaquadriaOreBlock.java"
            original=ore.read_text()
            ore.write_text(original.replace("1F / 128F","1F / 256F").replace("3 * excitement / 4","2 * excitement / 3"))
            parent=java/"ExplosiveBlock.java"
            parent.write_text(parent.read_text().replace("nextInt(1, 4)","nextInt(2, 6)"))
            emit(p,registry,java,{"sgjourney:naquadah_ore","sgjourney:nether_naquadria_ore"})
            converted=(p/"src/ore_reactions_generated.rs").read_text()
            self.assertIn("SPREAD:f32=0.00390625",converted)
            self.assertIn("2*radius/3",converted)
            self.assertIn("(i32,i32)=(2,6)",converted)
            ore.write_text(original.replace("nextFloat() < SPREAD_CHANCE","nextFloat() > SPREAD_CHANCE"))
            with self.assertRaisesRegex(ValueError,"Java ore behavior changed"):
                emit(p,registry,java,{"sgjourney:naquadah_ore"})
            ore.write_text(original.replace("Blocks.AIR.defaultBlockState()", "Blocks.STONE.defaultBlockState()"))
            with self.assertRaisesRegex(ValueError,"Naquadria spreads before removal"):
                emit(p,registry,java,{"sgjourney:naquadah_ore"})

    def test_ore_rules_and_installed_callbacks(self):
        registry=stage_data.registrations(BLOCKS.parent/"init/BlockInit.java",r"=\s*(?:register\w+|BLOCKS\.register)")
        selected=set(explosion_drop_rules(registry,BLOCKS))
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);src=p/"src";src.mkdir()
            defs=p/"data/sgjourney/horizon/block"
            defs.mkdir(parents=True)
            for id in selected:(defs/(id.split(":")[1]+".json")).write_text('{"properties":{"hardness":3}}')
            stage_explosive_ores(p,registry,BLOCKS,selected)
            for id in selected:
                props=json.loads((defs/(id.split(":")[1]+".json")).read_text())["properties"]
                self.assertEqual(bool(props.get("random_ticks")),("naquadria" in id))
                self.assertEqual(props["hardness"],3)
                if "naquadria" in id:
                    self.assertEqual(props["random_ticks"],{"property":"excitement","values":[str(i) for i in range(1,16)]})
            shutil.copy(H/"native-dev/src/ore_spread.rs",src/"ore_spread.rs")
            if shutil.which("rustc"):
                entry=src/"run.rs"
                entry.write_text("""
#[derive(Copy,Clone,PartialEq,Debug)]enum Kind{Inert,Radiating,Convertible(&'static str)}
include!("ore_reactions_generated.rs");
type Pos=[i32;3];mod ore_spread;
struct Rolls{n:usize}
impl ore_spread::Draws for Rolls{
    fn roll(&mut self)->f32{self.n+=1;0.}
    fn between(&mut self,min:i32,max:i32)->Option<i32>{assert!(max>min);Some(min)}
}
#[test]fn radius_scan_and_target_mutations_are_source_ordered(){
    let mut rng=Rolls{n:0};
    let mut result=(Vec::new(), Vec::new());
    assert!(ore_spread::spread(&mut rng,[0,0,0],2,&mut result, |(seen, applied),p|{
        seen.push(p);
        let source=match p{
            [-2,-2,-2]=>"sgjourney:nether_naquadah_ore[unstable=true]",
            [-1,-2,-2] if applied.len()==1=>"sgjourney:naquadria_ore[excitement=14,unstable=false]",
            [3,3,3]=>"sgjourney:deepslate_naquadria_ore[excitement=5,unstable=false]",
            _=>return None,
        };
        Some((p,source.into()))
    }, |(_,applied),rng,change|{
        applied.push(change);
        ore_spread::Draws::roll(rng); // a neighbor update uses the same random stream
        true
    }));
    let (seen,out)=result;
    assert_eq!(rng.n,219);assert_eq!(seen.len(),215);assert!(!seen.contains(&[0,0,0]));
    assert_eq!(out.len(),3);
    assert_eq!(out[0].2,ore_spread::Action::Set("sgjourney:nether_naquadria_ore[excitement=1,unstable=true]".into()));
    assert_eq!(out[1].2,ore_spread::Action::Arm);
    assert_eq!(out[2].2,ore_spread::Action::Set("sgjourney:deepslate_naquadria_ore[excitement=6,unstable=false]".into()));
}
#[test] fn all_base_variants_preserve_dimension_and_radius(){
    for p in ["","nether_","deepslate_"]{
        let find=|s:&str|TYPES.iter().find(|r|r.0==format!("sgjourney:{p}{s}_ore")).unwrap();
        assert_eq!(find("naquadria").1,Kind::Radiating);
        assert_eq!(find("naquadah").2,4.0);
        assert_eq!(find("naquadah").1,Kind::Convertible(find("naquadria").0));
    }
    assert_eq!(TYPES.len(),9);
}
#[test]fn zero_does_not_release_and_positive_states_decay(){
    assert_eq!(FUSE,(1,4));assert_eq!(EXPLOSION_SPREAD,16);
    for e in 1..=MAX_EXCITEMENT{
        assert_eq!(decay(e),(e+1,e-1));assert!(release_chance(e)>0.);
        assert!(conversion_min(e+1)<e+1);
    }
    assert_eq!(release_chance(15),1.0);
}
""")
                exe=p/("ore.exe" if os.name=="nt" else "ore")
                built=subprocess.run(["rustc","--test","-Awarnings",entry,"-o",exe],cwd=p,capture_output=True,text=True,timeout=40)
                self.assertEqual(built.returncode,0,built.stderr)
                subprocess.run([exe],check=True,cwd=p,capture_output=True,timeout=10)
            if not(SDK and COMPILER.is_file()):return
            for file in ["explosive_ores.rs","ore_reactions.rs"]:shutil.copy(H/"native-dev/src"/file,src/file)
            from stage_protected_explosions import stage as protected_stage
            protected_stage(BLOCKS.parent.parent,p)
            for file in ["protected_explosions.rs","protected_inventory.rs","common_config.rs"]:
                shutil.copy(H/"native-dev/src"/file,src/file)
            job=src/"lib.rs";job.write_text("""mod explosive_ores;
mod protected_explosions;
mod common_config;
mod ring_route {pub fn migrate_slots(_: &mut dyn mod_api::ServerHost,_:mod_api::BlockEntityRef,_:&mod_api::Compound,_:u32)->Result<(),()>{Ok(())}}
mod milky_way {pub mod iris {pub fn protection_owner(
    _: &dyn mod_api::ServerHost, _: mod_api::LevelRef, _: [i32;3], _: &str
)->Option<[i32;3]>{None}}}""")
            args=[COMPILER,"--edition=2024","--crate-type=lib","--emit=metadata","-Awarnings","--out-dir",p]
            for d in [SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]:args+=["-L","dependency="+str(d)]
            args+=["--extern",f"mod_api={SDK/'runtime/deps/mod_api.dll'}",job]
            r=subprocess.run(args,capture_output=True,text=True,cwd=p,timeout=40)
            self.assertEqual(r.returncode,0,r.stderr)
