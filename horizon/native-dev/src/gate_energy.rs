//! Horizon capability projection of the six source-defined gate energy stores.
use mod_api::{
    BlockSide, BlockState, CapabilityKey, Compound, ENERGY, EnergyHandler, Host, LevelRef,
    Registrar, ServerHost, Tag, Transaction,
};

use crate::energy::{EnergyStorage, EnergyTransfer};
use super::{BASE, Pos, families, rubbing_base};

include!("gate_energy_generated.rs");

const BELOW_STABLE: &str = "sgjourney_below_stable_energy";

fn energy_value(data: &Compound) -> Option<i64> {
    match data.get(&ENERGY_KEY.into()) {
        Some(Tag::Long(value)) => Some(*value),
        Some(Tag::Int(value)) => Some(i64::from(*value)),
        None => Some(0),
        _ => None,
    }
}

pub(crate) fn sync_stability(data: &Compound, update: &mut Compound) {
    let below = WORMHOLE_STABILITY_ENERGY.is_some_and(|minimum| {
        energy_value(data).is_some_and(|stored| stored < minimum)
    });
    update.insert(BELOW_STABLE.into(), Tag::Byte(i8::from(below)));
}

pub(crate) fn below_stable_energy(data: &Compound) -> bool {
    matches!(data.get(&BELOW_STABLE.into()), Some(Tag::Byte(1)))
}

pub(crate) trait LongEnergyReceiver {
    fn insert(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()>;
}

pub(crate) const LONG_ENERGY: CapabilityKey<dyn LongEnergyReceiver> =
    CapabilityKey::new("sgjourney:long_energy");

struct GateBuffer {
    level: LevelRef,
    base: Pos,
    kind: &'static str,
}

impl GateBuffer {
    fn for_block(host: &dyn ServerHost, side: BlockSide, state: BlockState, kind: &'static str,
        is_base: bool) -> Option<Self>
    {
        let base = if is_base {
            side.pos
        } else {
            let state = host.block_state_string(state)?;
            if kind == BASE {
                rubbing_base(host, side.level, side.pos, &state)?
            } else {
                families::energy_base(&state, side.pos)?
            }
        };
        let buffer = Self { level: side.level, base, kind };
        buffer.stored(host)?;
        Some(buffer)
    }

    fn stored(&self, host: &dyn ServerHost) -> Option<(mod_api::BlockEntityRef, i64)> {
        let state = host.block_state_string(self.level.block_state(host, self.base)?)?;
        if state.split('[').next() != Some(self.kind) {
            return None;
        }
        let entity = host.block_entity(self.level, self.base)?;
        let data = entity.data(host)?;
        let stored = energy_value(&data)?;
        Some((entity, stored))
    }

