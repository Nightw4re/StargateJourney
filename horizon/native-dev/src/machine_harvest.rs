//! Preserve the pre-removal machine snapshot for the player's single loot callback.
use std::collections::HashMap;
use std::sync::{LazyLock, Mutex};

use mod_api::{BlockDropsEvent, BlockEntityPartState, BlockUpdateFlags, Compound, ItemKey, ItemPart, LevelHost, LevelRef,
              OnDestroyedByPlayerEvent, ServerHost, Tag};

include!("machine_harvest_generated.rs");

#[path = "machine_harvest_pending.rs"]
mod pending;
struct Harvest { item: ItemKey, patch: Compound }
static PENDING: LazyLock<Mutex<pending::Pending<Harvest>>> = LazyLock::new(Default::default);

static ITEMS: LazyLock<Mutex<HashMap<&'static str, ItemKey>>> = LazyLock::new(Default::default);

pub(super) fn register_battery_item(registrar: &mut dyn mod_api::Registrar, block: &'static str) {
    if let Some(item) = original_drop(block) {
        ITEMS.lock().unwrap().insert(item, registrar.item_key(item));
    }
}

pub(super) fn register(registrar: &mut dyn mod_api::Registrar, block: &'static str) {
    if let Some(item) = original_drop(block) {
        let key = registrar.item_key(item);
        ITEMS.lock().unwrap().insert(item, key);
        let capacity = super::MACHINES.iter().find(|config| config.block == block)
            .map(|config| i64::from(config.capacity));
        registrar.item_part(key, Restore { capacity });
    }
}

struct Restore {
    capacity: Option<i64>,
}

#[mod_api::horizon_part]
impl ItemPart for Restore {
    fn tooltip(&self, _: &dyn mod_api::ClientHost, event: &mut mod_api::TooltipEvent<'_>) {
        let Some(capacity) = self.capacity else { return };
        let stored = saved_energy(event.stack).unwrap_or(0);
        let format = crate::energy::format_energy;
        let mut line = mod_api::Text::translate(LIQUIDIZER_ENERGY_LABEL, vec![]);
        line.style.color = Some(LIQUIDIZER_ENERGY_COLOR.into());
        line.children.push(mod_api::Text::literal(format!(": {}/{}", format(stored), format(capacity))));
        event.lines.push((line, 0xffffffff));
    }

    fn on_block_placed_by(&self, host: &mut dyn ServerHost, event: &mut mod_api::OnBlockPlacedByEvent<'_>) {
        let Some(energy) = saved_energy(event.stack) else { return };
        let Some(level) = host.level(host.dimension()) else {return};
        let Some(entity) = host.block_entity(level,event.pos) else {return};
        // A retaining recipe can change the Java energy field after harvesting.
        // Vanilla has restored the rest of the saved snapshot by this point.
        let _ = super::Machine::edit_state(host,entity,|_, state| {
            state.insert(super::ENERGY.into(), Tag::Long(energy));
        });
    }
}

pub(super) fn saved_energy(stack: &mod_api::ItemStack) -> Option<i64> {
    let Tag::Compound(data) = stack.components()?.as_nbt().get(&"minecraft:block_entity_data".into())? else {
        return None;
    };
    match data.get(&super::ENERGY.into()) {
        Some(Tag::Long(energy)) => Some(*energy),
        _ => None,
    }
}

// The pinned blast rolls loot first, notifies the live entity, then replaces it with air.
pub(crate) fn exploded(host: &mut dyn ServerHost, event: &mod_api::OnBlockExplodedEvent<'_>) {
    let Some(level) = host.level(event.explosion.dimension) else { return };
    let pos = [event.pos.x, event.pos.y, event.pos.z];
    if event.block_entity.is_none() || level.block_state(host,pos) != Some(event.state) { return }
    let Some(air) = host.block_state_id("minecraft:air") else { return };
    // Replace atomically. Clearing live slots first would lose inventory on a refused write.
    let _ = level.set_block(host,pos,air,removal_flags());
}

fn removal_flags() -> BlockUpdateFlags {
    BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS | BlockUpdateFlags::SKIP_BLOCK_ENTITY_SIDE_EFFECTS
}

pub(super) fn remove(host: &mut dyn ServerHost, event: &mut OnDestroyedByPlayerEvent<'_>) -> Option<bool> {
    let state = host.block_state_string(event.state)?;
    let block = state.split('[').next()?;
    let item = original_drop(block)?;
    // Refuse this break if a complete snapshot is unavailable; a normal break
    // could split the stored stacks from their energy, tanks and progress.
    let prepare = || -> Option<_> {
        let level = host.player(event.player)?.entity().level(host)?;
        let entity = host.block_entity(level, event.pos)?;
        let harvest = if event.will_harvest {
            let mut data = entity.data(host)?;
            let energy = super::Machine::state(host,entity).ok()?;
            if let Some(value) = energy.get(&super::ENERGY.into()) {
                data.insert(super::ENERGY.into(), value.clone());
            }
            data.insert("id".into(), Tag::String(item.into()));
            Some(Harvest { item: host.item_key(&mod_api::Identifier::parse(item).ok()?)?,
                patch: Compound::from([("minecraft:block_entity_data".into(), Tag::Compound(data))]) })
        } else { None };
        Some((level, harvest, host.block_state_id("minecraft:air")?))
    };
    let Some((level, harvest, air)) = prepare() else { return Some(false) };
    PENDING.lock().unwrap().take(level.dimension_id(), event.pos, event.player);
    // Containers normally scatter slots as part of the level write. Those same
    // slots are already inside saveWithoutMetadata, so suppress that write-side effect.
    if !matches!(level.set_block(host, event.pos, air, removal_flags()), Ok(true)) { return Some(false); }
    if let Some(harvest) = harvest { PENDING.lock().unwrap().store(level.dimension_id(), event.pos, event.player, harvest); }
    Some(true)
}

pub(crate) fn drops(level: &dyn LevelHost, event: &mut BlockDropsEvent<'_>) {
    let Some(block) = level.state_block(event.state) else {return};
    let Some(item) = original_drop(block) else {return};
    let pos = [event.pos.x, event.pos.y, event.pos.z];
    let dimension = event.dimension.key().id().to_string();
    let saved = event.breaker.and_then(|uuid| PENDING.lock().unwrap().take(&dimension, pos, uuid));
    if let Some(saved) = saved {
        if let Some(drop) = event.drops.iter_mut().find(|d| d.stack.item() == saved.item) {
            let _ = drop.stack.apply_components(&saved.patch);
            drop.position = pos.map(|v| f64::from(v) + 0.5);
        }
    } else {
        // This loot carrier models the explicit Java player drop. Other mods'
        // independently injected drops of different items are preserved.
        if let Some(key) = ITEMS.lock().unwrap().get(item) {
            event.drops.retain(|d| d.stack.item() != *key);
        }
    }
}

pub(super) fn expire(level: LevelRef) {
    PENDING.lock().unwrap().expire(level.dimension_id());
}

pub(super) fn clear() { *PENDING.lock().unwrap() = pending::Pending::default(); }

