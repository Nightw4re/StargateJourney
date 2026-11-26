//! Bridge the Java block item's post-merge setup and the fuel handler's saved NBT.
use super::*;

const ENTITY_DATA: &str = "minecraft:block_entity_data";

fn initial_inventory() -> Compound {
    Compound::from([("Size".into(), Tag::Int(ROD_SLOTS)), ("Items".into(), Tag::List(Vec::new()))])
}

fn changes(defaults: &Compound, incoming: &Compound) -> bool {
    incoming.iter().any(|(key, value)| match (defaults.get(key), value) {
        (Some(Tag::Compound(base)), Tag::Compound(patch)) => changes(base, patch),
        (old, new) => old != Some(new),
    })
}

fn changes_new_generator(data: &Compound) -> bool {
    let defaults = Compound::from([
        (SAVED_ENERGY.into(), Tag::Long(0)),
        (PROGRESS.into(), Tag::Int(0)),
        (ROD_INVENTORY.into(), Tag::Compound(initial_inventory())),
    ]);
    changes(&defaults, data)
}

fn component(host: &dyn Host, stack: &ItemStack, key: &str) -> Option<Tag> {
    if let Some(components) = stack.components() {
        let patch = components.as_nbt();
        if let Some(value) = patch.get(&key.into()) { return Some(value.clone()) }
        if patch.contains_key(&format!("!{key}").as_str().into()) { return None }
    }
    host.item_default_component(stack.item(), key)
}

pub(super) fn freeze_rod(host: &dyn Host, entity: BlockEntityRef) -> Option<Compound> {
    let mut saved = initial_inventory();
    if let Some(rod) = entity.item_slot(host, 0).ok()? {
        let mut item = rod.to_nbt(host)?;
        item.insert("Slot".into(), Tag::Int(0));
        saved.insert("Items".into(), Tag::List(vec![Tag::Compound(item)]));
    }
    Some(saved)
}

fn rod_record(data: &Compound) -> Option<Option<&Compound>> {
    let Tag::List(entries) = data.get(&"Items".into())? else { return None };
    // NeoForge reads the last valid entry for each slot. Missing entries clear it.
    let mut rod = None;
    for entry in entries {
        let Tag::Compound(item) = entry else { continue };
        if matches!(item.get(&"Slot".into()), Some(Tag::Int(0) | Tag::Byte(0))) {
            rod = Some(item);
        }
    }
    Some(rod)
}

fn import_rod(host: &mut dyn ServerHost, tx: &Transaction, entity: BlockEntityRef,
              record: Option<&Compound>, overwrite: bool) -> Result<(), ()> {
    let stack = record.map(|item| ItemStack::from_nbt(host, item).ok_or(())).transpose()?;
    let current = entity.item_slot(host, 0).map_err(|_| ())?;
    // New drops also carry the native container snapshot. A matching slot has
    // already been restored by BlockItem and must not be inserted a second time.
    let same = match (&current, &stack) {
        (Some(a), Some(b)) => a.count() == b.count() && a.is_stackable_with(b),
        (None, None) => true,
        _ => false,
    };
    if !same && current.is_some() && !overwrite {
        return Err(());
    }
    if !same && !entity.set_item_slot(host, tx, 0, stack).map_err(|_| ())? {
        return Err(());
    }
    // The native slot is authoritative after this transaction. Remove the legacy
    // copy so consuming or extracting the rod cannot resurrect it on a chunk reload.
    let mut snapshot = entity.data(host).ok_or(())?;
    if snapshot.remove(&ROD_INVENTORY.into()).is_some()
        && !entity.replace_data(host, snapshot).map_err(|_| ())? {
        return Err(());
    }
    Ok(())
}

pub(super) fn load(host: &mut dyn ServerHost, entity: BlockEntityRef) {
    let Some(snapshot) = entity.data(host) else { return };
    let Some(Tag::Compound(inventory)) = snapshot.get(&ROD_INVENTORY.into()) else { return };
    let Some(record) = rod_record(inventory) else { return };
    let _ = host.transaction(|host, tx| import_rod(host, tx, entity, record, false));
}

