//! Persist and tick the pair together. Both endpoints can be reconstructed
//! after saving, including an unloaded destination that returns later.
use std::sync::Mutex;

use mod_api::{BlockUpdateFlags, Compound, EntityRef, HostBlockStates, HostTransaction, LevelRef, ServerHost, Tag};

use crate::milky_way::{property, Pos};
use crate::transport_rings_generated as rings;
use crate::transporter_rules::TransporterRules as Rules;

const PEER: &str = "sgjourney:ring_peer";
const PEER_DIMENSION: &str = "sgjourney:ring_peer_dimension";
const OWNER: &str = "sgjourney:ring_initiator";
const CLOCK: &str = "sgjourney:ring_tick";
static TICKS: Mutex<Vec<(LevelRef, Pos, bool)>> = Mutex::new(Vec::new());

#[derive(Clone, Copy)]
struct Endpoint {
    pos: Pos,
    space: i32,
    height: i32,
    offset: i32,
}

fn endpoint(pos: Pos, space: i32) -> Endpoint {
    let height = Rules::ring_transport_height(space);
    Endpoint { pos, space, height, offset: Rules::time_until_ring_transport(height, rings::WAIT_TICKS) }
}

fn idle_endpoint(host: &dyn ServerHost, level: LevelRef, pos: Pos, target: bool) -> Result<Endpoint, crate::ring_route::history::Failure> {
    use crate::ring_route::history;
    let state = level.block_state(host, pos).and_then(|state| host.block_state_string(state))
        .ok_or("Transport rings unavailable.")?;
    let block = state.split('[').next().unwrap_or("");
    if !rings::VARIANTS.iter().any(|variant| variant.0 == block) {
        return Err("Transport rings unavailable.".into());
    }
    if property(&state,"activated")!=Some("false") || host.block_entity(level,pos).and_then(|entity|entity.data(host)).is_some_and(|data|has_session(&data)){
        return Err(if target { history::Failure::feedback("Transport rings busy.", history::TARGET_BUSY) } else { "Transport rings busy.".into() });
    }
    clearance(host,level,pos,target,&state)
}
fn clearance(host:&dyn ServerHost,level:LevelRef,pos:Pos,target:bool,state:&str)->Result<Endpoint,crate::ring_route::history::Failure>{
    use crate::ring_route::history;
    let down = property(state, "facing") == Some("down");
    let sign = if down { -1 } else { 1 };
    let (first, last, offset, predicates) = if down { rings::BELOW } else { rings::ABOVE };
    for distance in first..=last {
        let clear = predicates.iter().all(|&(delta, replaceable)| {
            let at = [pos[0], pos[1] + sign * (distance + delta), pos[2]];
            level.block_state(host, at).and_then(|state| host.block_states().replaceable(state)) == Some(replaceable)
        });
        if clear {
            return Ok(endpoint(pos, sign * distance + offset));
        }
    }
    Err(history::Failure::feedback("The transport rings are obstructed.", if target { history::TARGET_BLOCKED } else { history::SOURCE_BLOCKED }))
}

pub(crate) fn source_obstructed(host:&dyn ServerHost,level:LevelRef,pos:Pos)->bool{
    let Some(state)=level.block_state(host,pos).and_then(|s|host.block_state_string(s))else{return false};
    clearance(host,level,pos,false,&state).is_err_and(|e|e.has_feedback(crate::ring_route::history::SOURCE_BLOCKED))
}

#[path="ring_block_pair.rs"] mod block_pair;

