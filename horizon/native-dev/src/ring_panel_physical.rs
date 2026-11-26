//! Server-side bridge between BlockPlaceContext and the live shape support query.
use std::cell::RefCell;
use mod_api::{BlockFace,BlockState,BlockUpdateFlags,Compound,EntityPlaceEvent,GameMode,HostSide,HostTransaction,
    InteractionResult,ItemPart,ItemStack,LevelHost,LevelRef,OnDestroyedByPlayerEvent,Registrar,ServerHost,
    StateForPlacementEvent,SupportType,Tag,UseOnEvent};
include!("ring_panel_physical_generated.rs");
include!("ring_panel_facing.rs");

struct Probe {
    dimension:String,
    clicked:Pos,
    face:Pos,
    point:[f64;3],
    adjacent:Option<Pos>,
    replace:[bool;4],
    extend:[bool;4],
}

thread_local! {static PROBE:RefCell<Option<Probe>> = const {RefCell::new(None)};}

fn support(host:&dyn ServerHost, level:LevelRef, position:Pos, facing:usize)->bool {
    let face=[BlockFace::North,BlockFace::South,BlockFace::West,BlockFace::East][facing];
    offset(position,STEPS[facing^1]).and_then(|back|level.block_face_sturdy(host,back,face,SupportType::Full))==Some(true)
}

struct ProbeItem;
pub(super) fn register(r:&mut dyn Registrar, id:&str){
    if id == ID {let key=r.item_key(id);r.item_part(key,ProbeItem);}
}

#[mod_api::horizon_part]
impl ItemPart for ProbeItem {
    fn use_on(&self,side:HostSide<'_>,e:&mut UseOnEvent<'_>)->Option<InteractionResult> {
        let HostSide::Server(host)=side else{return None};
        PROBE.with(|p|p.take());
        let level=host.player(e.player)?.level(host)?;
        let adjacent=offset(e.pos,e.face);
        let probe=Probe{dimension:level.dimension_id().into(),clicked:e.pos,face:e.face,point:e.hit.point,
            adjacent,replace:std::array::from_fn(|i|support(host,level,e.pos,i)),
            extend:std::array::from_fn(|i|adjacent.is_some_and(|p|support(host,level,p,i)))};
        PROBE.with(|p|p.replace(Some(probe)));
        None // Keep vanilla placement, inventory charge, ownership, collision checks and sound.
    }
}

pub(crate) fn clear(){PROBE.with(|p|p.take());}

pub(super) fn placement(host:&dyn LevelHost,e:&StateForPlacementEvent<'_>)->Option<Option<BlockState>> {
    if host.state_block(e.state)!=Some(ID) {return None}
    let probe=PROBE.with(|p|p.take())?;
    let c=e.context;
    let clicked=[c.hit_pos.x,c.hit_pos.y,c.hit_pos.z];
    let pos=[c.pos.x,c.pos.y,c.pos.z];
    let face=match c.face {
        mod_api::Direction::Down=>[0,-1,0], mod_api::Direction::Up=>[0,1,0],
        mod_api::Direction::North=>[0,0,-1], mod_api::Direction::South=>[0,0,1],
        mod_api::Direction::West=>[-1,0,0], mod_api::Direction::East=>[1,0,0],
    };
    if clicked!=probe.clicked || c.hit!=probe.point || face!=probe.face || e.dimension.key().id()!=probe.dimension {
        return None
    }
    let supported=if c.replace_clicked && pos==clicked {probe.replace}
        else if !c.replace_clicked && Some(pos)==probe.adjacent {probe.extend}
        else {return None};
    Some(select(c.yaw,probe.face,c.replace_clicked,supported)
        .and_then(|facing|host.state_with_property(e.state,"facing",facing)))
}

pub(crate) fn permits(host:&dyn ServerHost,e:&EntityPlaceEvent)->bool{
    let Some(s)=host.block_state_string(e.state) else{return true};
    if s.split('[').next()!=Some(ID){return true}
    let facing=crate::milky_way::property(&s,"facing").and_then(|f|FACES.iter().position(|name|*name==f));
    let level=e.placer.and_then(|entity|entity.level(host)).or_else(||host.level(host.dimension()));
    level.zip(facing).is_some_and(|(level,face)|support(host,level,[e.pos.x,e.pos.y,e.pos.z],face))
}

pub(super) fn harvest(host:&mut dyn ServerHost,e:&OnDestroyedByPlayerEvent<'_>)->Option<bool>{
    if host.block_state_string(e.state)?.split('[').next()!=Some(ID){return None}
    fn perform(host:&mut dyn ServerHost,e:&OnDestroyedByPlayerEvent<'_>)->Option<()> {
        let player=host.player(e.player)?;
        let level=player.level(host)?;
        let drop=player.game_mode(host)?!=GameMode::Creative;
        let air=host.block_state_id("minecraft:air")?;
        let stack=if drop{
            let mut data=host.block_entity(level,e.pos)?.data(host)?;
            data.insert("id".into(),Tag::String(ID.into()));
            let mut stack=ItemStack::new(host.item_key(&mod_api::Identifier::parse(ID).ok()?)?,1)?;
            stack.apply_components(&Compound::from([("minecraft:block_entity_data".into(),Tag::Compound(data))])).ok()?;
            Some(stack)
        }else{None};
        let flags=BlockUpdateFlags::NEIGHBORS|BlockUpdateFlags::CLIENTS|BlockUpdateFlags::SKIP_BLOCK_ENTITY_SIDE_EFFECTS;
        host.transaction(|host,_|{
            // The SDK queues the item join until commit. A rejected block write aborts that join.
            if let Some(stack)=stack {
                let [x,y,z]=std::array::from_fn(|i|f64::from(e.pos[i])+DROP_OFFSET[i]);
                if level.spawn_item(host,x,y,z,stack,10).ok().flatten().is_none(){return Err(())}
            }
            if !matches!(level.set_block(host,e.pos,air,flags),Ok(true)){return Err(())}
            Ok(())
        }).ok()
    }
    Some(perform(host,e).is_some())
}
