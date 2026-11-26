use super::source;
use crate::energy::POWER_CELL_ITEM;
use crate::milky_way::Pos;
use mod_api::{
    BlockEntityRef, BlockPart, Compound, Host, HostTransaction, InteractionResult,
    ItemStack, LevelRef, MenuContainer, MenuPart, MenuSlotRulesEvent, ModContainer, Registrar,
    Screen, ServerHost, Tag, UseItemOnEvent, UseWithoutItemEvent,
};

pub(crate) const MIGRATED: &str = "sgjourney:ring_native_slots";

pub(crate) fn register(registrar: &mut dyn Registrar, block: &str) -> &'static str {
    let &(menu, texture) = source::MENUS.iter().find(|&&(menu, _)| menu == block)
        .expect("Missing original transport ring menu");
    let key = registrar.block_key(block);
    registrar.block_container(&key, ModContainer {
        slots: source::SLOTS.len(), menu: Some(menu.to_owned()), ..Default::default()
    });
    registrar.menu_part(menu, Slots);
    registrar.block_part(key, Drawer);
    texture
}

pub(crate) fn screen() -> Screen {
    Screen {
        width: 176., height: 166., slots: source::SLOTS.into_iter().map(Some).collect(),
        inventory_x: source::INVENTORY[0], inventory_y: source::INVENTORY[1],
        own_background: true, ..Default::default()
    }
}

struct Slots;
#[mod_api::horizon_part]
impl MenuPart for Slots {
    fn menu_slot_rules(&self, host: &dyn Host, event: &mut MenuSlotRulesEvent<'_>) {
        if event.container != MenuContainer::Main || event.slot >= source::SLOTS.len() { return }
        let id = event.stack.item().id(host);
        event.max_stack = event.max_stack.min(1);
        event.may_place &= match event.slot as u32 {
            0 => source::CENTER_ITEMS.contains(&id.as_str()),
            source::CELL_SLOT => id == POWER_CELL_ITEM,
            _ => source::CRYSTALS.contains(&id.as_str()),
        };
    }
}

struct Drawer;
#[mod_api::horizon_part]
impl BlockPart for Drawer {
    fn use_item_on(&self, host: &mut dyn ServerHost, e: &mut UseItemOnEvent<'_>) -> Option<InteractionResult> {
        Some(open(host,e.click.player,e.click.pos))
    }
    fn use_without_item(&self, host: &mut dyn ServerHost, e: &mut UseWithoutItemEvent<'_>) -> Option<InteractionResult> {
        Some(open(host,e.click.player,e.click.pos))
    }
}

fn open(host: &mut dyn ServerHost, uuid: u128, pos: Pos) -> InteractionResult {
    let Some(player) = host.player(uuid) else { return InteractionResult::Fail };
    let Some(level) = player.level(host) else { return InteractionResult::Fail };
    let Some(entity) = host.block_entity(level,pos) else { return InteractionResult::Fail };
    let Some(data) = entity.data(host) else { return InteractionResult::Fail };
    let protected = matches!(data.get(&"protected".into()),Some(Tag::Byte(1)));
    if protected && player.permission_level(host).is_none_or(|n| n < crate::protected_explosions::required_at(host,level,pos,source::PERMISSION)) {
        return InteractionResult::Fail
    }
    if migrate_slots(host,entity,&data,source::CELL_SLOT).is_err() { return InteractionResult::Fail }
    if matches!(player.open_menu(host,entity),Ok(true)) { InteractionResult::SuccessServer } else { InteractionResult::Fail }
}

pub(crate) fn migrate_slots(host: &mut dyn ServerHost, entity: BlockEntityRef, data: &Compound, cell_slot: u32) -> Result<(),()> {
    if matches!(data.get(&MIGRATED.into()),Some(Tag::Byte(1))) { return Ok(()) }
    // Keep exactly one inventory representation after importing an old save or a structure.
    host.transaction(|host,tx| {
        let mut update = Compound::from([(MIGRATED.into(),Tag::Byte(1))]);
        let crystals = if data.contains_key(&"crystal_inventory".into()) { "crystal_inventory" } else { "Inventory" };
        for (key,start,count) in [(crystals,0,cell_slot),("energy_inventory",cell_slot,1)] {
            let Some(raw) = data.get(&key.into()) else { continue };
            let Tag::Compound(inv) = raw else { return Err(()) };
            if let Some(tag) = inv.get(&"Items".into()) {
                let Tag::List(items) = tag else { return Err(()) };
                for tag in items {
                    let Tag::Compound(item) = tag else { return Err(()) };
                    let slot = match item.get(&"Slot".into()) {
                        Some(Tag::Byte(n)) => i32::from(*n),
                        Some(Tag::Int(n)) => *n,
                        _ => return Err(()),
                    };
                    let index = u32::try_from(slot).map_err(|_| ())?;
                    if index >= count { return Err(()) }
                    let slot = start + index;
                    if entity.item_slot(host,slot).map_err(|_| ())?.is_some() { return Err(()) }
                    let stack = ItemStack::from_nbt(host,item).ok_or(())?;
                    if !matches!(entity.set_item_slot(host,tx,slot,Some(stack)),Ok(true)) { return Err(()) }
                }
            }
            let mut cleared = inv.clone();
            cleared.insert("Items".into(),Tag::List(Vec::new()));
            update.insert(key.into(),Tag::Compound(cleared));
        }
        // Grow an empty native container before the initial sync (sparse SDK slots).
        if entity.item_slot(host,cell_slot).map_err(|_| ())?.is_none() {
            let stack = ItemStack::from_nbt(host,&Compound::from([("id".into(),Tag::String("minecraft:paper".into()))])).ok_or(())?;
            if !matches!(entity.set_item_slot(host,tx,cell_slot,Some(stack)),Ok(true)) ||
               !matches!(entity.set_item_slot(host,tx,cell_slot,None),Ok(true)) { return Err(()) }
        }
        if !matches!(entity.merge_data(host,update),Ok(true)) { return Err(()) }
        Ok(())
    })
}

pub(crate) fn load_structure_slots(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, cell_slot: u32) {
    let Some(entity) = host.block_entity(level, pos) else { return };
    let Some(data) = entity.data(host) else { return };
    if ["crystal_inventory", "energy_inventory", "Inventory"].iter().any(|key| data.contains_key(&(*key).into())) {
        let _ = migrate_slots(host, entity, &data, cell_slot);
    }
}
