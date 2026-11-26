use mod_api::{ChunkArea, ChunkAreaMode, ChunkPos, DimensionKey, LevelRef, ServerHost};

use crate::dimension_commands::has_world_definition;
use crate::milky_way::Pos;

fn gate_area(level: LevelRef, [x, _, z]: Pos) -> ChunkArea {
    // A ring or its exit may cross a chunk edge even when its base is in bounds.
    ChunkArea::new(level, ChunkPos::new(x.div_euclid(16), z.div_euclid(16)), 1, ChunkAreaMode::Ticking)
}

fn destination_level(host: &dyn ServerHost, source: LevelRef, dimension: &str) -> Result<LevelRef, &'static str> {
    if let Some(level) = host.level(dimension) {
        return Ok(level);
    }

    let key = match dimension {
        "minecraft:overworld" => DimensionKey::OVERWORLD,
        "minecraft:the_nether" => DimensionKey::NETHER,
        "minecraft:the_end" => DimensionKey::END,
        id if has_world_definition(host, id) => {
            // The pinned engine's chunk-area code accepts same-epoch handles for
            // unopened levels. Its tests construct custom handles with this helper.
            let key = mod_api::__private::dimension_key(id);
            if key.id(host).as_deref() != Some(id) {
                return Err("Horizon could not resolve the destination dimension key.");
            }
            key
        }
        _ => return Err("The destination dimension has no loaded definition. Open it before dialing."),
    };
    Ok(LevelRef::new(source.epoch(), key))
}

type End = (LevelRef, Pos);

pub(crate) type LeaseId = u64;
static NEXT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(1);

struct Lease {
    player: Option<u128>,
    ends: Vec<End>,
    target_view: Option<End>,
}

static CONTROLLER: std::sync::OnceLock<mod_api::TicketController> = std::sync::OnceLock::new();
static LEASES: std::sync::Mutex<std::collections::BTreeMap<LeaseId, Lease>> =
    std::sync::Mutex::new(std::collections::BTreeMap::new());

pub(crate) fn register(registrar: &mut dyn mod_api::Registrar) {
    let _ = CONTROLLER.set(registrar.register_ticket_controller("milky_way_gate", true));
}

pub(crate) fn validate(event: &mut mod_api::ValidateTicketsEvent<'_>) {
    // Dial sessions do not survive a server restart. Remove only saved tickets
    // issued by this controller, as opposed to another mod's or a player's load.
    if Some(&event.controller) == CONTROLLER.get() {
        for (owner, _) in event.validation.block_tickets() {
            event.validation.remove_block_tickets(owner);
        }
    }
}

pub(crate) fn shutdown(host: &mut dyn ServerHost) {
    let ids: Vec<_> = LEASES.lock().unwrap().keys().copied().collect();
    for id in ids { release(host, id); }
}

pub(crate) fn clear() {
    LEASES.lock().unwrap().clear();
}

fn chunks([x, _, z]: Pos) -> impl Iterator<Item = [i32; 2]> {
    let center = [x.div_euclid(16), z.div_euclid(16)];
    // The ring and standing exit can occupy the neighboring chunk in any orientation.
    (-1..=1).flat_map(move |dx| (-1..=1).map(move |dz| [center[0]+dx, center[1]+dz]))
}

fn set(host: &mut dyn ServerHost, (level, owner): End, chunk: [i32; 2], hold: bool) -> bool {
    let Some(&controller) = CONTROLLER.get() else { return false };
    level.chunk_ref(host, chunk).is_some_and(|c|
        c.set_mod_forced(host, controller, mod_api::TicketOwner::Block(owner), hold, false))
}

fn acquire(host: &mut dyn ServerHost, end: End) -> bool {
    let mut acquired = Vec::new();
    for pos in chunks(end.1) {
        if !set(host, end, pos, true) {
            for pos in acquired { set(host, end, pos, false); }
            return false;
        }
        acquired.push(pos);
    }
    true
}

fn relinquish(host: &mut dyn ServerHost, end: End) {
    for pos in chunks(end.1) { set(host, end, pos, false); }
}

