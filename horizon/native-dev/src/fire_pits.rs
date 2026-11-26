use mod_api::{
    BlockPart, EquipmentSlot, GameMode, Hand, InteractionResult, RandomSource, Registrar, ServerHost,
    SoundSource, UseItemOnEvent, UseWithoutItemEvent,
};

#[path = "fire_pits_generated.rs"]
mod generated;

enum Payment {
    Wear(i32),
    Consume(u32),
}

struct Igniter {
    lit: bool,
    item: &'static str,
    sound: &'static str,
    volume: f32,
    spread: f32,
    base: f32,
    flags: i32,
    payment: Payment,
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    for id in generated::BLOCKS {
        let key = registrar.block_key(id);
        registrar.block_part(key, FirePit);
    }
}

pub(crate) fn permits_placement(host: &dyn ServerHost, event: &mod_api::EntityPlaceEvent) -> bool {
    let Some(state) = host.block_state_string(event.state) else { return true };
    if !generated::BLOCKS.contains(&state.split('[').next().unwrap_or("")) { return true }
    let level = match event.placer {
        Some(entity) => entity.level(host),
        None => host.level(host.dimension()),
    };
    let p = event.pos;
    let Some(y) = p.y.checked_sub(1) else { return false };
    level.and_then(|level| level.block_face_sturdy(host, [p.x, y, p.z], mod_api::BlockFace::Up,
        mod_api::SupportType::Center)) == Some(true)
}

struct FirePit;

#[mod_api::horizon_part]
impl BlockPart for FirePit {
    fn use_item_on(&self, host: &mut dyn ServerHost, event: &mut UseItemOnEvent<'_>)
        -> Option<InteractionResult>
    {
        let click = event.click;
        let Some(stack) = click.stack else { return Some(InteractionResult::TryWithEmptyHand) };
        let item = stack.item().id(host);
        let state = host.block_state_string(event.state)?;
        let lit = crate::milky_way::property(&state, generated::FLAG)?.parse::<bool>().ok()?;
        let Some(rule) = generated::IGNITERS.iter().find(|rule| rule.item == item && rule.lit == lit) else {
            return Some(InteractionResult::Fail);
        };
        let player = host.player(click.player)?;
        let living = host.living(player.entity())?;
        let level = player.level(host)?;
        let creative = player.game_mode(host)? == GameMode::Creative;
        if !host.set_block_property_with(click.pos, generated::FLAG, "true", rule.flags) {
            return Some(InteractionResult::Fail);
        }
        if let Some(pitch) = level.with_random(host, |rng| rng.next_float() * rule.spread + rule.base) {
            let at = click.pos.map(|v| f64::from(v) + 0.5);
            let _ = level.play_sound(host, rule.sound, at, SoundSource::Blocks, rule.volume, pitch);
        }
        if !creative {
            match rule.payment {
                Payment::Wear(amount) => {
                    let slot = if click.hand == Hand::Off { EquipmentSlot::OffHand } else { EquipmentSlot::MainHand };
                    let _ = living.hurt_and_break(host, slot, amount);
                }
                Payment::Consume(amount) => {
                    let count = stack.count().saturating_sub(amount);
                    let remaining = if count > 0 {
                        let mut held = stack.clone();
                        held.set_count(count).ok()?;
                        Some(held)
                    } else {
                        None
                    };
                    let _ = living.set_hand_item(host, click.hand, remaining);
                }
            }
        }
        Some(InteractionResult::SuccessServer)
    }

    fn use_without_item(&self, host: &mut dyn ServerHost, event: &mut UseWithoutItemEvent<'_>)
        -> Option<InteractionResult>
    {
        let state = host.block_state_string(event.state)?;
        if crate::milky_way::property(&state, generated::FLAG) == Some("true") {
            host.set_block_property_with(event.click.pos, generated::FLAG, "false", generated::EXTINGUISH_FLAGS);
        }
        Some(InteractionResult::SuccessServer)
    }
}