#[derive(Clone,Copy)]
struct StateChange{
    level:LevelRef, pos:Pos, entity:mod_api::BlockEntityRef,
    before:mod_api::BlockState, after:mod_api::BlockState,
}
impl StateChange{
    fn plan(host:&dyn ServerHost,level:LevelRef,pos:Pos,active:bool)->Result<Self,()>{
        let before=level.block_state(host,pos).ok_or(())?;
        let state=host.block_state_string(before).ok_or(())?;
        let entity=host.block_entity(level,pos).ok_or(())?;
        let (id,_)=state.split_once('[').ok_or(())?;
        if !rings::VARIANTS.iter().any(|v|v.0==id){return Err(())}
        let after=match (property(&state,"activated"),active){
            (Some("false"),true)=>host.block_state_id(&state.replace("activated=false","activated=true")).ok_or(())?,
            (Some("true"),false)=>host.block_state_id(&state.replace("activated=true","activated=false")).ok_or(())?,
            (Some("true"),true)|(Some("false"),false)=>before,
            _=>return Err(()),
        };
        Ok(Self{level,pos,entity,before,after})
    }
    fn write(self,host:&mut dyn ServerHost,undo:bool)->Result<bool,()>{
        let (expected,new)=if undo{(self.after,self.before)}else{(self.before,self.after)};
        if host.block_entity(self.level,self.pos)!=Some(self.entity) || self.level.block_state(host,self.pos)!=Some(expected){return Err(())}
        if expected==new{return Ok(false)}
        matches!(self.level.set_block(host,self.pos,new,BlockUpdateFlags::CLIENTS),Ok(true)).then_some(true).ok_or(())
    }
}
fn write_pair(host:&mut dyn ServerHost,endpoints:[(LevelRef,Pos);2],active:bool)->Result<(),()>{
    let [(a,p),(b,q)]=endpoints;
    let writes=[StateChange::plan(host,a,p,active)?,StateChange::plan(host,b,q,active)?];
    block_pair::apply(writes,|change,undo|change.write(host,undo)).map_err(|failure|{
        if failure==block_pair::Failure::CouldNotRestore{
            eprintln!("Stargate Journey could not restore the original transporter state at {} {p:?}",a.dimension_id());
        }
    })
}

fn merge(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, changes: Compound) -> Result<(), ()> {
    let entity = host.block_entity(level, pos).ok_or(())?;
    // Unchanged endpoint progress is legitimate while the taller peer catches
    // up. The API also returns false for refused writes; distinguish those.
    let existing = entity.data(host).ok_or(())?;
    if changes.iter().all(|(key, value)| existing.get(key) == Some(value)) {
        return Ok(());
    }
    matches!(entity.merge_data(host, changes), Ok(true)).then_some(()).ok_or(())
}

pub(crate) struct Prepared {
    from: (LevelRef, Endpoint),
    to: (LevelRef, Endpoint),
}

pub(crate) fn prepare(host: &dyn ServerHost, level: LevelRef, from: Pos, destination: LevelRef, to: Pos) -> Result<Prepared, crate::ring_route::history::Failure> {
    use crate::ring_route::history;
    if level == destination && from == to { return Err(history::Failure::feedback("Select a different transporter.",history::SELF)); }
    let a = idle_endpoint(host,level,from,false)?;
    let b = idle_endpoint(host,destination,to,true)?;
    Ok(Prepared { from:(level,a), to:(destination,b) })
}

impl Prepared {
    pub(crate) fn start(self, host: &mut dyn ServerHost) -> Result<(), crate::ring_route::history::Failure> {
    let (level,a) = self.from;
    let (destination,b) = self.to;
    let result: Result<(), ()> = host.transaction(|host, _| {
        for (here, world, peer, peer_world, owner) in [(a,level,b.pos,destination,true), (b,destination,a.pos,level,false)] {
            merge(host, world, here.pos, Compound::from([
                (PEER_DIMENSION.into(), Tag::String(peer_world.dimension_id().into())),
                (PEER.into(), Tag::IntArray(peer.to_vec())),
                (OWNER.into(), Tag::Byte(i8::from(owner))),
                (CLOCK.into(), Tag::Int(0)),
                (rings::EMPTY_SPACE.into(), Tag::Int(here.space)),
                (rings::TRANSPORT_HEIGHT.into(), Tag::Int(here.height)),
                (rings::PROGRESS.into(), Tag::Int(-1)),
            ]))?;
        }
        write_pair(host,[(level,a.pos),(destination,b.pos)],true)
    });
    result.map_err(|_| "Could not activate both transporters.".into())
    }
}

