//! Adapt the original controller's outputEnergy path to a loaded Horizon level.
use mod_api::{
    BlockEntityRef, BlockSide, Compound, EnergyHandler, Host, HostTransaction, ITEM_ENERGY,
    ItemStack, LevelRef, ServerHost, Tag, Transaction,
};
use crate::dhd_crystals_generated as crystals;
use crate::energy::{EnergyStorage, TECH_ACCEPTS_ZERO_POINT, energy_to_target};
use crate::milky_way::power::LongEnergyReceiver;

use super::{Pos, panel_energy, ui};

pub(super) struct PanelEnergy {
    pub(super) side: BlockSide,
}

impl PanelEnergy {
    fn state(&self, host: &dyn ServerHost) -> Option<(BlockEntityRef, i64)> {
        let entity = host.block_entity(self.side.level, self.side.pos)?;
        Some((entity, panel_energy(&entity.data(host)?)))
    }
}

impl crate::pda::EnergyReading for PanelEnergy {
    fn true_amount(&self, host: &mut dyn ServerHost) -> Option<i64> {
        self.state(host).map(|(_,amount)|amount)
    }
}
impl EnergyHandler for PanelEnergy {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 {
        crate::pda::EnergyReading::true_amount(self,host).unwrap_or(0).clamp(0,i64::from(i32::MAX)) as u32
    }

    fn capacity(&self, _: &mut dyn ServerHost) -> u32 {
        ui::CAPACITY.clamp(0, i64::from(i32::MAX)) as u32
    }

    fn insert(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        LongEnergyReceiver::insert(self, host, i64::from(amount.min(i32::MAX as u32)), false)
            .unwrap_or(0) as u32
    }

