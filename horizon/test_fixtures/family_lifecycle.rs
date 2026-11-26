//! The game supplies the grid, notification, loot and player APIs. The port supplies the logic in the includes.
use std::collections::{BTreeMap,BTreeSet};
use std::sync::{LazyLock,Mutex,OnceLock};

type Pos=[i32;3];
type BlockState=&'static str;
const AIR:&str="minecraft:air";
const WATER:&str="minecraft:water";

mod gate_assembly;
mod gate_frame;
mod gate_break_protection;
mod mining_host;
mod milky_way {
    pub(crate) use super::property;
    pub(crate) type Pos=super::Pos;
    pub(crate) mod families{pub(crate) use crate::family::{mining_base,mining_owner};}
}
use gate_frame::Facing;
include!("shared.rs");

mod mod_api {
    use super::*;
    pub struct Text;
    impl Text{pub fn translate(_:&str,_:Vec<()>)->Self{Self}}
    pub type ItemKey=&'static str;
    #[derive(Clone,Debug,PartialEq)]
    pub enum Tag{String(String),Compound(Compound)}
    #[derive(Clone,Debug,Default,PartialEq)]
    pub struct Compound(BTreeMap<String,Tag>);
    impl Compound{
        pub fn new()->Self{Self::default()}
        pub fn get(&self,k:&String)->Option<&Tag>{self.0.get(k)}
        pub fn insert(&mut self,k:String,v:Tag){self.0.insert(k,v);}
        pub fn is_empty(&self)->bool{self.0.is_empty()}
    }
    impl<const N:usize> From<[(String,Tag);N]> for Compound{
        fn from(rows:[(String,Tag);N])->Self{Self(BTreeMap::from(rows))}
    }
    pub struct Stack{pub id:ItemKey,pub data:Option<Compound>}
    impl Stack{pub fn item(&self)->ItemKey{self.id}pub fn apply_components(&mut self,data:&Compound)->bool{self.data=Some(data.clone());true}}
    pub struct Drop{pub stack:Stack,pub position:[f64;3],pub age:i32}
    pub struct BlockDropsEvent<'a>{
        pub state:BlockState,pub pos:XYZ,pub dimension:LevelRef,pub drops:&'a mut [Drop],pub block_entity:Option<Entity>,
    }
}
use mod_api::{Drop,Compound,Tag,Stack};
#[derive(Clone,Copy)]struct Entity;
impl Entity{
    fn level(self,_:&dyn ServerHost)->Option<LevelRef>{Some(LevelRef)}
    fn uuid(self,_:&dyn ServerHost)->Option<u128>{None}
    fn data(&self,h:&dyn ServerHost)->Option<Compound>{h.snapshot().clone()}}
struct Player;
enum GameMode{Survival,Adventure}
impl Player{
    fn tell(&self,_:&mut dyn ServerHost,_:mod_api::Text)->Result<(),()>{Ok(())}
    fn acting_player(&self)->Option<Self>{Some(Player)}
    fn game_mode(&self,_:&dyn ServerHost)->Option<GameMode>{Some(GameMode::Survival)}
    fn level(&self,_:&dyn ServerHost)->Option<LevelRef>{Some(LevelRef)}
}
enum Flow{Continue,Cancel}
struct EntityPlaceEvent{pos:XYZ,state:BlockState,placer:Option<Entity>}
struct BlockChangedEvent{old:BlockState,new:BlockState,pos:XYZ,dimension:LevelRef}
mod dhd {
    pub mod gate_policy{
        use std::sync::atomic::{AtomicBool,Ordering};
        include!("mining_rules.rs");
        pub(crate) use connected_gate_unbreakable as unbreakable;
        static SERVER_BREAK:AtomicBool=AtomicBool::new(false);
        static CLIENT_BREAK:AtomicBool=AtomicBool::new(false);
        pub fn allow_break(client:bool)->bool{(if client{&CLIENT_BREAK}else{&SERVER_BREAK}).load(Ordering::Relaxed)}
        pub fn configure(client:bool,value:bool){
            SERVER_BREAK.store(if client{!value}else{value},Ordering::Relaxed);
            CLIENT_BREAK.store(if client{value}else{!value},Ordering::Relaxed);
        }
        static REDSTONE:AtomicBool=AtomicBool::new(true);
        pub fn redstone()->bool{REDSTONE.load(Ordering::Relaxed)}
        pub fn enable(value:bool){REDSTONE.store(value,Ordering::Relaxed);}
    }
}
mod milky_way_generated{pub const GATE_NO_SPACE:&str="space";}
mod gate_registry{
    use super::*;
    #[derive(Default)]pub struct GateRegistry(pub std::cell::Cell<usize>);
    impl GateRegistry{
        pub fn observe_family(&self,_:&mut dyn ServerHost,_:LevelRef,_:Pos){self.0.set(self.0.get()+1);}
        pub fn forget(&self,_:&str,_:Pos){}
    }
}
struct PlayerDestroyedBlockEvent{state:BlockState,pos:Pos}
struct XYZ{x:i32,y:i32,z:i32}
impl From<Pos> for XYZ{fn from([x,y,z]:Pos)->Self{Self{x,y,z}}}

