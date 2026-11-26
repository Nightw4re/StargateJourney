//! A removed companion cell forwards its one player harvest to its live base.
//! The engine runs one loot event for that base; cleanup of all other cells stays silent.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{LazyLock, Mutex, OnceLock};

use mod_api::{BlockDropsEvent, Compound, Flow, GameMode, ItemKey, LevelHost, PlayerDestroyedBlockEvent, ServerHost, Tag};

use super::{BASE, PARTS, Pos, RING, base_state, facing, property};

#[path = "gate_recovery_generated.rs"]
mod original;
pub(super) fn upgrade_fields()->&'static [&'static str]{ original::FIELDS }
static ITEM: OnceLock<ItemKey> = OnceLock::new();
struct Harvest { part: Pos, saved: Compound }
type Key = (String, Pos);
static HARVESTS: LazyLock<Mutex<BTreeMap<Key, Harvest>>> = LazyLock::new(|| Mutex::new(BTreeMap::new()));

static KEEP_BASE: LazyLock<Mutex<BTreeSet<Key>>> = LazyLock::new(|| Mutex::new(BTreeSet::new()));

pub(super) fn clear() {
    KEEP_BASE.lock().unwrap().clear();
}

pub(super) fn keep_base(key: &Key) -> bool {
    KEEP_BASE.lock().unwrap().contains(key)
}

pub(super) fn finished(key: &Key) {
    KEEP_BASE.lock().unwrap().remove(key);
}

pub(super) fn register(item: ItemKey) {
    let _ = ITEM.set(item);
}

pub(crate) fn removed(host: &mut dyn ServerHost, event: &mut PlayerDestroyedBlockEvent) {
    let Some(state) = host.block_state_string(event.state) else {return};
    if state.split('[').next() != Some(RING) {return}
    let Some(player) = host.players().acting_player() else {return};
    if !matches!(player.game_mode(host), Some(GameMode::Survival | GameMode::Adventure)) {return}
    let Some(level) = player.level(host) else {return};
    let Some(direction) = facing(&state) else {return};
    let Some(name) = property(&state, "stargate_part") else {return};
    let Some(&(_, x, y)) = PARTS[1..].iter().find(|&&(part, _, _)| part == super::iris::unshielded(name)) else {return};
    let base = direction.at(event.pos, -x, -y);
    if !base_state(host, level, base).is_some_and(|(_, actual, _)| actual == direction) {return}
    let saved = host.block_entity(level, base).and_then(|e| e.data(host)).unwrap_or_default();
    let key = (level.dimension_id().to_string(), base);
    HARVESTS.lock().unwrap().insert(key.clone(), Harvest { part: event.pos, saved });
    // This call synchronously invokes block_drops before returning. It only breaks a live base.
    if !matches!(level.destroy_block(host, base, true, None, false), Ok(Some(_))) {
        // An engine refusal is not a harvest. Leave a mineable base after removing the other cells.
        KEEP_BASE.lock().unwrap().insert(key.clone());
    }
    HARVESTS.lock().unwrap().remove(&key);
}

pub(crate) fn drops(level: &dyn LevelHost, event: &mut BlockDropsEvent<'_>) -> Flow {
    if level.state_block(event.state) != Some(BASE) {return Flow::Continue}
    let Some(item) = ITEM.get() else {return Flow::Continue};
    let key = (event.dimension.key().id().to_string(), [event.pos.x, event.pos.y, event.pos.z]);
    let harvest = HARVESTS.lock().unwrap().remove(&key);
    let (pos, saved) = match harvest {
        Some(harvest) => (harvest.part, Some(harvest.saved)),
        None => (key.1, event.block_entity.and_then(|e| level.block_entity_data(e))),
    };
    // Include only fields written by Java's saveToItem. Dial sessions, runtime IDs
    // and the old world coordinates must not be replayed when the item is placed.
    let mut data = Compound::from([("id".into(), Tag::String(BASE.into()))]);
    if let Some(saved) = saved {
        for &key in original::FIELDS {
            if let Some(value) = saved.get(&key.into()) { data.insert(key.into(), value.clone()); }
        }
    }
    let patch = Compound::from([("minecraft:block_entity_data".into(), Tag::Compound(data))]);
    for drop in event.drops.iter_mut().filter(|d| d.stack.item() == *item) {
        let _ = drop.stack.apply_components(&patch);
        drop.position = pos.map(|v| f64::from(v) + 0.5);
        // ItemEntity.setUnlimitedLifetime() sets age to this vanilla sentinel.
        drop.age = i32::from(i16::MIN);
    }
    Flow::Continue
}
