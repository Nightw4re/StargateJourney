//! A Universe chevron is a thin, waterloggable, support-mounted redstone lamp.
use mod_api::*;
use std::collections::BTreeMap;
use std::sync::{LazyLock,Mutex,OnceLock};
include!("universe_chevron_generated.rs");
type Pos=[i32;3];
struct Chevron;
static WATER:OnceLock<FluidKey>=OnceLock::new();
#[derive(Default)]
struct Work{neighbors:bool,check:bool}
static WORK:LazyLock<Mutex<BTreeMap<(String,Pos),Work>>>=LazyLock::new(Default::default);

pub(crate) fn register(r:&mut dyn Registrar){
    let _=WATER.set(r.fluid_key("minecraft:water"));
    for &id in IDS{let k=r.block_key(id);r.block_part(k,Chevron);}
}
fn face_name(d:Direction)->&'static str{match d{
    Direction::Up=>"up",Direction::Down=>"down",Direction::North=>"north",Direction::South=>"south",Direction::West=>"west",Direction::East=>"east"
}}
fn orientation(face:Direction,yaw:f32)->String{
    let top=if matches!(face,Direction::Up|Direction::Down){
        ["north","east","south","west"][((yaw/90.+0.5).floor() as i32).rem_euclid(4) as usize]
    }else{"up"};
    format!("{}_{top}",face_name(face))
}
fn support_face(state:&str)->Option<Direction>{
    let name=crate::milky_way::property(state,"orientation")?;
    let (_,face)=SUPPORT.iter().find(|(value,_)|*value==name)?;
    Direction::ALL.into_iter().find(|&d|face_name(d)==*face)
}
fn pos(p:BlockPos)->Pos{[p.x,p.y,p.z]}
fn step(p:Pos,d:Direction)->Option<Pos>{
    let n=d.normal();Some([p[0].checked_add(n[0])?,p[1].checked_add(n[1])?,p[2].checked_add(n[2])?])
}
fn supported(h:&dyn ServerHost,l:LevelRef,p:Pos,state:&str)->Option<bool>{
    let d=support_face(state)?;
    let side=match d{Direction::Up=>BlockFace::Up,Direction::Down=>BlockFace::Down,Direction::North=>BlockFace::North,
        Direction::South=>BlockFace::South,Direction::West=>BlockFace::West,Direction::East=>BlockFace::East};
    l.block_face_sturdy(h,step(p,d.opposite())?,side,SupportType::Full)
}
fn rotate_dir(d:&str,rotation:StructureRotation)->&str{
    let faces=["north","east","south","west"];
    let Some(i)=faces.iter().position(|&s|s==d)else{return d};
    let n=match rotation{StructureRotation::None=>0,StructureRotation::Clockwise90=>1,
        StructureRotation::Clockwise180=>2,StructureRotation::Counterclockwise90=>3,_=>return d};
    faces[(i+n)%4]
}
#[mod_api::horizon_part]
impl BlockPart for Chevron{
    fn state_for_placement(&self,h:&dyn LevelHost,e:&mut StateForPlacementEvent<'_>)->Option<Option<BlockState>>{
        let initial=h.state_with_property(e.state,"lit","false")?;
        let placed=h.state_with_property(initial,"orientation",&orientation(e.context.face,e.context.yaw))?;
        let wet=Some(&e.fluid.fluid)==WATER.get();
        Some(h.state_with_property(placed,"waterlogged",if wet{"true"}else{"false"}))
    }
    fn rotate(&self,h:&dyn WorldgenHost,e:&mut RotateEvent<'_>){
        // WorldgenHost can set a property but cannot read one. Match the input state against
        // each orientation, preserving lit and waterlogged bits in the queried state.
        for &(name,_) in SUPPORT{
            if h.state_with_property(e.state,"orientation",name)!=Some(e.state){continue}
            let Some((front,top))=name.split_once('_')else{return};
            let target=format!("{}_{}",rotate_dir(front,e.rotation),rotate_dir(top,e.rotation));
            if let Some(s)=h.state_with_property(e.state,"orientation",&target){*e.rotated=s;}
            return
        }
    }
    fn update_shape(&self,h:&mut dyn LevelTicksHost,e:&mut UpdateShapeEvent)->Option<BlockState>{
        let p=pos(e.pos);
        if h.state_with_property(e.state,"waterlogged","true")==Some(e.state){
            // The pinned engine's water tick delay is five (its LevelRef::fluid_tick_delay fixture).
            h.schedule_fluid_tick(p,"minecraft:water",5);
        }
        let own=h.state_string(e.state)?;
        if support_face(&own).map(Direction::opposite)==Some(e.direction){
            WORK.lock().unwrap().entry((e.dimension.key().id().into(),p)).or_default().check=true;
        }
        None
    }
}
pub(crate) fn permits(h:&dyn ServerHost,e:&EntityPlaceEvent)->bool{
    let Some(state)=h.block_state_string(e.state)else{return true};
    if !IDS.contains(&state.split('[').next().unwrap_or("")){return true}
    e.placer.and_then(|p|p.level(h)).or_else(||h.level(h.dimension()))
        .and_then(|l|supported(h,l,pos(e.pos),&state)).unwrap_or(false)
}
pub(crate) fn changed(h:&dyn LevelHost,e:&BlockChangedEvent){
    let Some(id)=h.state_block(e.new)else{return};
    if IDS.contains(&id)&&h.state_block(e.old)!=Some(id){
        WORK.lock().unwrap().entry((e.dimension.key().id().into(),pos(e.pos))).or_default().neighbors=true;
    }
}
pub(crate) fn unload(dimension:&str){WORK.lock().unwrap().retain(|(d,_),_|d!=dimension);}
pub(crate) fn tick(h:&mut dyn ServerHost,l:LevelRef){
    let dim=l.dimension_id();
    let actions={
        let mut work=WORK.lock().unwrap();
        let keys=work.keys().filter(|(d,_)|d==dim).cloned().collect::<Vec<_>>();
        keys.into_iter().filter_map(|key|work.remove(&key).map(|w|(key.1,w))).collect::<Vec<_>>()
    };
    for (pos,w) in actions{
        let Some(state)=l.block_state(h,pos)else{continue};
        let Some(tag)=h.block_state_string(state)else{continue};
        if !IDS.contains(&tag.split('[').next().unwrap_or("")){continue}
        if w.check && supported(h,l,pos,&tag)==Some(false){
            let _=l.destroy_block(h,pos,true,None,false);continue
        }
        if w.neighbors{
            for side in Direction::ALL{
                if let Some(target)=step(pos,side){let _=l.update_neighbors(h,target,state,NeighbourUpdate::Neighbours);}
            }
        }
    }
}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn four_wall_orientations_and_both_planes_match_the_original(){
        for d in [Direction::North,Direction::South,Direction::East,Direction::West]{
            assert_eq!(orientation(d,90.),format!("{}_up",face_name(d)));
        }
        for d in [Direction::Up,Direction::Down]{
            for (yaw,top) in [(0.,"north"),(90.,"east"),(180.,"south"),(-90.,"west")]{
                let o=orientation(d,yaw);assert_eq!(o,format!("{}_{top}",face_name(d)));
                assert_eq!(SUPPORT.iter().find(|(key,_)|*key==o).unwrap().1,face_name(d));
            }
        }
    }
    #[test]fn rotations_turn_the_entire_front_and_top_frame(){
        for &(o,_) in SUPPORT{
            let (a,b)=o.split_once('_').unwrap();
            let rot=|a|rotate_dir(a,StructureRotation::Clockwise90);
            let turned=format!("{}_{}",rot(a),rot(b));
            assert!(SUPPORT.iter().any(|(name,_)|*name==turned));
            assert_eq!(rot(rot(rot(rot(a)))),a);
        }
    }
}

