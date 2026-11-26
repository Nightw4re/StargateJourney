//! Ordered stack contributions from the original Java displayItems callbacks.
use mod_api::{BuildCreativeModeTabContentsEvent, ClientHost, Compound, Host, Identifier, ItemStack, Tag};

#[path="creative_settings.rs"]
mod settings;
use settings::{ClientSettings, OptionSpec};

enum Guard { Always, Upgrades, Variants }
enum Entry {
    Plain(&'static str),
    Entity(&'static str, Tag),
    Fuel(bool, &'static str),
    Ring(&'static str, &'static str, &'static str),
    Shield(&'static str),
    Rod(&'static str),
    Syringe(&'static str),
    Upgrade(&'static str),
    VariantCatalog,
}
include!("creative_tabs_generated.rs");

pub(crate) fn common_value(host:&dyn Host,key:&str)->i64 {
    ClientSettings::load(host).value(key)
}

pub(crate) fn stack(host: &dyn Host, id: &str) -> Option<ItemStack> {
    ItemStack::new(host.item_key(&Identifier::parse(id).ok()?)?, 1)
}

use std::sync::atomic::{AtomicU8,Ordering};
static BAR_DISABLED:AtomicU8=AtomicU8::new(2);
fn update_bar(settings:&ClientSettings) -> bool {
    let disabled=settings.value(ENERGY_BAR_KEY)!=0;
    BAR_DISABLED.store(u8::from(disabled),Ordering::Relaxed);
    disabled
}
pub(crate) fn energy_bar_disabled(host:&dyn Host)->bool {
    match BAR_DISABLED.load(Ordering::Relaxed) {
        0=>false, 1=>true, _=>update_bar(&ClientSettings::load(host)),
    }
}
pub(crate) fn clear_client(){ BAR_DISABLED.store(2,Ordering::Relaxed); }

pub(crate) fn build(host: &dyn ClientHost, event: &mut BuildCreativeModeTabContentsEvent<'_>) {
    if !contributes(event.tab, event.has_permissions) { return; }
    let settings = ClientSettings::load(host);
    update_bar(&settings);
    for (guard, entry) in rows(event.tab, event.has_permissions, &settings) {
        match guard {
            Guard::Upgrades if settings.value(UPGRADE_KEY) == 0 => continue,
            Guard::Variants if settings.value(VARIANT_KEY) == 0 => continue,
            _ => {}
        }
        let created = match entry {
            Entry::Plain(id) => stack(host, id),
            Entry::Entity(id, data) => stack(host, id).and_then(|mut value| {
                value.apply_components(&Compound::from([("minecraft:block_entity_data".into(), data)])).ok()?;
                Some(value)
            }),
            Entry::Fuel(cell, fluid) => i32::try_from(settings.value(VIAL_KEY)).ok().and_then(|capacity|
                crate::energy_items::creative_fuel(host, cell, fluid, capacity)),
            Entry::Ring(id, field, key) => i32::try_from(settings.value(VIAL_KEY)).ok().and_then(|vial|
                crate::energy_items::creative_ring(host, id, field, settings.value(key), vial)),
            Entry::Shield(key) => u32::try_from(settings.value(key)).ok().and_then(|capacity|
                crate::personal_shield::creative_stack(host, capacity)),
            Entry::Rod(key) => i32::try_from(settings.value(key)).ok().and_then(|capacity|
                crate::naquadah_generators::creative_rod(host, capacity)),
            Entry::Syringe(id) => crate::ata::creative_stack(host, id),
            Entry::Upgrade(id) => crate::milky_way::upgrade::creative_stack(host, id),
            Entry::VariantCatalog => {
                crate::milky_way::variants::creative(host,event);
                continue;
            }
        };
        if let Some(value) = created { event.items.push(value); }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generated_dhd_and_operator_dhd_have_different_contents() {
        let dhd = |tab, operator| rows(tab,operator,&ClientSettings::default()).into_iter().find_map(|(_,entry)| {
            if let Entry::Entity("sgjourney:milky_way_dhd",Tag::Compound(data)) = entry { Some(data) } else { None }
        }).unwrap();
        let normal = dhd("sgjourney:stargate_stuff",false);
        let setup = dhd("minecraft:op_blocks",true);
        assert!(normal.iter().any(|(_, v)| matches!(v,Tag::Compound(c) if matches!(c.get(&"Items".into()),Some(Tag::List(slots)) if slots.len()>1))));
        assert_eq!(setup.get(&"generation_step".into()), Some(&Tag::Byte(2)));
        assert!(!normal.contains_key(&"generation_step".into()));
        assert!(rows("minecraft:op_blocks",false,&ClientSettings::default()).is_empty());
        assert!(rows("minecraft:ingredients",true,&ClientSettings::default()).is_empty());
    }

    #[test]
    fn bare_material_precedes_ingot_and_transporter_factories_stay_in_blocks() {
        let material = rows("sgjourney:stargate_items",false,&ClientSettings::default());
        assert!(matches!(material.first(),Some((Guard::Always,Entry::Plain("sgjourney:raw_naquadah")))));
        assert!(!material.iter().any(|(_,e)|matches!(e,Entry::Ring(..))));
        let blocks=rows("sgjourney:stargate_blocks",false,&ClientSettings::default());
        assert_eq!(blocks.iter().filter(|(_,e)|matches!(e,Entry::Ring(..))).count(),3);
    }
}
