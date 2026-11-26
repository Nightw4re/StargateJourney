//! Original transport ring storage, with Energy Crystals following its internal buffer.
use mod_api::{
    BlockEntityRef, BlockSide, Compound, Direction, EnergyHandler, Host, HostTransaction,
    LevelRef, ServerHost, Tag, Transaction,
};

use crate::energy::{ENERGY_COMPONENT, EnergyStorage, deplete_buffer};
use crate::milky_way::{Pos, power::LongEnergyReceiver, property};
use crate::ring_route::migrate_slots;
use crate::ring_route::source::{CELL_SLOT, RECEIVE, RINGS};

include!("ring_energy_generated.rs");

pub(crate) fn crystal(id: &str) -> Option<(i64, i64)> {
    crate::crystal_settings::storage(id, false)
}

pub(crate) fn crystal_energy(components: &Compound) -> i64 { value(components.get(&ENERGY_COMPONENT.into())) }

fn value(tag: Option<&Tag>) -> i64 {
    match tag {
        Some(Tag::Long(value)) => *value,
        Some(Tag::Int(value)) => i64::from(*value),
        _ => 0,
    }
}

fn write(host: &mut dyn ServerHost, entity: BlockEntityRef, stored: i64) -> Result<(), ()> {
    let patch = Compound::from([(ENERGY_KEY.into(), Tag::Long(stored))]);
    matches!(entity.merge_data(host, patch), Ok(true)).then_some(()).ok_or(())
}

pub(crate) struct Ring {
    level: LevelRef,
    position: Pos,
    capacity: i64,
    rate: i64,
}

impl Ring {
    fn for_block(level: LevelRef, position: Pos, block: &str) -> Option<Self> {
        let (_, _, capacity) = RINGS.iter().find(|row| row.0 == block)?;
        let (_, rate) = RECEIVE.iter().find(|row| row.0 == block)?;
        Some(Self { level, position, capacity: *capacity, rate: i64::from(*rate) })
    }

    fn state(&self, host: &dyn ServerHost) -> Option<(BlockEntityRef, Compound)> {
        let entity = host.block_entity(self.level, self.position)?;
        Some((entity, entity.data(host)?))
    }

    pub(crate) fn stored(&self, host: &dyn ServerHost) -> Option<i64> {
        self.state(host).map(|(_, data)| value(data.get(&ENERGY_KEY.into())))
    }

    pub(crate) fn receive(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        if amount <= 0 || zero_point && !ACCEPT_ZERO_POINT { return Ok(0) }
        host.transaction(|host, tx| self.receive_in_transaction(host, tx, amount))
    }

    pub(crate) fn receive_in_transaction(
        &self, host: &mut dyn ServerHost, tx: &Transaction, amount: i64,
    ) -> Result<i64, ()> {
        let (entity, data) = self.state(host).ok_or(())?;
        let plan = EnergyStorage {
            stored: value(data.get(&ENERGY_KEY.into())),
            capacity: self.capacity,
            max_receive: self.rate,
            max_extract: 0,
        }.receive(amount);
        if plan.moved > 0 {
            write(host, entity, plan.stored_after)?;
        }
        let overflow = amount - plan.moved;
        if overflow <= 0 {
            return Ok(plan.moved);
        }
        migrate_slots(host, entity, &data, CELL_SLOT)?;
        let crystals = move_crystals(host, tx, entity, overflow, true)?;
        Ok(plan.moved + crystals)
    }

    pub(crate) fn charge_exact(&self, host: &mut dyn ServerHost, amount: i64) -> Result<(), ()> {
        if amount <= 0 { return Ok(()) }
        host.transaction(|host, tx| {
            let (entity, data) = self.state(host).ok_or(())?;
            let plan = deplete_buffer(value(data.get(&ENERGY_KEY.into())), amount);
            if plan.moved > 0 {
                write(host, entity, plan.stored_after)?;
            }
            let remaining = amount - plan.moved;
            if remaining > 0 {
                migrate_slots(host, entity, &data, CELL_SLOT)?;
                if move_crystals(host, tx, entity, remaining, false)? != remaining {
                    return Err(());
                }
            }
            Ok(())
        })
    }
}

fn move_crystals(
    host: &mut dyn ServerHost, tx: &Transaction, entity: BlockEntityRef, requested: i64, deposit: bool,
) -> Result<i64, ()> {
    let mut remaining = requested;
    for slot in 1..CELL_SLOT {
        let Some(mut stack) = entity.item_slot(host, slot).map_err(|_| ())? else { continue };
        let Some((capacity, rate)) = crystal(&stack.item().id(host)) else { continue };
        let stored = value(stack.components().and_then(|data| data.as_nbt().get(&ENERGY_COMPONENT.into())));
        let plan = crystal_plan(stored, remaining, capacity, rate, deposit);
        if plan.moved == 0 { continue }
        stack.apply_components(&Compound::from([(ENERGY_COMPONENT.into(), Tag::Long(plan.stored_after))]))
            .map_err(|_| ())?;
        if !matches!(entity.set_item_slot(host, tx, slot, Some(stack)), Ok(true)) {
            return Err(());
        }
        remaining -= plan.moved;
        if remaining == 0 { break }
    }
    Ok(requested - remaining)
}

fn crystal_plan(stored: i64, amount: i64, capacity: i64, rate: i64, deposit: bool) -> crate::energy::EnergyTransfer {
    if !deposit {
        return deplete_buffer(stored, amount);
    }
    EnergyStorage { stored, capacity, max_receive: rate, max_extract: 0 }.receive(amount)
}

pub(crate) fn at(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<Ring> {
    let name = host.block_state_string(level.block_state(host, pos)?)?;
    let block = name.split('[').next()?;
    Ring::for_block(level, pos, block)
}

pub(super) fn external(host: &dyn ServerHost, side: BlockSide, block: &str) -> Option<Ring> {
    if !ENABLED.contains(&block) { return None }
    let name = host.block_state_string(side.level.block_state(host, side.pos)?)?;
    let inward = match property(&name, "facing")? {
        "up" => Direction::Up,
        "down" => Direction::Down,
        _ => return None,
    };
    if side.side == Some(inward) { return None }
    Ring::for_block(side.level, side.pos, block)
}

impl EnergyHandler for Ring {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 { regular(self.stored(host).unwrap_or(0)) }
    fn capacity(&self, _: &mut dyn ServerHost) -> u32 { regular(self.capacity) }
    fn insert(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        self.receive(host, i64::from(amount.min(i32::MAX as u32)), false).map_or(0, regular)
    }
    fn extract(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 { 0 }
}

impl LongEnergyReceiver for Ring {
    fn insert(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        self.receive(host, amount, zero_point)
    }
}

fn regular(energy: i64) -> u32 {
    energy.clamp(0, i64::from(i32::MAX)) as u32
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crystal_overflow_matches_the_java_asymmetric_limits() {
        assert_eq!(crystal_plan(100, 900, 1000, 150, true).moved, 150);
        assert_eq!(crystal_plan(900, 700, 1000, 150, false).moved, 700);
        assert_eq!(crystal_plan(950, 100, 1000, 150, true).moved, 50);
    }
}
