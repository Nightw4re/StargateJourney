//! Attach the original communication-crystal tooltip to each registered item variant.
use mod_api::{ClientHost, ItemPart, Registrar, Tag, Text, TooltipEvent};

use crate::{crystal_programming_generated::WRITABLE_CRYSTALS, dhd_crystals_generated as effects};

include!("crystal_tooltip_generated.rs");

pub(super) fn register(registrar: &mut dyn Registrar) {
    for &id in WRITABLE_CRYSTALS {
        if let Some(tier) = effects::communication_tier(id) {
            let item = registrar.item_key(id);
            registrar.item_part(item, CrystalTooltip(effects::COMMUNICATION_BONUSES[tier]));
        }
    }
}

struct CrystalTooltip(i32);

#[mod_api::horizon_part]
impl ItemPart for CrystalTooltip {
    fn tooltip(&self, _: &dyn ClientHost, event: &mut TooltipEvent<'_>) {
        let frequency = event.stack.components().and_then(|patch| {
            match patch.as_nbt().get(&effects::FREQUENCY_COMPONENT.into()) {
                Some(Tag::Int(number)) => Some(*number),
                _ => None,
            }
        });
        append_tooltip(event, frequency, self.0);
    }
}
