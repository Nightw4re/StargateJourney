//! Placement and harvesting for the original engraved blocks.
use std::collections::{BTreeSet, HashMap};
use std::sync::{LazyLock, Mutex};

use mod_api::{
    BlockChangedEvent, BlockDropsEvent, BlockState, BlockUpdateFlags, Compound, EntityPlaceEvent,
    Flow, GameMode, ItemKey, ItemPart, LevelHost, LevelRef, OnBlockPlacedByEvent,
    OnDestroyedByPlayerEvent, Registrar, ServerHost, StateForPlacementEvent, Tag,
};

use super::{Kind, layout};
use crate::milky_way::{Facing, Pos, property};

#[path = "machine_harvest_pending.rs"]
mod pending;

fn flags() -> BlockUpdateFlags {
    BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS
}
const BLOCK_DATA: &str = "minecraft:block_entity_data";

struct SavedDrop {
    lower: Pos,
    components: Compound,
}

static PENDING: LazyLock<Mutex<pending::Pending<SavedDrop>>> = LazyLock::new(Default::default);
static ITEMS: LazyLock<Mutex<HashMap<&'static str, ItemKey>>> = LazyLock::new(Default::default);
type Removal = (String, Pos, String);
static REMOVALS: Mutex<BTreeSet<Removal>> = Mutex::new(BTreeSet::new());

fn block_id(state: &str) -> &str {
    state.split_once('[').map_or(state, |(id, _)| id)
}

pub(crate) fn other_half(state: &str, pos: Pos) -> Option<Pos> {
    let step = match property(state, "half")? {
        "lower" => 1,
        "upper" => -1,
        _ => return None,
    };
    Some(Facing::from_state(state)?.at(pos, 0, step))
}

fn partner_state(state: &str) -> Option<String> {
    let half = match property(state, "half")? {
        "lower" => "upper",
        "upper" => "lower",
        _ => return None,
    };
    Some(format!("{}[facing={},half={half},orientation={}]",
        block_id(state), property(state, "facing")?, property(state, "orientation")?))
}