pub(super) fn hold_route(
    host: &mut dyn ServerHost, player: impl Into<Option<u128>>, source: LevelRef, source_pos: Pos,
    dimension: &str, target_pos: Pos,
) -> Result<LeaseId, &'static str> {
    let player=player.into();
    let target = destination_level(host, source, dimension)?;
    let mut leases = LEASES.lock().unwrap();
    let has_other_view = leases.values().any(|lease| lease.player == player && lease.target_view.is_some());
    let open_target = host.level(dimension).is_some();
    let mut ends = Vec::new();
    let candidates = [(source,source_pos), (target,target_pos)];
    for &end in &candidates[..if open_target {2} else {1}] {
        if ends.contains(&end) { continue }
        if !leases.values().any(|lease| lease.ends.contains(&end)) && !acquire(host,end) {
            for end in ends {
                if !leases.values().any(|lease| lease.ends.contains(&end)) { relinquish(host,end); }
            }
            return Err("DHD: Horizon could not load the gate chunks.");
        }
        ends.push(end);
    }
    // Mod tickets can address active and parked levels. A ticking area can
    // also open a defined level. Request only the remote view, since the
    // source is already held by the gate's tickets.
    let target_view = !open_target && !has_other_view && player.and_then(|id|host.player(id)).is_some_and(|p|
        p.set_chunk_areas(host, &[gate_area(target, target_pos)]).is_ok());
    let target_view = target_view.then_some((target, target_pos));
    if !open_target && target_view.is_none() {
        for end in ends {
            if !leases.values().any(|lease| lease.ends.contains(&end)) { relinquish(host,end); }
        }
        return Err("DHD: Horizon could not prepare the destination dimension.");
    }
    let id = NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    leases.insert(id, Lease { player, ends, target_view });
    Ok(id)
}

/// Replace the temporary per-mod player area with an ordinary gate ticket
/// once the target dimension exists. The parked level then ticks independently
/// of the dialing player (SDK test a_mod_ticket_keeps_a_parked_level_active).
pub(super) fn hold_ready_target(host: &mut dyn ServerHost, id: LeaseId, target: LevelRef, pos: Pos) -> bool {
    let mut leases = LEASES.lock().unwrap();
    let end = (target, pos);
    let Some(current) = leases.get(&id) else {return false};
    if !current.ends.contains(&end) {
        if !leases.values().any(|other| other.ends.contains(&end)) && !acquire(host, end) {return false}
        leases.get_mut(&id).unwrap().ends.push(end);
    }
    clear_view(host, leases.get_mut(&id).unwrap(), end);
    true
}

/// Open another cold receiver with the existing lease's one temporary view.
pub(super) fn request_receiver_level(
    host: &mut dyn ServerHost, id: LeaseId, source: LevelRef, dimension: &str, pos: Pos,
) -> bool {
    let Ok(target) = destination_level(host, source, dimension) else { return false };
    let Ok(mut leases) = LEASES.lock() else { return false };
    let Some(lease) = leases.get(&id) else { return false };
    let end = (target, pos);
    if lease.target_view == Some(end) {
        return true;
    }
    let Some(player) = lease.player else { return false };
    if leases.values().any(|lease| lease.player == Some(player) && lease.target_view.is_some()) {
        return false;
    }
    let Some(player) = host.player(player) else { return false };
    if player.set_chunk_areas(host, &[gate_area(target, pos)]).is_err() {
        return false;
    }
    leases.get_mut(&id).unwrap().target_view = Some(end);
    true
}

fn clear_view(host: &mut dyn ServerHost, lease: &mut Lease, end: End) {
    if lease.target_view != Some(end) {
        return;
    }
    if let Some(player) = lease.player.and_then(|id|host.player(id)) {
        if player.set_chunk_areas(host, &[]).is_ok() { lease.target_view = None; }
    } else {
        lease.target_view = None;
    }
}

pub(super) fn release_receiver(
    host: &mut dyn ServerHost, id: LeaseId, source: LevelRef, dimension: &str, pos: Pos,
) {
    let Ok(level) = destination_level(host, source, dimension) else { return };
    let Ok(mut leases) = LEASES.lock() else { return };
    let Some(lease) = leases.get_mut(&id) else { return };
    let end = (level, pos);
    clear_view(host, lease, end);
    let Some(index) = lease.ends.iter().position(|candidate| *candidate == end) else { return };
    lease.ends.remove(index);
    if !leases.values().any(|other| other.ends.contains(&end)) {
        relinquish(host, end);
    }
}

pub(super) fn release(host: &mut dyn ServerHost, id: LeaseId) {
    let mut leases = LEASES.lock().unwrap();
    let Some(lease) = leases.remove(&id) else { return };
    for end in lease.ends {
        if !leases.values().any(|other| other.ends.contains(&end)) { relinquish(host,end); }
    }
    if lease.target_view.is_some() && let Some(p) = lease.player.and_then(|id|host.player(id)) {
        let _ = p.set_chunk_areas(host, &[]);
    }
}

#[cfg(test)]
mod tests {
    use super::chunks;

    #[test]
    fn keep_the_full_gate_loaded_across_negative_chunk_edges() {
        let area = chunks([-1,64,-16]).collect::<std::collections::BTreeSet<_>>();
        assert_eq!(area.len(),9);
        assert!(area.contains(&[-2,-2]));
        assert!(area.contains(&[0,0]));
        assert!(!area.contains(&[1,1]));
    }
}
