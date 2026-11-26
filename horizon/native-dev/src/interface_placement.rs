//! Apply the original InterfaceBlockItem component setters after native placement.
use mod_api::{Compound, Host, ItemPart, ItemStack, OnBlockPlacedByEvent, ServerHost, Tag};
use super::{DEFAULT_TARGET, ENERGY_KEY, ITEM_PLACEMENT_FIELDS, INTERFACE_ITEM_TYPES, TARGET_KEY};

fn component(host:&dyn Host, stack:&ItemStack, key:&str) -> Option<Tag> {
    if let Some(patch)=stack.components().map(|c|c.as_nbt()) {
        if let Some(value)=patch.get(&key.into()) { return Some(value.clone()) }
        if patch.contains_key(&format!("!{key}").as_str().into()) { return None }
    }
    host.item_default_component(stack.item(),key)
}

fn setup_patch(mut component: impl FnMut(&str)->Option<Tag>) -> Compound {
    // Java compares saveWithoutMetadata from a freshly placed interface with its
    // merge. Only energy and target are serialized by the original classes.
    if let Some(data)=component("minecraft:block_entity_data") {
        let Tag::Compound(saved)=data else {return Compound::new()};
        let unchanged=saved.iter().all(|(key,value)| {
            (key==&ENERGY_KEY.into() && value==&Tag::Long(0)) ||
            (key==&TARGET_KEY.into() && value==&Tag::Long(DEFAULT_TARGET))
        });
        if unchanged {return Compound::new()}
    }
    ITEM_PLACEMENT_FIELDS.iter().filter_map(|&(source,destination)| {
        let value=component(source)?;
        matches!(value,Tag::Long(_)).then(||(destination.into(),value))
    }).collect()
}

/// Java setupBlockEntity only writes an AbstractInterfaceEntity. A callback can
/// run after another part changes the placed block, so check the live instance.
fn place(live_block: &str, entity_type: &str, patch: Compound, merge: impl FnOnce(Compound) -> bool) -> bool {
    let block = live_block.split('[').next().unwrap_or(live_block);
    !patch.is_empty() && INTERFACE_ITEM_TYPES.contains(&(block, entity_type)) && merge(patch)
}

pub(super) fn register(registrar: &mut dyn mod_api::Registrar) {
    for &(item, _) in INTERFACE_ITEM_TYPES {
        let key = registrar.item_key(item);
        registrar.item_part(key, InterfaceItem);
    }
}

struct InterfaceItem;
#[mod_api::horizon_part]
impl ItemPart for InterfaceItem {
    fn on_block_placed_by(&self, host:&mut dyn ServerHost, event:&mut OnBlockPlacedByEvent<'_>) {
        let patch=setup_patch(|key|component(host,event.stack,key));
        if patch.is_empty() { return }
        let Some(level)=host.level(host.dimension()) else {return};
        let Some(state) = level.block_state(host,event.pos).and_then(|state|host.block_state_string(state)) else {return};
        let Some(entity) = host.block_entity(level,event.pos) else {return};
        let Some(kind) = entity.kind(host).map(|kind|kind.id(host)) else {return};
        let _ = place(&state, &kind, patch, |patch| entity.merge_data(host,patch).unwrap_or(false));
    }
}