pub(super) fn placement_state(level: &dyn LevelHost, event: &StateForPlacementEvent<'_>, kind: Kind)
    -> Option<BlockState>
{
    let pose = Facing::placement(event.context.yaw, event.context.pitch);
    let state = level.state_with_property(event.state, "facing", pose.name())?;
    let state = level.state_with_property(state, "orientation", pose.orientation())?;
    if kind == Kind::Cartouche {
        level.state_with_property(state, "half", "lower")
    } else {
        Some(state)
    }
}

pub(super) fn register(registrar: &mut dyn Registrar, id: &'static str, kind: Kind) {
    let item = registrar.item_key(id);
    ITEMS.lock().unwrap().insert(id, item);
    registrar.item_part(item, PlaceEngraving(kind));
}

struct PlaceEngraving(Kind);

#[mod_api::horizon_part]
impl ItemPart for PlaceEngraving {
    fn on_block_placed_by(&self, host: &mut dyn ServerHost, event: &mut OnBlockPlacedByEvent<'_>) {
        let Some(level) = event.placer.and_then(|player| player.level(host))
            .or_else(|| host.level(host.dimension())) else { return };
        if self.0 == Kind::Symbol {
            if let Some(entity) = host.block_entity(level, event.pos) {
                let data = event.stack.components()
                    .and_then(|components| components.as_nbt().get(&BLOCK_DATA.into()));
                let empty = Compound::new();
                let data = match data { Some(Tag::Compound(data)) => data, _ => &empty };
                super::generation::placed(host, level, entity, data);
            }
            return;
        }
        let Some(state) = host.block_state_string(event.state) else { return };
        if property(&state, "half") != Some("lower") {
            return;
        }
        let Some(pos) = other_half(&state, event.pos) else { return };
        let Some(upper) = partner_state(&state).and_then(|name| host.block_state_id(&name)) else { return };
        // CartoucheBlock.setPlacedBy writes the upper half at its original relative position.
        if matches!(level.set_block(host, pos, upper, flags()), Ok(true))
            || level.block_state(host, pos) == Some(upper)
        {
            crate::cartouche_addresses::sync_display(host, level, event.pos);
        }
    }
}

pub(crate) fn preflight(host: &mut dyn ServerHost, event: &EntityPlaceEvent) -> Flow {
    let Some(state) = host.block_state_string(event.state) else { return Flow::Continue };
    if !layout(block_id(&state)).is_some_and(|l| l.kind == Kind::Cartouche)
        || property(&state, "half") != Some("lower")
    {
        return Flow::Continue;
    }
    let pos = [event.pos.x, event.pos.y, event.pos.z];
    let level = event.placer.and_then(|entity| entity.level(host)).or_else(|| host.level(host.dimension()));
    let available = other_half(&state, pos).zip(level)
        .is_some_and(|(other, level)| level.in_place(host) && level.block_state(host, other).is_some());
    if available { Flow::Continue } else { Flow::Cancel }
}

pub(super) fn harvest(host: &mut dyn ServerHost, event: &OnDestroyedByPlayerEvent<'_>, kind: Kind) -> Option<bool> {
    let state = host.block_state_string(event.state)?;
    let id = block_id(&state);
    let player = host.player(event.player)?;
    let level = player.level(host)?;
    let creative = player.game_mode(host)? == GameMode::Creative;
    let from_upper = kind == Kind::Cartouche && property(&state, "half") == Some("upper");
    let lower = if from_upper { other_half(&state, event.pos)? } else { event.pos };
    let snapshot = if !creative && event.will_harvest {
        let lower_is_partner = !from_upper || partner_state(&state)
            .and_then(|name| host.block_state_id(&name)).zip(level.block_state(host, lower))
            .is_some_and(|(expected, actual)| expected == actual);
        lower_is_partner.then(|| host.block_entity(level, lower)?.data(host)).flatten().map(|mut nbt| {
            nbt.insert("id".into(), Tag::String(id.into()));
            SavedDrop { lower, components: Compound::from([(BLOCK_DATA.into(), Tag::Compound(nbt))]) }
        })
    } else {
        None
    };

    let air = host.block_state_id("minecraft:air")?;
    let dimension = level.dimension_id();
    PENDING.lock().unwrap().take(dimension, event.pos, event.player);
    if !matches!(level.set_block(host, event.pos, air, flags()), Ok(true)) {
        return Some(false);
    }
    if let Some(snapshot) = snapshot {
        PENDING.lock().unwrap().store(dimension, event.pos, event.player, snapshot);
    }
    Some(true)
}

pub(crate) fn drops(level: &dyn LevelHost, event: &mut BlockDropsEvent<'_>) {
    let Some(item) = level.state_block(event.state).and_then(|id| ITEMS.lock().unwrap().get(id).copied()) else {
        return;
    };
    let pos = [event.pos.x, event.pos.y, event.pos.z];
    let dimension = event.dimension.key().id().to_string();
    let mut saved = event.breaker.and_then(|uuid| PENDING.lock().unwrap().take(&dimension, pos, uuid));
    event.drops.retain_mut(|drop| {
        if drop.stack.item() != item {
            return true;
        }
        let Some(snapshot) = saved.take() else { return false };
        let _ = drop.stack.apply_components(&snapshot.components);
        drop.position = snapshot.lower.map(|v| f64::from(v) + 0.5);
        true
    });
}

pub(crate) fn changed(level: &dyn LevelHost, event: &BlockChangedEvent) {
    let Some(id) = level.state_block(event.old) else { return };
    if level.state_block(event.new) == Some(id) || !layout(id).is_some_and(|l| l.kind == Kind::Cartouche) {
        return;
    }
    let Some(state) = level.state_string(event.old) else { return };
    let pos = [event.pos.x, event.pos.y, event.pos.z];
    if let Some((other, expected)) = other_half(&state, pos).zip(partner_state(&state)) {
        REMOVALS.lock().unwrap().insert((event.dimension.key().id().into(), other, expected));
    }
}

pub(crate) fn tick(host: &mut dyn ServerHost, level: LevelRef) {
    let dimension = level.dimension_id();
    PENDING.lock().unwrap().expire(dimension);
    // Drops may still need the lower half while a player breaks the upper.
    // On the next tick, discard only the exact matching partner of a removed half.
    let queued: Vec<_> = REMOVALS.lock().unwrap().extract_if(.., |(world, _, _)| world == dimension).collect();
    let Some(air) = host.block_state_id("minecraft:air") else { return };
    for removal @ (_, pos, _) in queued {
        let Some(current) = level.block_state(host, pos) else {
            REMOVALS.lock().unwrap().insert(removal);
            continue;
        };
        if host.block_state_id(&removal.2) != Some(current) {
            continue;
        }
        let intact = other_half(&removal.2, pos).zip(partner_state(&removal.2)).is_some_and(|(other, partner)| {
            level.block_state(host, other).zip(host.block_state_id(&partner))
                .is_some_and(|(actual, expected)| actual == expected)
        });
        if !intact && !matches!(level.set_block(host, pos, air, flags()), Ok(true)) {
            REMOVALS.lock().unwrap().insert(removal);
        }
    }
}

pub(crate) fn clear() {
    REMOVALS.lock().unwrap().clear();
    *PENDING.lock().unwrap() = pending::Pending::default();
}

#[cfg(test)]
#[test]
fn companion_lookup_round_trips_for_each_original_orientation() {
    for facing in ["north", "east", "south", "west"] {
        for orientation in ["regular", "upward", "downward"] {
            let lower = format!("sgjourney:stone_cartouche[facing={facing},half=lower,orientation={orientation}]");
            let upper = partner_state(&lower).unwrap();
            let start = [13, 61, -30];
            let above = other_half(&lower, start).unwrap();
            assert_eq!(other_half(&upper, above), Some(start));
            assert_eq!(partner_state(&upper), Some(lower));
        }
    }
}
