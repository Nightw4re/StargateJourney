//! Hold the two endpoint chunks while the original transport sequence is active.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{LazyLock, Mutex, OnceLock};

use mod_api::{LevelRef, Registrar, ServerHost, TicketController, TicketOwner, ValidateTicketsEvent};

use super::{Origin, Pos, identity::Id};
#[path = "ring_cross_loading.rs"]
mod cross;
use super::history::Destination;
type Chunk = [i32; 2];
type Routes = BTreeMap<String, BTreeMap<Pos, Lease>>;

static CONTROLLER: OnceLock<TicketController> = OnceLock::new();
static ROUTES: LazyLock<Mutex<Routes>> = LazyLock::new(Mutex::default);

struct Request { origin: Origin, target: Pos, id: Id, source_id: Id, dial: Destination }
struct Lease { chunks: BTreeSet<Chunk>, request: Option<Request>, wait: u16 }

pub(super) fn clear() { ROUTES.lock().unwrap().clear(); cross::clear(); super::coordinates::clear(); }

pub(crate) fn register(registrar: &mut dyn Registrar) {
    let _ = CONTROLLER.set(registrar.register_ticket_controller("transport_rings",true));
}

pub(crate) fn validate(event: &mut ValidateTicketsEvent<'_>) {
    if CONTROLLER.get() != Some(&event.controller) {return}
    // Keep active source tickets after reload. tick releases a cancelled or stale pair
    // once the source block is loaded. No pending pre-activation request is replayed.
    let mut routes = ROUTES.lock().unwrap();
    let level = routes.entry(event.dimension.to_string()).or_default();
    for (owner, tickets) in event.validation.block_tickets() {
        level.insert(owner, Lease { chunks:tickets.non_natural_spawning.into_iter().collect(), request:None, wait:0 });
    }
}

#[path = "ring_ticket_area.rs"]
mod areas;

pub(super) fn reserved(level:LevelRef,source:Pos)->bool{
    cross::reserved(level,source)||ROUTES.lock().unwrap().get(level.dimension_id()).is_some_and(|entries|entries.contains_key(&source))
}
fn chunks(pos: Pos) -> BTreeSet<Chunk> {
    areas::chunks(pos, crate::transport_rings_generated::TRAVEL_BOUNDS)
}

fn force(host:&mut dyn ServerHost, level:LevelRef, source:Pos, pos:Chunk, load:bool) -> bool {
    let Some(controller)=CONTROLLER.get() else {return false};
    level.chunk_ref(host,pos).is_some_and(|c| c.set_mod_forced(host,*controller,TicketOwner::Block(source),load,false))
}

pub(super) fn begin(host:&mut dyn ServerHost,level:LevelRef,origin:Origin,source:Pos,dimension_id:&str,target:Pos,id:Id,dial:Destination,player:u128) -> Result<(),&'static str> {
    if level.dimension_id() != dimension_id { return cross::begin(host,level,origin,source,dimension_id,target,id,dial,player) }
    if cross::reserved(level,source) {return Err("Transport rings are busy")}
    let dimension = level.dimension_id();
    let source_id = super::id_at(dimension,source).ok_or("Unknown sending transport rings")?;
    let mut routes = ROUTES.lock().unwrap();
    let entries = routes.entry(dimension.to_owned()).or_default();
    if entries.contains_key(&source) { return Err("Transport rings are busy") }
    let mut chunks = BTreeSet::new();
    for pos in self::chunks(source).union(&self::chunks(target)).copied() {
        if !force(host,level,source,pos,true) {
            for held in chunks {force(host,level,source,held,false);}
            return Err("Horizon could not load the transport ring chunks");
        }
        chunks.insert(pos);
    }
    let request = if level.is_loaded(host,target) {
        if let Err(reason)=super::start_loaded(host,level,origin,source,level,target,&id,dial) {
            for held in chunks {force(host,level,source,held,false);}
            return Err(reason)
        }
        None
    } else {
        Some(Request{origin,target,id,source_id,dial})
    };
    entries.insert(source,Lease{chunks,request,wait:0});
    Ok(())
}

pub(super) fn tick(host:&mut dyn ServerHost,level:LevelRef) {
    super::coordinates::tick(host,level);
    cross::tick(host, level);
    let mut routes = ROUTES.lock().unwrap();
    let Some(entries)=routes.get_mut(level.dimension_id()) else {return};
    entries.retain(|&source,lease| {
        let mut keep = true;
        if let Some(request) = &lease.request {
            if level.is_loaded(host,request.target) && level.is_loaded(host,source) {
                let result = if super::id_at(level.dimension_id(),source)==Some(request.source_id) {
                    super::start_loaded(host,level,request.origin,source,level,request.target,&request.id,request.dial)
                } else { Err("Sending transport rings have changed") };
                if let Err(reason)=result {
                    request.origin.failure(host,level,reason);
                    keep=false;
                }
                lease.request=None;
            } else {
                lease.wait += 1;
                keep=lease.wait < 600;
                if !keep {request.origin.failure(host,level,"Timed out preparing transport rings");}
            }
        } else if level.is_loaded(host,source) {
            keep=super::state(host,level,source).is_some_and(|state| super::property(&state,"activated")==Some("true"));
        } else {
            lease.wait += 1;
            keep=lease.wait < 600;
        }
        if !keep {
            for &pos in &lease.chunks { force(host,level,source,pos,false); }
        }
        keep
    });
}