fn restored_values(data: Option<&Compound>, charge: Option<i64>, previous: (i32, i64)) -> (i32, i64) {
    let saved_energy = data.and_then(|n| n.get(&SAVED_ENERGY.into())).and_then(|n| match n {
        Tag::Long(value) => Some(*value),
        _ => None,
    });
    let progress = data.and_then(|n| n.get(&PROGRESS.into())).and_then(|n| match n {
        Tag::Int(value) => Some(*value),
        _ => None,
    });
    (progress.unwrap_or(previous.0), charge.or(saved_energy).unwrap_or(previous.1))
}

pub(super) struct GeneratorItem(pub(super) Device);

#[mod_api::horizon_part]
impl ItemPart for GeneratorItem {
    fn on_block_placed_by(&self, host: &mut dyn ServerHost, event: &mut mod_api::OnBlockPlacedByEvent<'_>) {
        let charged = match component(host, event.stack, crate::energy::ENERGY_COMPONENT) {
            Some(Tag::Long(value)) => Some(value),
            _ => None,
        };
        let data = match component(host, event.stack, ENTITY_DATA) {
            Some(Tag::Compound(data)) if setup_after_java_merge(changes_new_generator(&data)) => Some(data),
            Some(_) => return,
            None => None,
        };
        if data.is_none() && charged.is_none() { return }
        let Some(level) = host.level(host.dimension()) else { return };
        let Some(entity) = host.block_entity(level, event.pos) else { return };
        let Some((initial_progress, initial_energy)) = self.0.values(host, entity) else { return };
        let data = data.as_ref();
        let (progress, energy) = restored_values(data, charged, (initial_progress, initial_energy));
        let rod = data.and_then(|n| n.get(&ROD_INVENTORY.into()))
            .and_then(|n| if let Tag::Compound(c) = n { rod_record(c) } else { None });
        let _: Result<(), ()> = host.transaction(|host, tx| {
            if let Some(record) = rod {
                import_rod(host, tx, entity, record, true)?;
            }
            Device::save(host, entity, progress, energy)
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_or_equal_java_data_does_not_run_post_merge_setup() {
        let mut patch = Compound::from([(SAVED_ENERGY.into(), Tag::Long(0))]);
        assert!(!changes_new_generator(&patch));
        patch.insert(ROD_INVENTORY.into(), Tag::Compound(Compound::from([("Size".into(), Tag::Int(ROD_SLOTS))])));
        assert!(!changes_new_generator(&patch));
        patch.insert("id".into(), Tag::String(DEVICES[0].entity.into()));
        assert!(changes_new_generator(&patch));
    }

    #[test]
    fn post_merge_component_overrides_stored_energy_and_retains_reaction_progress() {
        let saved = Compound::from([(SAVED_ENERGY.into(), Tag::Long(20)), (PROGRESS.into(), Tag::Int(8))]);
        assert_eq!(restored_values(Some(&saved), Some(i64::MAX), (1, 0)), (8, i64::MAX));
        assert_eq!(restored_values(Some(&saved), None, (1, 0)), (8, 20));
        assert_eq!(restored_values(None, Some(730), (0, 0)), (0, 730));
        assert_eq!(restored_values(None, None, (4, 19)), (4, 19));
    }

    #[test]
    fn original_single_slot_inventory_preserves_components_and_uses_last_entry() {
        let mut inventory = initial_inventory();
        assert_eq!(rod_record(&inventory), Some(None));
        let rod = |fuel| Compound::from([
            ("id".into(), Tag::String(ROD.into())), ("Slot".into(), Tag::Int(0)),
            ("components".into(), Tag::Compound(Compound::from([(FUEL.into(), Tag::Int(fuel))]))),
        ]);
        let last = rod(14);
        inventory.insert("Items".into(), Tag::List(vec![
            Tag::Compound(rod(84)), Tag::Compound(last.clone()),
            Tag::Compound(Compound::from([("Slot".into(), Tag::Int(2))])),
        ]));
        assert_eq!(rod_record(&inventory), Some(Some(&last)));
    }
}
