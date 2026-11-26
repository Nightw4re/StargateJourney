//! Generate independent Java Random draws for ring fuel without consuming the structure RNG.
use std::hash::{BuildHasher, RandomState};
use mod_api::{Compound, LegacyRandom, RandomSource, Tag};
use crate::energy::{FLUID_COMPONENT, POWER_CELL_ITEM, VIAL_ITEM, world};
use super::cartouche::generated as rules;

pub(super) fn initialize(block: &str, data: &mut Compound) {
    if !rules::RING_FUEL_BLOCKS.contains(&block)
        || data.get(&"generation_step".into()) != Some(&Tag::Byte(rules::SETUP)) {
        return;
    }
    let max = world::server().vial_capacity;
    let min = max / rules::RING_FUEL_DIVISOR;
    // VialItem constructs a new java.util.Random. Other world or piece draws must be unaffected.
    let seed = RandomState::new().hash_one(block) as i64;
    let Ok(amount) = LegacyRandom::new(seed).next_int_between_inclusive(min, max) else {return};
    let fluid = Compound::from([("id".into(), Tag::String(rules::RING_FLUID.into())),
                                ("amount".into(), Tag::Int(amount))]);
    let vial = Compound::from([("id".into(), Tag::String(VIAL_ITEM.into())), ("count".into(), Tag::Int(1)),
        ("components".into(), Tag::Compound(Compound::from([(FLUID_COMPONENT.into(), Tag::Compound(fluid))])))]);
    let container = Tag::List(vec![Tag::Compound(Compound::from([("slot".into(),Tag::Int(0)), ("item".into(),Tag::Compound(vial))]))]);
    let cell = Tag::Compound(Compound::from([("Slot".into(), Tag::Int(0)), ("count".into(),Tag::Int(1)),
        ("id".into(), Tag::String(POWER_CELL_ITEM.into())),
        ("components".into(),Tag::Compound(Compound::from([("minecraft:container".into(),container)])))]));
    let mut energy = match data.get(&"energy_inventory".into()) {
        Some(Tag::Compound(value)) => value.clone(), _ => Compound::new(),
    };
    energy.insert("Size".into(),Tag::Int(1));
    energy.insert("Items".into(),Tag::List(vec![cell]));
    data.insert("energy_inventory".into(), Tag::Compound(energy));
    data.insert("generation_step".into(),Tag::Byte(rules::GENERATED));
}

