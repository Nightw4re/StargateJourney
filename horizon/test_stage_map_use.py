"""Execute the production map dispatch with a small host and the generated Java rules."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_mesh import body, source
from stage_treasure_maps import use_rules

HERE = Path(__file__).resolve().parent
JAVA = HERE.parent/"src/main/java/net/povstalec/sgjourney/common/items/SchrodingersMapItem.java"


class MapUse(unittest.TestCase):
    def test_unknown_order_of_world_and_search_checks_is_rejected(self):
        original = source(JAVA)
        with self.assertRaisesRegex(ValueError, "source order"):
            use_rules(original.replace("ItemStack newMapStack = tryCreateMapItem(", "ItemStack newMapStack = otherMapSearch("))

    @unittest.skipUnless(shutil.which("rustc"), "requires standalone rustc")
    def test_dimension_before_target_and_consumption_by_actual_ability(self):
        rust = (HERE/"native-dev/src/treasure_maps.rs").read_text(encoding="utf8")
        start = rust.index("{",rust.index("fn use_item("))
        dispatch = body(rust,start)[0]
        self.assertIn("let infinite = player.has_infinite_materials(host)?",rust)
        rules = use_rules(source(JAVA))
        revised = use_rules(source(JAVA).replace("if(!player.getAbilities().instabuild)", "if(player.getAbilities().instabuild)"))
        harness = """
        const TARGET_STRUCTURE:&str="target"; const DIMENSION:&str="dimension"; const WRONG_DIMENSION:()=();
        #[derive(PartialEq,Debug)]enum InteractionResult{Success,Pass,SuccessServer}
        struct Host {world:Option<&'static str>, warnings:Vec<String>, opens:usize}
        enum HostSide<'a>{Client,Server(&'a mut Host)}
        struct Event<'a>{player:(), stack:&'a (Option<&'a str>,Option<&'a str>)}
        #[derive(Copy,Clone)]struct Player; struct Text; struct Level;
        impl Text{fn literal(t:String)->String{t}}
        fn failure(_:(),mut args:Vec<String>)->String{args.pop().unwrap()}
        impl Host{fn player(&self,_:())->Option<Player>{Some(Player)}}
        impl Player{fn entity(self)->Self{self} fn level(self,_:&Host)->Option<Level>{Some(Level)}
            fn action_bar(self,h:&mut Host,s:String){h.warnings.push(s)}}
        impl Level{fn dimension(self)->Self{self} fn id(self,h:&Host)->Option<String>{h.world.map(str::to_owned)}}
        fn string(s:&(Option<&str>,Option<&str>),key:&str)->Option<String>{
            (if key==DIMENSION{s.0}else{s.1}).map(str::to_owned)
        }
        fn open(h:&mut Host,_:&Event,_:&str)->Option<InteractionResult>{h.opens+=1;Some(InteractionResult::SuccessServer)}
        """
        tests = """
        #[test]fn concrete_dispatch(){
            let mut h=Host{world:Some("world"),warnings:vec![],opens:0};
            for target in [None,Some("temple")] {
                let mut e=Event{player:(),stack:&(Some("elsewhere"),target)};
                assert_eq!(run(HostSide::Client,&mut e),Some(InteractionResult::Success));
                assert_eq!(run(HostSide::Server(&mut h),&mut e),Some(InteractionResult::Pass));
            }
            assert_eq!(h.warnings,["elsewhere","elsewhere"]);assert_eq!(h.opens,0);
            let mut e=Event{player:(),stack:&(Some("world"),None)};
            assert_eq!(run(HostSide::Server(&mut h),&mut e),None);
            let mut e=Event{player:(),stack:&(None,Some("temple"))};
            assert_eq!(run(HostSide::Server(&mut h),&mut e),Some(InteractionResult::SuccessServer));
            assert_eq!(h.opens,1);
        }
        #[test]fn java_ability_predicate(){
            assert_eq!((consume_count(false), consume_count(true)),(1,0));
            assert_eq!((rebase::consume_count(false), rebase::consume_count(true)),(0,1));
        }
        """
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/("map-tests.exe" if os.name=="nt" else "map-tests")
            f=Path(d)/"main.rs"
            f.write_text(harness+rules+"mod rebase{"+revised+"}fn run(side:HostSide,event:&mut Event)->Option<InteractionResult>{"+dispatch+"}"+tests,encoding="utf8")
            subprocess.run(["rustc","--edition=2024","--test","-Awarnings",f,"-o",exe],check=True)
            subprocess.run([exe],check=True)

    @unittest.skipUnless(shutil.which("rustc"), "requires standalone rustc")
    def test_failed_search_and_real_delivery_branches(self):
        from stage_mesh import source
        import re
        upstream = source(JAVA)
        cooldown = int(re.search(r"addCooldown\(this, (\d+)\)",upstream)[1])
        rust = (HERE/"native-dev/src/treasure_maps.rs").read_text(encoding="utf8")
        function = body(rust,rust.index("{",rust.index("fn open(")))[0]
        tail = function[function.index("if result.len()"): ]
        fixture = (HERE/"test_fixtures/map_delivery.rs").read_text(encoding="utf8")
        harness = use_rules(upstream)+f"const COOLDOWN:i32={cooldown};\n"+fixture.replace("PRODUCTION_DELIVERY",tail)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            f = root/"map.rs"
            exe = root/("map-tests.exe" if os.name=="nt" else "map-tests")
            f.write_text(harness,encoding="utf8")
            subprocess.run(["rustc","--edition=2024","--test","-Awarnings",f,"-o",exe],check=True)
            subprocess.run([exe],check=True)