trait LevelHost{
    fn state_string(&self,s:BlockState)->Option<String>{Some(s.to_owned())}
    fn state_block(&self,s:BlockState)->Option<&'static str>{Some(s.split('[').next()?)}
    fn block_entity_data(&self,_:Entity)->Option<Compound>;
}
trait ServerHost:LevelHost{
    fn block_state_id(&self,s:&str)->Option<BlockState>{Some(Box::leak(s.to_owned().into_boxed_str()))}
    fn block_state_string(&self,s:BlockState)->Option<String>{Some(s.to_string())}
    fn player(&self,_:u128)->Option<Player>{None}
    fn dimension(&self)->&'static str{LevelRef.id()}
    fn level(&self,_:&str)->Option<LevelRef>{Some(LevelRef)}
    fn players(&self)->Player{Player}
    fn block_entity(&self,_:LevelRef,_:Pos)->Option<Entity>{Some(Entity)}
    fn read(&self,p:Pos)->BlockState;
    fn set(&mut self,p:Pos,s:BlockState)->bool;
    fn drop_item(&mut self,p:Pos);
    fn snapshot(&self)->&Option<Compound>;
}
#[derive(Clone,Copy)]struct LevelRef;
struct Fluid{fluid:FluidId}
struct FluidId(&'static str);
impl FluidId{fn id(self,_:&dyn ServerHost)->&'static str{self.0}}
impl LevelRef{
    fn in_place(self,_:&dyn ServerHost)->bool{true}
    fn key(self)->Self{self}
    fn id(self)->&'static str{"test:dimension"}
    fn dimension_id(self)->&'static str{self.id()}
    fn block_state(self,h:&dyn ServerHost,p:Pos)->Option<BlockState>{Some(h.read(p))}
    fn is_loaded(self,_:&dyn ServerHost,_:Pos)->bool{true}
    fn set_block(self,h:&mut dyn ServerHost,p:Pos,s:BlockState,_:())->Result<bool,()>{Ok(h.set(p,s))}
    fn fluid_state(self,h:&dyn ServerHost,p:Pos)->Option<Fluid>{Some(Fluid{fluid:FluidId(h.read(p))})}
    fn destroy_block(self,h:&mut dyn ServerHost,p:Pos,drop:bool,_:Option<()>,_:bool)->Result<Option<Vec<Stack>>,()>{
        assert!(drop);
        h.drop_item(p);
        Ok(h.set(p,AIR).then(Vec::new))
    }
}
fn flags(){}
fn replaceable(h:&dyn ServerHost,_:LevelRef,p:Pos)->Option<BlockState>{
    let s=h.read(p);
    matches!(s,AIR|WATER).then_some(s)
}
mod iris { include!("corners.rs"); }
const RING:&str="sgjourney:milky_way_ring";
const BASE:&str="sgjourney:milky_way_stargate";
include!("mw_layout.rs");
use family as families;
mod manual {
    use super::*;
    pub fn forget(_:&str,_:Pos){}
    struct NeighborChangedEvent{pos:XYZ,state:BlockState,dimension:LevelRef}
    trait LevelTicksHost{
        fn state_string(&self,state:BlockState)->Option<String>{Some(state.to_string())}
        fn has_neighbor_signal(&self,pos:Pos)->bool;
        fn best_neighbor_signal(&self,pos:Pos)->i32;
    }
    trait BlockPart{fn neighbor_changed(&self,h:&mut dyn LevelTicksHost,e:&mut NeighborChangedEvent);}
    struct Signals{pos:Pos,strength:i32}
    impl LevelTicksHost for Signals{
        fn has_neighbor_signal(&self,p:Pos)->bool{p==self.pos && self.strength>0}
        fn best_neighbor_signal(&self,p:Pos)->i32{if p==self.pos{self.strength}else{0}}
    }
    include!("input.rs");
    pub fn check(base:Pos,f:Facing){
        let supported=source::PROFILES.iter().filter(|p|p.base!=BASE).collect::<Vec<_>>();
        assert_eq!(supported.len(),2);
        for profile in supported{
            assert!(matches!(profile.base,"sgjourney:classic_stargate"|"sgjourney:universe_stargate"));
            for &(plain,shielded,x,y) in iris::CORNERS{
                let p=f.at(base,x,y);
                for part in [plain,shielded]{
                    let cell=Box::leak(format!("{}[facing={},orientation={},stargate_part={}]",profile.ring,f.name(),f.orientation(),part).into_boxed_str());
                    let mut e=NeighborChangedEvent{pos:p.into(),state:cell,dimension:LevelRef};
                    let mut input=Signals{pos:p,strength:15};
                    crate::dhd::gate_policy::enable(false);
                    Input(profile).neighbor_changed(&mut input,&mut e);
                    assert!(QUEUE.lock().unwrap().values().all(Vec::is_empty));
                    crate::dhd::gate_policy::enable(true);
                    let mut latch=SignalSet::default();
                    for strength in [15,0]{
                        input.strength=strength;
                        Input(profile).neighbor_changed(&mut input,&mut e);
                        let sample=QUEUE.lock().unwrap().get_mut(LevelRef.id()).and_then(|v|v.pop()).expect("gate corner must sample the signal");
                        assert_eq!((sample.base,sample.cell,sample.part.as_str(),sample.strength),(base,p,part,strength));
                        assert_eq!(latch.update(sample.part,strength),if strength==0{(15,0)}else{(0,15)});
                    }
                }
            }
        }
    }
}

struct Host{
    cells:BTreeMap<Pos,BlockState>,fail_once:Option<Pos>,saved:Option<Compound>,drops:Vec<Drop>,
}
impl LevelHost for Host{fn block_entity_data(&self,_:Entity)->Option<Compound>{self.saved.clone()}}
impl ServerHost for Host{
    fn read(&self,p:Pos)->BlockState{self.cells.get(&p).copied().unwrap_or(AIR)}
    fn set(&mut self,p:Pos,s:BlockState)->bool{
        if self.fail_once==Some(p){self.fail_once=None;return false}
        if s==AIR{self.cells.remove(&p);}else{self.cells.insert(p,s);}
        true
    }
    fn snapshot(&self)->&Option<Compound>{&self.saved}
    fn drop_item(&mut self,p:Pos){
        let s=self.read(p);
        let id=self.state_block(s).unwrap();
        let mut rows=[Drop{stack:Stack{id,data:None},position:[0.;3],age:0}];
        family::drops(self,&mut mod_api::BlockDropsEvent{
            state:s,pos:p.into(),dimension:LevelRef,drops:&mut rows,block_entity:Some(Entity),
        });
        self.drops.extend(rows);
    }
}
mod family{
    use super::*;
    include!("family.rs");
    pub fn check(){
        assert_eq!(FAMILIES.len(),5);
        mining_host::check(BASE,RING);
        for spec in FAMILIES { mining_host::check(spec.base,spec.ring); }
        assert!(ITEMS.set(FAMILIES.iter().map(|s|(s.base,s.base)).collect()).is_ok());
        for (index,spec) in FAMILIES.iter().enumerate(){
            let family=FamilyId(index);
            for (pitch,break_base) in [(0.,true),(90.,false),(-90.,false)]{
                let f=Facing::placement(90.,pitch);
                let base=[-1,48,16];
                let mut h=Host{cells:BTreeMap::new(),fail_once:None,saved:None,drops:vec![]};
                let before=h.block_state_id(&format!("{}[assembled=false,connected=false,facing={},orientation={},waterlogged=false]",
                    spec.base,f.name(),f.orientation())).unwrap();
                h.set(base,before);
                let (_,dx,dy)=spec.parts[0];
                let wet=f.at(base,dx,dy);
                let (_,dx,dy)=spec.parts[spec.parts.len()/2];
                let middle=f.at(base,dx,dy);
                h.set(wet,WATER);
                h.set(middle,"minecraft:stone");
                let mut place=EntityPlaceEvent{pos:base.into(),state:before,placer:None};
                let registry=gate_registry::GateRegistry::default();
                assert!(matches!(preflight(&mut h,&mut place),Flow::Cancel));
                assert!(PLACES.lock().unwrap().is_empty());
                h.set(middle,AIR);
                let original=h.cells.clone();
                let assembled=base_flag(&h,before,"assembled",true).unwrap();
                for fail in [true,false]{
                    let cells=plan(&h,LevelRef,base,family,f).unwrap();
                    assert_eq!(cells.len(),if spec.base=="sgjourney:tollan_stargate"{21}else{23});
                    h.fail_once=fail.then_some(middle);
                    assert!(matches!(preflight(&mut h,&mut place),Flow::Continue));
                    tick(&mut h,LevelRef,&registry);
                    if fail{assert_eq!(h.cells,original);assert_eq!(registry.0.get(),0)}
                    else{assert_eq!(registry.0.get(),1)}
                }
                assert_eq!(h.read(base),assembled);
                for &(part,x,y) in spec.parts{
                    let p=f.at(base,x,y);
                    assert!(owner(h.read(p),p)==Some((base,f,family)));
                    assert_eq!(property(h.read(p),"stargate_part"),Some(part));
                }
                let saved_key=spec.fields.first().expect("gate has persistent fields").to_string();
                h.saved=Some(Compound::from([(saved_key.clone(),Tag::String("retained".into())),
                    ("irrelevant".into(),Tag::String("discarded".into()))]));
                let destroyed=if break_base{base}else{middle};
                let old=h.read(destroyed);
                if break_base{h.drop_item(base);h.set(base,AIR);}else{
                    let state=h.read(middle);
                    harvested(&mut h,&mut PlayerDestroyedBlockEvent{state,pos:middle});
                    h.set(middle,AIR);
                }
                changed(&h,&BlockChangedEvent{old,new:AIR,pos:destroyed.into(),dimension:LevelRef},&registry);
                // A write denied mid-cleanup is retried by the real cleanup queue.
                let (_,dx,dy)=spec.parts[spec.parts.len()-1];
                h.fail_once=Some(f.at(base,dx,dy));
                tick(&mut h,LevelRef,&registry);
                assert_eq!(CLEANUP.lock().unwrap().len(),1);
                tick(&mut h,LevelRef,&registry);
                assert!(CLEANUP.lock().unwrap().is_empty());
                assert_eq!(h.cells,BTreeMap::from([(wet,WATER)]));
                assert_eq!(h.drops.len(),1);
                let d=&h.drops[0];
                assert_eq!(d.stack.id,spec.base);
                assert_eq!(d.position,destroyed.map(|x|f64::from(x)+0.5));
                assert_eq!(d.age,i32::from(i16::MIN));
                let Some(Tag::Compound(data))=d.stack.data.as_ref().unwrap().get(&"minecraft:block_entity_data".into())else{panic!("missing saved data")};
                assert_eq!(data.get(&saved_key),Some(&Tag::String("retained".into())));
                assert_eq!(data.get(&"id".into()),Some(&Tag::String(spec.base.into())));
                assert!(data.get(&"irrelevant".into()).is_none());
                assert!(HARVEST.lock().unwrap().is_empty());
            }
        }
    }
}
fn main(){family::check();manual::check([-1,48,16],Facing::placement(90.,90.));}