    fn receive(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        let (entity, stored) = self.stored(host).ok_or(())?;
        let transfer = plan_receive(stored, amount, zero_point, ACCEPT_ZERO_POINT);
        if transfer.moved == 0 {
            return Ok(0);
        }
        write(host, entity, transfer.stored_after)?;
        Ok(transfer.moved)
    }
}

fn write(host: &mut dyn ServerHost, entity: mod_api::BlockEntityRef, value: i64) -> Result<(), ()> {
    let patch = Compound::from([(ENERGY_KEY.into(), Tag::Long(value))]);
    matches!(entity.merge_data(host, patch), Ok(true)).then_some(()).ok_or(())
}

fn gate_buffer(host: &dyn ServerHost, level: LevelRef, base: Pos) -> Option<GateBuffer> {
    let state = host.block_state_string(level.block_state(host, base)?)?;
    let kind = state.split('[').next()?;
    let kind = FAMILIES.iter().find_map(|&(id, _)| (kind == id).then_some(id))?;
    Some(GateBuffer { level, base, kind })
}

pub(crate) fn base_at_port(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<Pos> {
    let state = level.block_state(host, pos)?;
    let name = host.block_state_string(state)?;
    let id = name.split('[').next()?;
    let (base, is_base) = FAMILIES.iter().find_map(|&(base, ring)| {
        if id == base { Some((base, true)) }
        else if id == ring { Some((base, false)) }
        else { None }
    })?;
    GateBuffer::for_block(host, BlockSide { level, pos, side: None }, state, base, is_base)
        .map(|buffer| buffer.base)
}

pub(crate) fn stored_at(host: &dyn ServerHost, level: LevelRef, base: Pos) -> Option<i64> {
    gate_buffer(host, level, base)?.stored(host).map(|(_, value)| value)
}

pub(crate) fn receive_gate(host: &mut dyn ServerHost, level: LevelRef, base: Pos, amount: i64,
    zero_point: bool) -> Result<i64, ()>
{
    gate_buffer(host, level, base).ok_or(())?.receive(host, amount, zero_point)
}

pub(crate) fn charge_exact(host: &mut dyn ServerHost, level: LevelRef, base: Pos,
    cost: i64) -> Result<bool, ()>
{
    let (entity, stored) = gate_buffer(host, level, base).and_then(|buffer| buffer.stored(host))
        .ok_or(())?;
    let plan = crate::energy::deplete_buffer(stored, cost);
    if plan.moved != cost {
        return Ok(false);
    }
    if plan.moved > 0 {
        write(host, entity, plan.stored_after)?;
    }
    Ok(true)
}

fn plan_receive(stored: i64, amount: i64, zero_point: bool, accept_zero_point: bool) -> EnergyTransfer {
    if amount <= 0 || (zero_point && !accept_zero_point) {
        return EnergyTransfer { moved: 0, stored_after: stored };
    }
    EnergyStorage {
        stored,
        capacity: CAPACITY,
        max_receive: MAX_RECEIVE,
        max_extract: 0,
    }.receive(amount)
}

impl EnergyHandler for GateBuffer {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 {
        self.stored(host).map_or(0, |(_, value)| regular_energy(value))
    }

    fn capacity(&self, _: &mut dyn ServerHost) -> u32 {
        regular_energy(CAPACITY)
    }

    fn insert(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        self.receive(host, i64::from(amount.min(i32::MAX as u32)), false)
            .map_or(0, regular_energy)
    }

    fn extract(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 { 0 }
}

impl LongEnergyReceiver for GateBuffer {
    fn insert(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        self.receive(host, amount, zero_point)
    }
}

fn regular_energy(amount: i64) -> u32 {
    amount.clamp(0, i64::from(i32::MAX)) as u32
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    for &(base, ring) in FAMILIES {
        for (id, is_base) in [(base, true), (ring, false)] {
            let block = registrar.block_key(id);
            registrar.block_capability(&ENERGY, &block, move |host, side, state, _| {
                GateBuffer::for_block(host, side, state, base, is_base)
                    .map(|buffer| Box::new(buffer) as Box<dyn EnergyHandler>)
            });
            // Even with zero-point energy disabled, the registered sink rejects
            // it explicitly, just like Java's SGJourneyEnergy branch.
            registrar.block_capability(&LONG_ENERGY, &block, move |host, side, state, _| {
                GateBuffer::for_block(host, side, state, base, is_base)
                    .map(|buffer| Box::new(buffer) as Box<dyn LongEnergyReceiver>)
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gate_storage_accepts_a_long_transfer_without_the_external_int_limit() {
        let transfer = plan_receive(0, CAPACITY, true, true);
        assert_eq!(transfer.moved, CAPACITY.min(MAX_RECEIVE));
        assert_eq!(transfer.stored_after, transfer.moved);
        assert_eq!(regular_energy(transfer.moved), i32::MAX as u32);
        let remaining = plan_receive(CAPACITY - 3, 7, true, true);
        assert_eq!(remaining, EnergyTransfer { moved: 3, stored_after: CAPACITY });
    }

    #[test]
    fn the_client_gets_an_explicit_stable_value_when_a_gate_is_recharged() {
        let mut update = Compound::default();
        let minimum = WORMHOLE_STABILITY_ENERGY.expect("original default requires energy");
        let nbt = |stored| Compound::from([(ENERGY_KEY.into(), Tag::Long(stored))]);
        sync_stability(&nbt(minimum - 1), &mut update);
        assert!(below_stable_energy(&update));
        sync_stability(&nbt(minimum), &mut update);
        assert!(!below_stable_energy(&update));
        assert_eq!(update.get(&BELOW_STABLE.into()), Some(&Tag::Byte(0)));
    }

    #[test]
    fn disabled_zero_point_does_not_fall_back_to_regular_energy() {
        assert_eq!(plan_receive(3, 2, true, false), EnergyTransfer { moved: 0, stored_after: 3 });
        assert_eq!(plan_receive(3, 2, false, false), EnergyTransfer { moved: 2, stored_after: 5 });
        assert_eq!(plan_receive(3, -2, false, true), EnergyTransfer { moved: 0, stored_after: 3 });
    }
}
