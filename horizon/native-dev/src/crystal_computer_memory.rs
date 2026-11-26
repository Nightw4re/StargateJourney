//! Send intent over the computer's update channel. The server owns the clicked
//! position, timestamp, copy source and both inventory slots.
use super::*;
use crate::crystal_memory as memory;
use mod_api::LevelRef;

#[derive(Clone)]
pub(super) struct Target {
    dimension: String,
    pos: [i32; 3],
    transporter: Option<Vec<i32>>,
    gate: bool,
}

impl Target {
    pub(super) fn read(host: &dyn ServerHost, level: LevelRef, pos: [i32; 3]) -> Option<Self> {
        let state = host.block_state_string(level.block_state(host, pos)?)?;
        let block = state.split('[').next()?;
        let transporter = if crate::ring_route::source::RINGS.iter().any(|r| r.0 == block) {
            crate::ring_route::id_at(level.dimension_id(), pos).map(|id| id.to_vec())
        } else { None };
        let gate = transporter.is_none() && crate::milky_way::power::base_at_port(host, level, pos).is_some();
        Some(Self { dimension: level.dimension_id().to_owned(), pos, transporter, gate })
    }

    pub(super) fn marker(&self, data: &mut Compound) {
        data.insert("position".into(), Tag::IntArray(self.pos.to_vec()));
        if let Some(id) = &self.transporter {
            data.insert("transporter".into(), Tag::IntArray(id.clone()));
        }
        data.insert("gate".into(), Tag::Byte(i8::from(self.gate)));
    }
}

pub(crate) struct MemorySnapshot {
    pub entries: [Vec<Compound>; 2],
    pub pos: Option<[i32; 3]>,
    pub transporter: Option<Vec<i32>>,
    pub gate: bool,
    pub revision: i32,
}

fn component(stack: &ItemStack) -> Option<&Tag> {
    stack.components()?.as_nbt().get(&memory::COMPONENT.into())
}

pub(crate) fn client_memory(host: &dyn ClientHost) -> Option<MemorySnapshot> {
    let (menu, _, _) = client_snapshot(host)?;
    let marker = menu.slot(host, 0)??;
    let Tag::Compound(data) = marker.components()?.as_nbt().get(&"minecraft:custom_data".into())? else { return None };
    let Tag::Int(revision) = data.get(&"revision".into())? else { return None };
    let entries = std::array::from_fn(|i| menu.slot(host, i + 1).flatten()
        .and_then(|stack| memory::entries(component(&stack))).unwrap_or_default());
    let pos = match data.get(&"position".into()) {
        Some(Tag::IntArray(pos)) => pos.as_slice().try_into().ok(), _ => None,
    };
    let transporter = match data.get(&"transporter".into()) {
        Some(Tag::IntArray(id)) => Some(id.clone()), _ => None,
    };
    Some(MemorySnapshot { entries, pos, transporter, gate: matches!(data.get(&"gate".into()), Some(Tag::Byte(1))), revision: *revision })
}

#[path = "crystal_memory_packet.rs"]
mod packet;
#[path = "crystal_memory_edit.rs"]
mod edit;
pub(crate) use packet::MemoryAction;
pub(super) use packet::decode;

pub(crate) fn submit_memory(host: &mut dyn ClientHost, token: i32, revision: i32, in_hand: bool, action: MemoryAction) {
    let Some(bytes) = packet::encode(token, revision, in_hand, action) else { return };
    let _ = host.send_payload_to_server(&PayloadId(UPDATE_PACKET.into()), PayloadBytes(bytes));
}

pub(super) fn save(host: &mut dyn ServerHost, uuid: u128, r: packet::Request) -> Option<()> {
    let mut s = Session::validated(host, uuid, r.token)?;
    if !edit::current(&r, s.token, s.revision) { return None; }
    if matches!(r.action, MemoryAction::StopCopy) {
        s.clipboard = None;
        SESSIONS.lock().ok()?.insert(uuid, s);
        return Some(());
    }
    let target = s.crystal(host, uuid, r.hand)?;
    let cap = crate::crystal_settings::memory_capacity(&target.item().id(host), false)?;
    let old = component(&target);
    let entries = memory::entries(old)?;
    if let MemoryAction::Copy(index) = &r.action {
        s.clipboard = Some(memory::copy_entry(&entries, r.hand, *index)?);
        SESSIONS.lock().ok()?.insert(uuid, s);
        return Some(());
    }
    let close = matches!(r.action, MemoryAction::Coordinates(_) | MemoryAction::Transporter(_));
    let resolved = match &r.action {
        MemoryAction::Paste {source_hand,source,..} => {
            let (hand, index, entry) = s.clipboard.as_ref()?;
            if (*hand, *index) != (*source_hand, *source) { return None; }
            Some(entry.clone())
        }
        MemoryAction::Coordinates(name) | MemoryAction::Transporter(name) => {
            let clicked = s.target.as_ref()?;
            let level = host.player(uuid)?.entity().level(host)?;
            if clicked.dimension != level.dimension_id() { return None; }
            let tick = level.game_time(host)?;
            let entry = if matches!(r.action, MemoryAction::Transporter(_)) {
                let id = clicked.transporter.as_ref()?;
                let now = Target::read(host, level, clicked.pos)?;
                if now.transporter.as_ref() != Some(id) { return None; }
                memory::transporter(name, tick, id)
            } else {
                memory::coordinate(name, tick, clicked.pos)
            };
            Some(entry)
        }
        _ => None,
    };
    let entries = edit::prepare(&r, entries, cap, resolved, memory::rename)?;
    let data = memory::set_entries(old, entries)?;
    s.write_component(host, uuid, r.hand, memory::COMPONENT, Some(data))?;
    if matches!(r.action, MemoryAction::Paste { .. }) { s.clipboard = None; }
    if close { host.close_menu(uuid); return Some(()); }
    s.computer = at(host, uuid, s.computer_slot)?;
    s.other = at(host, uuid, s.other_slot);
    s.revision = s.revision.wrapping_add(1);
    let items = s.items(host)?;
    if host.menu_set_items(uuid, s.window, items).is_err() { host.close_menu(uuid); return None; }
    SESSIONS.lock().ok()?.insert(uuid, s);
    Some(())
}
