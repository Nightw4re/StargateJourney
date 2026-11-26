//! Physical hits during the forming vortex, for vanilla living entities with LivingEntity.kill.
use mod_api::{GameMode, LevelRef, ServerHost, StatType};
include!("kawoosh_living_generated.rs");

fn bounds(center: [f64;3], across: [i32;3], up: [i32;3], front: [i32;3], depth: f64) -> [[f64;3];2] {
    let corner = |offset:[f64;2], distance:f64| std::array::from_fn(|i|
        center[i] + f64::from(across[i])*offset[0] + f64::from(up[i])*offset[1] + f64::from(front[i])*distance);
    [corner(BACK,0.), corner(FRONT,depth)]
}

fn standard_kill(id:&str) -> bool {
    id.starts_with("minecraft:") && !matches!(id, "minecraft:ender_dragon" | "minecraft:armor_stand")
}

fn hit(mut hurt: impl FnMut(&str, f32) -> Option<bool>) {
    for damage in LIVING_DAMAGE {
        let _ = hurt(damage, f32::MAX);
    }
}

pub(super) fn apply(host:&mut dyn ServerHost, level:LevelRef, center:[f64;3], across:[i32;3], up:[i32;3], front:[i32;3], tick:usize) {
    let Some(&depth) = FRONTS.get(tick) else { return };
    let [a,b] = bounds(center,across,up,front,depth);
    let Some(entities) = level.entities_in(host,a,b) else { return };
    for entity in entities {
        let Some(living) = host.living(entity) else { continue };
        let Some(kind) = entity.kind(host).map(|key| key.id(host)) else { continue };
        if !standard_kill(&kind) || host.entity_type_in_tag(&kind, IMMUNE) || living.alive(host) != Some(true) { continue; }
        if kind == "minecraft:player" {
            let Some(player) = entity.uuid(host).and_then(|id| host.player(id)) else { continue };
            match player.game_mode(host) {
                Some(GameMode::Creative) | None => continue,
                _ => {}
            }
            let _ = player.award_stat(host, StatType::Custom, STAT, 1);
        }
        // LivingEntity.kill makes a second hurt call even if the first was vetoed.
        hit(|damage, amount| entity.hurt(host, damage, amount, None, None));
    }
}