    fn extract(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 {
        0
    }
}

impl LongEnergyReceiver for PanelEnergy {
    fn insert(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        if amount <= 0 || zero_point && !TECH_ACCEPTS_ZERO_POINT {
            return Ok(0);
        }
        let (entity, stored) = self.state(host).ok_or(())?;
        let received = buffer(stored).receive(amount);
        if received.moved > 0 {
            let saved = Compound::from([("energy".into(), Tag::Long(received.stored_after))]);
            if !matches!(entity.merge_data(host, saved), Ok(true)) {
                return Err(());
            }
        }
        Ok(received.moved)
    }
}

fn buffer(stored: i64) -> EnergyStorage {
    EnergyStorage { stored, capacity: ui::CAPACITY, max_receive: i64::from(ui::RECEIVE), max_extract: 0 }
}

pub(super) fn crystal_stacks(host: &dyn Host, entity: BlockEntityRef, data: &Compound) -> [Option<Compound>; ui::COUNT] {
    if migrated(data) {
        return std::array::from_fn(|i| entity.item_slot(host, i as u32).ok()??.to_nbt(host));
    }
    let mut slots = std::array::from_fn(|_| None);
    let inventory = data.get(&"crystal_inventory".into()).or_else(|| data.get(&"Inventory".into()));
    if let Some(Tag::Compound(inv)) = inventory && let Some(Tag::List(list)) = inv.get(&"Items".into()) {
        for entry in list {
            let Tag::Compound(item) = entry else {continue};
            let i = match item.get(&"Slot".into()) {
                Some(Tag::Int(i)) => *i,
                Some(Tag::Byte(i)) => i32::from(*i),
                _ => continue,
            };
            if let Some(slot) = slots.get_mut(i as usize) {
                *slot = Some(item.clone());
            }
        }
    }
    slots
}

fn crystal_id(item: &Compound) -> Option<String> {
    let Tag::String(id) = item.get(&"id".into())? else { return None };
    Some(id.to_string_lossy())
}

pub(super) fn crystals(host: &dyn Host, entity: BlockEntityRef, data: &Compound) -> [Option<String>; ui::COUNT] {
    crystal_stacks(host, entity, data).map(|stack| stack.as_ref().and_then(crystal_id))
}

pub(super) fn frequency(item: &Compound) -> Option<i32> {
    if crystals::communication_tier(&crystal_id(item)?).is_none() { return None }
    let Tag::Compound(components) = item.get(&"components".into())? else { return None };
    let Tag::Int(value) = components.get(&crystals::FREQUENCY_COMPONENT.into())? else { return None };
    Some(*value)
}

pub(super) fn migrated(data: &Compound) -> bool {
    matches!(data.get(&"sgjourney:ring_native_slots".into()), Some(Tag::Byte(1)))
}

pub(super) fn limits(host: &dyn Host, panel: BlockEntityRef, data: &Compound) -> [i64; 2] {
    let mut energy = [0; 2];
    let mut transfer = [0; 2];
    for item in crystals(host, panel, data).iter().flatten() {
        if let Some(tier) = crystals::energy_tier(item) {energy[tier] += 1}
        if let Some(tier) = crystals::transfer_tier(item) {transfer[tier] += 1}
    }
    ui::output_limits(energy, transfer, crate::crystal_settings::targets(false), crate::crystal_settings::transfer_rates(false))
}

pub(super) fn output(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, data: &Compound) {
    let Some(panel) = host.block_entity(level, pos) else {return};
    let [target, rate] = limits(host, panel, data);
    if target <= 0 || rate <= 0 { return }
    let Some((pos, _, _)) = crate::ring_route::linked_platform(host, level, pos) else {return};
    let Some(rings) = crate::ring_energy::at(host, level, pos) else {return};
    let Some(stored) = rings.stored(host) else {return};
    let needed = energy_to_target(target, stored, rate).clamp(0, i64::from(u32::MAX)) as u32;
    if needed == 0 { return }
    let native = migrated(data);
    let old_inventory = match data.get(&"energy_inventory".into()) {
        Some(Tag::Compound(inv)) => Some(inv),
        _ => None,
    };
    let old_slot = old_inventory.and_then(|inv| match inv.get(&"Items".into())? {
        Tag::List(items) => match items.as_slice() {
            [Tag::Compound(item)] if matches!(item.get(&"Slot".into()),Some(Tag::Int(0)|Tag::Byte(0))) => Some(item),
            _ => None,
        },
        _ => None,
    });
    let slot = ui::COUNT as u32;
    let stack = if native { panel.item_slot(host, slot).ok().flatten() } else { old_slot.and_then(|s| ItemStack::from_nbt(host,s)) };
    let _: Result<(),()> = host.transaction(|host, tx| {
        // Java prefers a cell with stored energy and otherwise draws on the controller's own buffer.
        let mut sourced = None;
        if let Some(stack) = stack {
            let scratch = host.scratch_slots(tx,stack).map_err(|_| ())?.ok_or(())?;
            if let Some(cell) = scratch.capability(host,&ITEM_ENERGY) && cell.amount(host) > 0 {
                let amount = cell.extract(host,tx,needed);
                if amount == 0 || amount > needed {return Err(())}
                let (changed, spill) = host.scratch_take_slots(tx,&scratch).ok_or(())?;
                if spill.is_some() {return Err(())}
                if native {
                    if !matches!(panel.set_item_slot(host,tx,slot,changed), Ok(true)) {return Err(())}
                } else {
                    let mut inv = old_inventory.ok_or(())?.clone();
                    let list = if let Some(stack) = changed {
                        let mut item = stack.to_nbt(host).ok_or(())?;
                        item.insert("Slot".into(),old_slot.ok_or(())?.get(&"Slot".into()).ok_or(())?.clone());
                        vec![Tag::Compound(item)]
                    } else {vec![]};
                    inv.insert("Items".into(),Tag::List(list));
                    if !matches!(panel.merge_data(host, Compound::from([("energy_inventory".into(),Tag::Compound(inv))])),Ok(true)) {return Err(())}
                }
                sourced = Some(i64::from(amount));
            }
        }
        let sent = match sourced {
            Some(amount) => amount,
            None => {
                let energy = panel_energy(data);
                let sent = buffer(energy).deplete(i64::from(needed)).moved;
                if sent <= 0 {return Err(())}
                if !matches!(panel.merge_data(host, Compound::from([("energy".into(),Tag::Long(energy-sent))])),Ok(true)) {return Err(())}
                sent
            }
        };
        // Like Java, platform power goes through the ring's overflow crystals.
        // A refused native write rolls back the original source change.
        rings.receive_in_transaction(host, tx, sent).map(|_| ())
    });
}
