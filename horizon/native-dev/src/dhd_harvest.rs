//! The Java DHD drops a single block item carrying both inventories and its energy.
use mod_api::{
    BlockEntityRef, BlockUpdateFlags, Compound, GameMode, Host, HostTransaction, Identifier,
    ItemStack, OnDestroyedByPlayerEvent, ServerHost, Tag,
};

use super::generated_loadout::{self, CRYSTAL_INVENTORY, ENERGY_INVENTORY, HARVEST_PERMISSION, PROTECTED_KEY, SAVED_FIELDS};

fn protected(data: &Compound) -> bool {
    matches!(data.get(&PROTECTED_KEY.into()), Some(Tag::Byte(1)))
        || crate::generated_gate_links::is_protected_dhd(data)
}

fn inventory(
    host: &dyn Host, entity: BlockEntityRef, offset: u32, count: u32,
) -> Option<Compound> {
    let mut entries = Vec::new();
    for index in 0..count {
        if let Some(stack) = entity.item_slot(host, offset + index).ok()? {
            let mut item = stack.to_nbt(host)?;
            item.insert("Slot".into(), Tag::Int(index.try_into().ok()?));
            entries.push(Tag::Compound(item));
        }
    }
    Some(Compound::from([
        ("Size".into(), Tag::Int(count.try_into().ok()?)),
        ("Items".into(), Tag::List(entries)),
    ]))
}

fn freeze_contents(host: &dyn Host, entity: BlockEntityRef, block: &str, entity_id: &str,
                   crystal_slots: u32, total_slots: u32) -> Option<ItemStack> {
    let data = entity.data(host)?;
    let mut saved = Compound::from([("id".into(), Tag::String(entity_id.into()))]);
    for &field in SAVED_FIELDS {
        if let Some(value) = data.get(&field.into()) {
            saved.insert(field.into(), value.clone());
        }
    }
    if protected(&data) {
        saved.insert(PROTECTED_KEY.into(), Tag::Byte(1));
    }
    let energy_slots = total_slots.checked_sub(crystal_slots)?;
    saved.insert(CRYSTAL_INVENTORY.into(), Tag::Compound(inventory(host, entity, 0, crystal_slots)?));
    saved.insert(ENERGY_INVENTORY.into(), Tag::Compound(inventory(host, entity, crystal_slots, energy_slots)?));
    let mut stack = ItemStack::new(host.item_key(&Identifier::parse(block).ok()?)?, 1)?;
    stack.apply_components(&Compound::from([
        ("minecraft:block_entity_data".into(), Tag::Compound(saved)),
    ])).ok()?;
    Some(stack)
}

pub(super) fn remove(
    host: &mut dyn ServerHost, event: &OnDestroyedByPlayerEvent<'_>,
    block: &str, crystal_slots: u32, slot_count: u32,
) -> Option<()> {
    let player = host.player(event.player)?;
    let level = player.level(host)?;
    let entity = host.block_entity(level, event.pos)?;
    let data = entity.data(host)?;
    let required = crate::protected_explosions::required(block,HARVEST_PERMISSION);
    if required != 0 && protected(&data)
        && player.permission_level(host).is_none_or(|level| level < required)
    {
        return None;
    }
    let air = host.block_state_id("minecraft:air")?;
    let entity_id = generated_loadout::entity_id(block)?;
    let creative = player.game_mode(host)? == GameMode::Creative;
    let flags = BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS
        | BlockUpdateFlags::SKIP_BLOCK_ENTITY_SIDE_EFFECTS;
    host.transaction(|host, _| -> Result<(), ()> {
        if !creative {
            let data = entity.data(host).ok_or(())?;
            generated_loadout::on_load(host, level, event.pos, &data, block, crystal_slots, slot_count)?;
            let stack = freeze_contents(host, entity, block, entity_id, crystal_slots, slot_count).ok_or(())?;
            let [x, y, z] = event.pos.map(|coord| f64::from(coord) + 0.5);
            if level.spawn_item(host, x, y, z, stack, 10).ok().flatten().is_none() {
                return Err(());
            }
        }
        if !matches!(level.set_block(host, event.pos, air, flags), Ok(true)) {
            return Err(());
        }
        Ok(())
    }).ok()
}
