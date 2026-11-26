//! Prepare an unopened world through the invoking player's temporary chunk area.
//! Once active each platform owns a local persistent ring ticket, including after restart.
use super::*;
use crate::gate_loading;
use crate::ring_route::{self, start_loaded};

struct Pending {
    source: Pos,
    source_id: Id,
    dimension: String,
    target: Pos,
    id: Id,
    origin: Origin,
    dial: Destination,
    lease: gate_loading::LeaseId,
    wait: u16,
}

static PENDING: LazyLock<Mutex<BTreeMap<(String, Pos), Pending>>> = LazyLock::new(Mutex::default);

pub(super) fn clear() { PENDING.lock().unwrap().clear(); }

pub(super) fn reserved(level: LevelRef, pos: Pos) -> bool {
    PENDING.lock().unwrap().contains_key(&(level.dimension_id().to_owned(), pos))
}

pub(super) fn begin(host: &mut dyn ServerHost, level: LevelRef, origin: Origin, source: Pos,
    dimension: &str, target: Pos, id: Id, dial: Destination, player: u128) -> Result<(), &'static str> {
    let key = (level.dimension_id().to_owned(),source);
    if reserved(level,source) || ROUTES.lock().unwrap().get(&key.0).is_some_and(|routes| routes.contains_key(&source)) {
        return Err("Transport rings are busy");
    }
    let source_id = ring_route::id_at(level.dimension_id(),source).ok_or("Unknown sending rings")?;
    let lease = gate_loading::hold_route(host,player,level,source,dimension,target)?;
    let request = Pending {source, source_id, dimension:dimension.to_owned(), target, id, origin, dial, lease, wait:0};
    match ready(host,level,&request) {
        Ok(false) => { PENDING.lock().unwrap().insert(key,request); Ok(()) }
        result => { gate_loading::release(host,lease); result.map(|_| ()) }
    }
}

fn ready(host: &mut dyn ServerHost, level: LevelRef, request: &Pending) -> Result<bool,&'static str> {
    let Some(target_level) = host.level(&request.dimension) else {return Ok(false)};
    if !gate_loading::hold_ready_target(host,request.lease,target_level,request.target) {
        return Err("Could not hold receiving ring chunks");
    }
    if !level.is_loaded(host,request.source) || !target_level.is_loaded(host,request.target) {return Ok(false)}
    if ring_route::id_at(level.dimension_id(),request.source) != Some(request.source_id) {
        return Err("Sending rings have changed");
    }
    let mut routes = ROUTES.lock().unwrap();
    let ends = [(level,request.source),(target_level,request.target)];
    for (world,pos) in ends {
        if routes.get(world.dimension_id()).is_some_and(|entries| entries.contains_key(&pos)) {
            return Err("Transport rings are busy");
        }
    }
    let mut held = Vec::new();
    let result = (|| {
        for (world,pos) in ends {
            for chunk in chunks(pos) {
                if !force(host,world,pos,chunk,true) {return Err("Could not hold the transport rings")}
                held.push((world,pos,chunk));
            }
        }
        start_loaded(host,level,request.origin,request.source,target_level,request.target,&request.id,request.dial)
    })();
    if let Err(error) = result {
        for (world,pos,chunk) in held { force(host,world,pos,chunk,false); }
        return Err(error);
    }
    for (world,pos) in ends {
        routes.entry(world.dimension_id().to_owned()).or_default().insert(pos,Lease {
            chunks:chunks(pos), request:None, wait:0,
        });
    }
    Ok(true)
}

pub(super) fn tick(host: &mut dyn ServerHost, level: LevelRef) {
    PENDING.lock().unwrap().retain(|(dimension,_),request| {
        if dimension != level.dimension_id() {return true}
        let error = match ready(host,level,request) {
            Ok(false) if request.wait < 600 => { request.wait += 1; return true }
            Ok(true) => None,
            Ok(false) => Some("Timed out preparing receiving rings"),
            Err(reason) => Some(reason),
        };
        if let Some(reason) = error {request.origin.failure(host,level,reason);}
        gate_loading::release(host,request.lease);
        false
    });
}