pub(crate) fn enqueue(level: LevelRef, pos: Pos, restore:bool) {
    TICKS.lock().unwrap_or_else(|e| e.into_inner()).push((level, pos,restore));
}

pub(crate) fn clear() {
    TICKS.lock().unwrap_or_else(|e| e.into_inner()).clear();
}

// Reconcile an interrupted visual write from the saved, transaction-journaled session.
pub(crate) fn has_session(data:&Compound)->bool{
    matches!(data.get(&PEER.into()),Some(Tag::IntArray(pos)) if pos.len()==3)
        && matches!(data.get(&CLOCK.into()),Some(Tag::Int(tick)) if *tick>=0)
}

fn read(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<(Endpoint, Pos, String, bool, i32)> {
    let state = level.block_state(host, pos).and_then(|state| host.block_state_string(state))?;
    let id=state.split_once('[')?.0;
    if !rings::VARIANTS.iter().any(|variant|variant.0==id){return None}
    let data = host.block_entity(level, pos)?.data(host)?;
    let Tag::IntArray(peer) = data.get(&PEER.into())? else { return None };
    let Tag::Int(space) = data.get(&rings::EMPTY_SPACE.into())? else { return None };
    if *space == 0 || space.unsigned_abs() > rings::ABOVE.1.max(rings::BELOW.1) as u32 { return None; }
    let Tag::Int(clock) = data.get(&CLOCK.into())? else { return None };
    let peer_dimension = match data.get(&PEER_DIMENSION.into()) {
        None => level.dimension_id().to_owned(), // existing same-world saves
        Some(Tag::String(value)) => value.to_string_lossy().to_string(),
        _ => return None,
    };
    Some((endpoint(pos, *space), peer.as_slice().try_into().ok()?, peer_dimension,
          matches!(data.get(&OWNER.into()), Some(Tag::Byte(1))), *clock))
}

fn reset_data(host: &mut dyn ServerHost, level: LevelRef, pos: Pos) -> Result<(), ()> {
    merge(host, level, pos, Compound::from([
        (PEER.into(), Tag::IntArray(vec![])), (CLOCK.into(), Tag::Int(-1)),
        (OWNER.into(), Tag::Byte(0)), (rings::EMPTY_SPACE.into(), Tag::Int(0)),
        (rings::TRANSPORT_HEIGHT.into(), Tag::Int(0)), (rings::PROGRESS.into(), Tag::Int(-1)),
    ]))
}

fn reset(host:&mut dyn ServerHost,level:LevelRef,pos:Pos)->Result<(),()>{
    host.transaction(|host,_|{
        let change=StateChange::plan(host,level,pos,false)?;
        reset_data(host,level,pos)?;
        change.write(host,false).map(|_|())
    })
}
fn reset_pair(host:&mut dyn ServerHost,endpoints:[(LevelRef,Pos);2])->Result<(),()>{
    for (world,pos) in endpoints{reset_data(host,world,pos)?;}
    write_pair(host,endpoints,false)
}

fn travelers(host: &dyn ServerHost, level: LevelRef, end: Endpoint) -> Option<Vec<(EntityRef, [f64; 3])>> {
    let [x, y, z] = end.pos.map(f64::from);
    let origin = [x, y + f64::from(end.space), z];
    let bounds: [f64; 6] = std::array::from_fn(|i| origin[i % 3] + f64::from(rings::TRAVEL_BOUNDS[i]));
    let entities = level.entities_in(host, [bounds[0], bounds[1], bounds[2]], [bounds[3], bounds[4], bounds[5]])?;
    Some(entities.into_iter().filter_map(|entity| {
        let kind = entity.kind(host)?.id(host);
        if entity.is_passenger(host) != Some(false) || host.entity_type_in_tag(&kind, rings::EXCLUDED) { return None; }
        let pos = entity.position(host)?;
        let relative = std::array::from_fn(|i| pos[i] - origin[i] - 0.5);
        let radius = rings::INNER_RADIUS;
        Rules::within_transport_radius(relative[0] / radius, relative[2] / radius, radius).then_some((entity, relative))
    }).collect())
}

#[path = "ring_exchange.rs"]
mod exchange;

fn swap(host: &mut dyn ServerHost, level: LevelRef, a: Endpoint, destination: LevelRef, b: Endpoint, awards:&crate::travel_advancements::TravelAdvancements) {
    // The destination snapshot predates the first move. SDK handles can become stale
    // after a dimensional change and must never be fetched again for the return trip.
    let (Some(first), Some(second)) = (travelers(host, level, a), travelers(host, destination, b)) else {
        eprintln!("Stargate Journey: could not read both ring traveler volumes");
        return;
    };
    let failures = exchange::visit(first, second, (b,destination), (a,level), |entity, relative, (end,world)| {
        let mut position = std::array::from_fn(|i| f64::from(end.pos[i]) + 0.5 + relative[i]);
        position[1] += f64::from(end.space);
        let from=if world==destination {level}else{destination};
        let group=crate::transit_entities::group(host,entity);
        let motion=entity.velocity(host);
        awards.move_group(host,entity,&group,from,world,position,None,motion,true)
    });
    if failures > 0 {
        eprintln!("Stargate Journey: Horizon declined {failures} ring traveler moves");
    }
}

pub(crate) fn tick(host: &mut dyn ServerHost, level: LevelRef, awards:&crate::travel_advancements::TravelAdvancements) {
    crate::ring_route::charge_platforms(host, level);
    crate::transporter::panel::tick_post(host, level);
    let mut list = Vec::new();
    TICKS.lock().unwrap_or_else(|e| e.into_inner()).retain(|&(queued, pos,restore)| {
        if queued == level { list.push((pos,restore)); false } else { true }
    });
    for (pos,restore) in list {
        let Some((a, peer, dimension, owner, clock)) = read(host, level, pos) else {
            let _ = reset(host, level, pos);
            continue;
        };
        if restore && StateChange::plan(host,level,pos,true).and_then(|change|change.write(host,false)).is_err(){
            continue;
        }
        let Some(destination) = host.level(&dimension) else {continue};
        if !destination.is_loaded(host, peer) { continue }
        let valid = read(host, destination, peer).filter(|(_, other, other_dim, peer_owner, _)|
            *other == pos && other_dim == level.dimension_id() && owner != *peer_owner);
        let Some((b, _, _, _, _)) = valid else {
            let _ = reset(host, level, pos);
            continue;
        };
        if !owner { continue }
        let start = Rules::transport_start(a.offset, b.offset);
        if clock < 0 || Rules::should_finish(clock, start) {
            let _: Result<(), ()> = host.transaction(|host, _| {
                reset_pair(host,[(level,a.pos),(destination,b.pos)])
            });
            continue;
        }
        let result: Result<(), ()> = host.transaction(|host, _| {
            for (end, world, initiator) in [(a,level,true),(b,destination,false)] {
                let progress = Rules::endpoint_tick(clock, start, end.offset);
                let mut data = Compound::from([(rings::PROGRESS.into(), Tag::Int(progress))]);
                if initiator { data.insert(CLOCK.into(), Tag::Int(clock + 1)); }
                merge(host, world, end.pos, data)?;
            }
            if Rules::should_finish(clock + 1, start) {
                reset_pair(host,[(level,a.pos),(destination,b.pos)])?;
            }
            Ok(())
        });
        if result.is_err() { continue }
        if Rules::should_transport(clock, start) { swap(host, level, a, destination, b, awards); }
        for (end, world) in [(a,level),(b,destination)] {
            crate::transporter::play_travel_cue(host, world, end.pos, end.offset,
                Rules::endpoint_tick(clock, start, end.offset), end.space, end.height);
        }
    }
}

