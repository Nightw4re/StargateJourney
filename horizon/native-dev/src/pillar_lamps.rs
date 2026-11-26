use mod_api::{BlockFace, BlockUpdateFlags, ItemPart, ItemStack, OnBlockPlacedByEvent, Registrar, ServerHost, Tag};

use crate::pillar_lamps_generated::ITEMS;

pub(crate) fn register(registrar: &mut dyn Registrar) {
    for id in ITEMS {
        let item = registrar.item_key(id);
        registrar.item_part(item, LampPlacement);
    }
}

struct LampPlacement;

#[mod_api::horizon_part]
impl ItemPart for LampPlacement {
    fn on_block_placed_by(&self, host: &mut dyn ServerHost, event: &mut OnBlockPlacedByEvent<'_>) {
        // The template already set `lit` from adjacent power. The item component was
        // applied after that placement, so an explicit Java BlockStateTag axis wins.
        if has_axis_override(event.stack) {
            return;
        }
        let axis = match event.face {
            BlockFace::West | BlockFace::East => "x",
            BlockFace::Down | BlockFace::Up => "y",
            BlockFace::North | BlockFace::South => "z",
            _ => return,
        };
        let Some(level) = host.level(host.dimension()) else { return };
        let Some(state) = level.block_state(host, event.pos) else { return };
        if state.block() != event.state.block() {
            return;
        }
        let _ = host.set_block_property_with(event.pos, "axis", axis, BlockUpdateFlags::CLIENTS.bits());
    }
}

fn has_axis_override(stack: &ItemStack) -> bool {
    let Some(Tag::Compound(states)) = stack.components().and_then(|patch| patch.as_nbt().get(&"minecraft:block_state".into())) else {
        return false;
    };
    let Some(Tag::String(axis)) = states.get(&"axis".into()) else { return false };
    axis.to_string().is_ok_and(|axis| matches!(axis.as_str(), "x" | "y" | "z"))
}
