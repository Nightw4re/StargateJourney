import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_gate_models import family_ring_water_rules
from stage_mesh import source

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
JAVA = ROOT / "src/main/java/net/povstalec/sgjourney/common/blocks/stargate"


class FamilyRingWaterTests(unittest.TestCase):
    def test_upstream_changes_reach_generated_placement_and_restoration(self):
        base = source(JAVA / "AbstractStargateBaseBlock.java")
        ring = source(JAVA / "AbstractStargateBlock.java")
        changed = family_ring_water_rules(base.replace("Fluids.WATER", "Fluids.LAVA"),
                                          ring.replace("Blocks.WATER", "Blocks.LAVA"))
        self.assertIn('RING_FLUID:&str="minecraft:lava"', changed)
        self.assertIn('WET_REPLACEMENT:&str="minecraft:lava"', changed)
        self.assertIn('DRY_REPLACEMENT:&str="minecraft:air"', changed)
        with self.assertRaisesRegex(ValueError, "fluid conditions"):
            family_ring_water_rules(base.replace("level.getFluidState(part.getRingPos", "level.getFluidState(otherPos", 1), ring)

    def test_milky_way_companion_schema_and_classic_upgrade_dry_default(self):
        import json
        import runpy
        definitions=runpy.run_path(str(HERE / "stage-milky-way.py"))["definitions"]
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)
            blocks=stage/"data/sgjourney/horizon/block"
            blocks.mkdir(parents=True)
            (blocks/"milky_way_stargate.json").write_text('{"properties":{}}')
            definitions(stage,[("base",0,0),("left",-1,0)],{},{},"false")
            ring=json.loads((blocks/"milky_way_ring.json").read_text())
            gate=json.loads((blocks/"milky_way_stargate.json").read_text())
            self.assertEqual(gate["state_properties"]["waterlogged"],{"type":"boolean"})
            self.assertEqual(gate["default_state"]["waterlogged"],"false")
            self.assertEqual(ring["state_properties"]["waterlogged"],{"type":"boolean"})
            self.assertEqual(ring["default_state"]["waterlogged"],"false")
        # ClassicStargateBlock.upgradeStargate places a default ring without sampling local fluid.
        replacement=(HERE/"native-dev/src/classic_upgrade.rs").read_text()
        self.assertIn("super::companion_state(host,direction,part,false)",replacement)

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_actual_plan_reads_each_replaceable_cell_and_rollback_restores_original_values(self):
        family = (HERE / "native-dev/src/gate_families.rs").read_text()
        plan = family[family.index("fn plan("):family.index("pub(crate) fn preflight(")]
        rules = family_ring_water_rules(source(JAVA / "AbstractStargateBaseBlock.java"),
                                        source(JAVA / "AbstractStargateBlock.java"))
        assembly = (HERE / "native-dev/src/gate_assembly.rs").read_text()
        harness = '''
use std::collections::BTreeMap;
mod original {RULES}
mod assembly {ASSEMBLY}
type Pos=[i32;3];type BlockState=u8;
struct Spec{ring:&'static str,parts:&'static[(&'static str,i32,i32)]}
struct FamilyId;
impl FamilyId{fn spec(&self)->Spec{Spec{ring:"test:ring",parts:&[("left",0,0),("top",1,0),("right",2,0)]}}}
#[derive(Clone,Copy)]struct Facing;
impl Facing{fn at(self,_:Pos,x:i32,y:i32)->Pos{[x,y,0]}fn name(self)->&'static str{"west"}fn orientation(self)->&'static str{"regular"}}
type LevelRef=u8;
struct FluidId(&'static str);
impl FluidId{fn id(&self,_:&dyn ServerHost)->String{self.0.to_owned()}}
struct Fluid{fluid:FluidId}
trait Level {fn fluid_state(self,h:&dyn ServerHost,p:Pos)->Option<Fluid>;}
impl Level for u8{fn fluid_state(self,h:&dyn ServerHost,p:Pos)->Option<Fluid>{h.fluid(p).map(|s|Fluid{fluid:FluidId(s)})}}
trait ServerHost{fn block_state_id(&self,s:&str)->Option<u8>;fn fluid(&self,p:Pos)->Option<&'static str>;}
struct Host{missing:bool}
impl ServerHost for Host{
fn block_state_id(&self,s:&str)->Option<u8>{Some(if s.contains("waterlogged=true"){9}else{8})}
fn fluid(&self,p:Pos)->Option<&'static str>{match p[0]{0=>Some("minecraft:water"),1=>Some("minecraft:flowing_water"),2 if !self.missing=>Some("minecraft:lava"),_=>None}}
}
fn replaceable(_:&dyn ServerHost,_:LevelRef,p:Pos)->Option<u8>{Some(p[0] as u8+1)}
PLAN
struct World(BTreeMap<Pos,u8>);
impl assembly::World for World{type State=u8;fn read(&self,p:Pos)->Option<u8>{self.0.get(&p).copied()}
fn set(&mut self,p:Pos,s:u8)->bool{if p==[2,0,0] && s==8{return false}self.0.insert(p,s);true}
fn restore_failed(&self,_:Pos){panic!("rollback refused")}}
fn main(){
 let cells=plan(&Host{missing:false},0,[0;3],FamilyId,Facing).unwrap();
 assert_eq!(cells,vec![([0,0,0],1,9),([1,0,0],2,8),([2,0,0],3,8)]);
 assert!(plan(&Host{missing:true},0,[0;3],FamilyId,Facing).is_none());
 let before=BTreeMap::from([([0,0,0],1),([1,0,0],2),([2,0,0],3),([3,0,0],4)]);
 let mut w=World(before.clone());assert!(assembly::apply(&mut w,cells,([3,0,0],4,5)).is_none());assert_eq!(w.0,before);
}
'''
        with tempfile.TemporaryDirectory() as temp:
            main = Path(temp) / "check.rs"
            main.write_text(harness.replace("RULES", rules).replace("PLAN", plan).replace("ASSEMBLY", assembly))
            exe = Path(temp) / "check.exe"
            subprocess.run(["rustc","--edition=2024","-Awarnings",str(main),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True)


    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_milky_way_actual_plan_remove_and_neighbor_changes(self):
        main = (HERE / "native-dev/src/milky_way.rs").read_text()
        functions = (main[main.index("fn planned_parts("):main.index("pub(crate) fn preflight(")]
                     + main[main.index("fn companion_state("):main.index("pub(crate) fn rubbing_base(")]
                     + main[main.index("fn remove(host:"):main.index("struct Renderer {")])
        props = main[main.index("pub(crate) fn property"):main.index("fn cells(")]
        rules = family_ring_water_rules(source(JAVA / "AbstractStargateBaseBlock.java"),
                                        source(JAVA / "AbstractStargateBlock.java"))
        assembly = (HERE / "native-dev/src/gate_assembly.rs").read_text()
        harness = r'''
use std::cell::RefCell;
mod families{RULES}
mod assembly{ASSEMBLY}
mod iris{pub fn unshielded(name:&str)->&str{name.trim_start_matches("shielded_")}}
mod recovery{pub fn keep_base(_:&(String,[i32;3]))->bool{false}pub fn finished(_:&(String,[i32;3])){}}
type Pos=[i32;3];type BlockState=u8;
const BASE:&str="test:base";const RING:&str="test:ring";
#[derive(Clone,Copy,PartialEq)]struct Facing;
impl Facing{fn from_state(s:&str)->Option<Self>{s.contains("facing=west").then_some(Self)}fn name(self)->&'static str{"west"}fn orientation(self)->&'static str{"regular"}}
fn cells(_:Pos,_:Facing)->impl Iterator<Item=(&'static str,Pos)>{(0..4).map(|x|("left",[x,0,0]))}
struct FluidId(&'static str);
impl FluidId{fn id(&self,_:&dyn ServerHost)->String{self.0.into()}}
struct Fluid{fluid:FluidId}
struct Host{states:RefCell<[u8;5]>,unread:bool}
trait ServerHost{fn block_state_id(&self,s:&str)->Option<u8>;fn block_state_string(&self,id:u8)->Option<String>;fn cell(&self,p:Pos)->u8;fn write(&self,p:Pos,id:u8);fn missing(&self)->bool;}
impl ServerHost for Host{
 fn block_state_id(&self,s:&str)->Option<u8>{match s{"minecraft:water"=>Some(1),"minecraft:air"=>Some(0),s if s.starts_with(RING)=>Some(if s.contains("waterlogged=true"){8}else{7}),_=>None}}
 fn block_state_string(&self,id:u8)->Option<String>{Some(match id{7=>"test:ring[facing=west,stargate_part=left,waterlogged=false]",8=>"test:ring[facing=west,stargate_part=shielded_left,waterlogged=true]",_=>"minecraft:stone"}.into())}
 fn cell(&self,p:Pos)->u8{self.states.borrow()[p[0] as usize]}
 fn write(&self,p:Pos,id:u8){self.states.borrow_mut()[p[0] as usize]=id}
 fn missing(&self)->bool{self.unread}
}
#[derive(Clone,Copy)]struct LevelRef;
impl LevelRef{
fn dimension_id(self)->&'static str{"world"}
fn block_state(self,h:&dyn ServerHost,p:Pos)->Option<u8>{Some(h.cell(p))}
fn set_block(self,h:&mut dyn ServerHost,p:Pos,id:u8,_:())->Result<bool,()>{h.write(p,id);Ok(true)}
fn fluid_state(self,h:&dyn ServerHost,p:Pos)->Option<Fluid>{if h.missing()&&p[0]==2{return None}Some(Fluid{fluid:FluidId(match h.cell(p){1=>"minecraft:water",2=>"minecraft:flowing_water",3=>"minecraft:lava",_=>"minecraft:empty"})})}
}
fn base_state(_:&dyn ServerHost,_:LevelRef,_:Pos)->Option<(BlockState,Facing,bool)>{None}
fn base_flag(_:&dyn ServerHost,s:BlockState,_:&str,_:bool)->Option<BlockState>{Some(s)}
fn replaceable(h:&dyn ServerHost,_:LevelRef,p:Pos)->Option<u8>{Some(h.cell(p))}
fn flags(){}
PROPS
FUNCTIONS
struct World<'a>(&'a Host);
impl assembly::World for World<'_>{type State=u8;fn read(&self,p:Pos)->Option<u8>{Some(self.0.cell(p))}
fn set(&mut self,p:Pos,v:u8)->bool{if p[0]==3{return false}self.0.write(p,v);true}fn restore_failed(&self,_:Pos){panic!()}}
fn main(){
 let mut h=Host{states:RefCell::new([1,2,3,0,42]),unread:false};
 let cells=planned_parts(&h,LevelRef,[4,0,0],Facing).unwrap();
 assert_eq!(cells.iter().map(|c|c.2).collect::<Vec<_>>(),vec![8,7,7,7]);
 assert!(assembly::apply(&mut World(&h),cells,([4,0,0],42,11)).is_none());
 assert_eq!(*h.states.borrow(),[1,2,3,0,42]);
 h.unread=true;assert!(planned_parts(&h,LevelRef,[4,0,0],Facing).is_none());
 h.states.replace([8,7,20,7,42]);assert!(remove(&mut h,LevelRef,[4,0,0],Facing));
 assert_eq!(*h.states.borrow(),[1,0,20,0,42]);
}
'''
        with tempfile.TemporaryDirectory() as temp:
            src = Path(temp) / "check.rs"
            src.write_text(harness.replace("RULES",rules).replace("ASSEMBLY",assembly).replace("FUNCTIONS",functions).replace("PROPS",props))
            exe = Path(temp) / "check.exe"
            subprocess.run(["rustc","--edition=2024","-Awarnings",str(src),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True)



    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_actual_base_placement_and_open_close_preserve_water_and_variant(self):
        main=(HERE/"native-dev/src/milky_way.rs").read_text()
        setter=main[main.index("fn base_flag("):main.index("fn assemble(")]
        prop=main[main.index("pub(crate) fn property"):main.index("fn facing(")]
        placement=main[main.index("    fn state_for_placement("):main.index("\n}\n\nstruct Placer;")]
        base=source(JAVA/"AbstractStargateBaseBlock.java")
        block=source(JAVA/"AbstractStargateBlock.java")
        self.assertIn('BASE_FLUID:&str="minecraft:water"',family_ring_water_rules(base,block))
        self.assertIn('BASE_FLUID:&str="minecraft:ice"',
                      family_ring_water_rules(base.replace("fluidstate.getType() == Fluids.WATER","fluidstate.getType() == Fluids.ICE"),block))
        harness=r'''
use std::cell::RefCell;
type BlockState=usize;
PROP
SETTER
struct Host(RefCell<Vec<String>>);
trait ServerHost {fn block_state_id(&self,s:&str)->Option<usize>;fn block_state_string(&self,i:usize)->Option<String>;}
impl ServerHost for Host{fn block_state_string(&self,i:usize)->Option<String>{self.0.borrow().get(i).cloned()}
fn block_state_id(&self,s:&str)->Option<usize>{let mut states=self.0.borrow_mut();if let Some(i)=states.iter().position(|v|v==s){Some(i)}else{states.push(s.to_owned());Some(states.len()-1)}}}
trait LevelHost{fn state_with_property(&self,s:usize,k:&str,v:&str)->Option<usize>;}
impl LevelHost for Host{fn state_with_property(&self,s:usize,k:&str,v:&str)->Option<usize>{
let t=self.block_state_string(s)?;let prev=property(&t,k)?;self.block_state_id(&t.replace(&format!("{k}={prev}"),&format!("{k}={v}")))
}}
struct Fluid{fluid:u8}struct Context{yaw:f32,pitch:f32}
struct StateForPlacementEvent<'a>{state:usize,fluid:Fluid,context:&'a Context}
struct Facing;impl Facing{fn placement(_:f32,_:f32)->Self{Self}fn name(&self)->&str{"west"}fn orientation(&self)->&str{"upward"}}
struct Base(u8);impl Base{PLACEMENT}
fn main(){let h=Host(RefCell::new(Vec::new()));
let base=h.block_state_id("sgjourney:base[facing=north,orientation=regular,assembled=false,connected=false,waterlogged=false,skin=ancient]").unwrap();
let context=Context{yaw:1.,pitch:0.};
for (fluid,expected) in [(1,"true"),(2,"false"),(3,"false")]{
let mut e=StateForPlacementEvent{state:base,fluid:Fluid{fluid},context:&context};
let placed=Base(1).state_for_placement(&h,&mut e).unwrap().unwrap();
let mut s=placed;for (key,value) in [("assembled",true),("connected",true),("connected",false),("assembled",false)]{
s=base_flag(&h,s,key,value).unwrap();let t=h.block_state_string(s).unwrap();
assert_eq!(property(&t,"waterlogged"),Some(expected));assert_eq!(property(&t,"skin"),Some("ancient"));
assert_eq!(property(&t,"facing"),Some("west"));assert_eq!(property(&t,"orientation"),Some("upward"));
}
assert_eq!(s,placed);
}
}
'''
        with tempfile.TemporaryDirectory() as temp:
            src=Path(temp)/"base.rs"
            src.write_text(harness.replace("PLACEMENT",placement).replace("PROP",prop).replace("SETTER",setter))
            exe=Path(temp)/"base.exe"
            subprocess.run(["rustc","--edition=2024","-Awarnings",str(src),"-o",str(exe)],check=True)
            subprocess.run([str(exe)],check=True)


