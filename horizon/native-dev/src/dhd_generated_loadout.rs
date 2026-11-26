//! Complete Java's DHD on-load setup and import inventories from original structures and saves.
use std::collections::BTreeMap;
use std::hash::{BuildHasher, RandomState};

use mod_api::{
    Compound, Host, Identifier, ItemStack, LegacyRandom, RandomSource,
    ServerHost, HostTransaction, Tag,
};

type GeneratedSlot = (u32, &'static str, Option<(&'static str, i32, i32)>);
include!("dhd_generated_loadouts.rs");

pub(super) fn entity_id(block: &str) -> Option<&'static str> {
    PROFILES.iter().find_map(|&(id, entity, _, _)| (block == id).then_some(entity))
}

const MIGRATED: &str = "sgjourney_dhd_inventory_migrated";

fn generated_stack(host: &dyn Host, id: &str, fuel: Option<(&str, i32, i32)>,
                   random: &mut LegacyRandom) -> Option<ItemStack> {
    let item = host.item_key(&Identifier::parse(id).ok()?)?;
    let mut stack = ItemStack::new(item, 1)?;
    if let Some((key, min, max)) = fuel {
        let count = random.next_int_between_inclusive(min, max).ok()?;
        stack.apply_components(&Compound::from([(key.into(), Tag::Int(count))])).ok()?;
    }
    Some(stack)
}

fn index(item: &Compound, limit: u32) -> Option<u32> {
    let value = match item.get(&"Slot".into())? {
        Tag::Byte(value) => i32::from(*value),
        Tag::Int(value) => *value,
        _ => return None,
    };
    u32::try_from(value).ok().filter(|&slot| slot < limit)
}

fn legacy(
    host: &dyn Host, data: &Compound, key: &str, offset: u32, limit: u32, slots: &mut BTreeMap<u32, ItemStack>,
) -> Result<(), ()> {
    let Some(entry) = data.get(&key.into()) else { return Ok(()) };
    let Tag::Compound(inventory) = entry else { return Err(()) };
    let Some(items) = inventory.get(&"Items".into()) else { return Ok(()) };
    let Tag::List(items) = items else { return Err(()) };
    for item in items {
        let Tag::Compound(item) = item else { return Err(()) };
        let slot = offset + index(item, limit).ok_or(())?;
        let stack = ItemStack::from_nbt(host, item).ok_or(())?;
        if slots.insert(slot, stack).is_some() {
            return Err(());
        }
    }
    Ok(())
}

pub(super) fn on_load(
    host: &mut dyn ServerHost, level: mod_api::LevelRef, pos: [i32; 3], data: &Compound,
    id: &str, crystal_slots: u32, slot_count: u32,
) -> Result<(), ()> {
    if matches!(data.get(&MIGRATED.into()), Some(Tag::Byte(1))) {
        return Ok(());
    }
    let needs_defaults = matches!(data.get(&STEP.into()), Some(Tag::Byte(step)) if *step == READY
        || *step == SETUP && crate::generated_gate_links::is_generated_dhd(data));
    let old_crystals = data.contains_key(&CRYSTAL_INVENTORY.into());
    let old_energy = data.contains_key(&ENERGY_INVENTORY.into());
    if !needs_defaults && !old_crystals && !old_energy {
        return Ok(());
    }
    let entity = host.block_entity(level, pos).ok_or(())?;
    let &(_, _, crystals, energy) = PROFILES.iter().find(|entry| entry.0 == id).ok_or(())?;
    let energy_slots = slot_count.checked_sub(crystal_slots).ok_or(())?;
    let mut legacy_slots = BTreeMap::new();
    legacy(host, data, CRYSTAL_INVENTORY, 0, crystal_slots, &mut legacy_slots)?;
    legacy(host, data, ENERGY_INVENTORY, crystal_slots, energy_slots, &mut legacy_slots)?;

    // The original factories instantiate their own Random, separate from worldgen.
    let mut random = LegacyRandom::new(RandomState::new().hash_one(id) as i64);
    let mut defaults = BTreeMap::new();
    for (generate, offset, limit, entries) in [(needs_defaults, 0, crystal_slots, crystals),
        (needs_defaults || old_crystals && !old_energy, crystal_slots, energy_slots, energy)]
    {
        if !generate { continue }
        for &(slot, item, fuel) in entries {
            if slot >= limit { return Err(()) }
            let stack = generated_stack(host, item, fuel, &mut random).ok_or(())?;
            defaults.insert(offset + slot, stack);
        }
    }

    host.transaction(|host, tx| {
        for (slot, stack) in &legacy_slots {
            if let Some(current) = entity.item_slot(host, *slot).map_err(|_| ())? {
                if !current.is_stackable_with(stack) || current.count() != stack.count() {
                    return Err(());
                }
            }
        }
        for (slot, stack) in legacy_slots {
            // Java's generation assigns defaults to their designated slots;
            // saved entries in the other slots are preserved.
            if defaults.contains_key(&slot) {
                continue;
            }
            if entity.item_slot(host, slot).map_err(|_| ())?.is_none()
                && !matches!(entity.set_item_slot(host, tx, slot, Some(stack)), Ok(true))
            {
                return Err(());
            }
        }
        for (slot, stack) in defaults {
            if entity.item_slot(host, slot).map_err(|_| ())?.is_none()
                && !matches!(entity.set_item_slot(host, tx, slot, Some(stack)), Ok(true))
            {
                return Err(());
            }
        }
        // Empty the consumed legacy lists so only native slots contain the items.
        let mut update = Compound::from([(MIGRATED.into(), Tag::Byte(1))]);
        for key in [CRYSTAL_INVENTORY, ENERGY_INVENTORY] {
            if let Some(Tag::Compound(inventory)) = data.get(&key.into()) {
                let mut inventory = inventory.clone();
                inventory.insert("Items".into(), Tag::List(vec![]));
                update.insert(key.into(), Tag::Compound(inventory));
            }
        }
        if needs_defaults {
            update.insert(STEP.into(), Tag::Byte(GENERATED));
        }
        matches!(entity.merge_data(host, update), Ok(true)).then_some(()).ok_or(())
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_generated_crystal_and_energy_slots_stay_within_the_original_inventories() {
        for &(_, _, crystals, energy) in PROFILES {
            assert!(crystals.iter().all(|&(slot, _, _)| slot < 9));
            assert!(energy.iter().all(|&(slot, _, _)| slot < 2));
        }
    }

    #[test]
    fn legacy_slot_indices_only_accept_real_nonnegative_inventory_positions() {
        let data = |value| Compound::from([("Slot".into(), value)]);
        assert_eq!(index(&data(Tag::Byte(0)), 2), Some(0));
        assert_eq!(index(&data(Tag::Int(1)), 2), Some(1));
        assert_eq!(index(&data(Tag::Byte(2)), 2), None);
        assert_eq!(index(&data(Tag::Int(-1)), 9), None);
        assert_eq!(index(&data(Tag::Long(0)), 9), None);
    }
}
