//! Engine operations for the acceleration and fall rules translated from ForgeEvents.
use mod_api::{EntityRef, EntityTickPreEvent, GameMode, LevelRef, PlayerRef, ServerHost, Tag};

include!("parent_gravity_generated.rs");

pub(crate) fn active(dimension: &str) -> bool {
    crate::unity_growth::parent_gravity(dimension) != 0.0
}

fn fall_value(tag: Option<&Tag>) -> Option<f32> {
    match tag? {
        Tag::Double(bits) => Some(f64::from_bits(*bits) as f32),
        Tag::Float(bits) => Some(f32::from_bits(*bits)),
        _ => None,
    }
}

fn apply(host: &mut dyn ServerHost, level: LevelRef, entity: EntityRef, player: Option<PlayerRef>, gravity: f64) {
    let Some(day) = level.day_time(host) else { return };
    let Some(mut velocity) = entity.velocity(host) else { return };
    let (acceleration, fall_scale) = forces(day, gravity);
    for (axis, delta) in velocity.iter_mut().zip(acceleration) { *axis += delta }
    if acceleration.iter().any(|&value| value != 0.0) {
        let changed = match player {
            Some(player) => player.set_velocity(host, velocity),
            None => entity.set_velocity(host, velocity),
        };
        if !changed { return }
    }
    if fall_scale == 1.0 || host.living(entity).is_none() { return }
    // The pinned setter supports players and mobs. Capture the same current field
    // from saveWithoutId, preserving the original Java float multiplication.
    if fall_scale == 0.0 {
        let _ = entity.set_fall_distance(host, 0.0);
    } else if let Some(fall) = entity.nbt(host).and_then(|tag| fall_value(tag.get(&"fall_distance".into())))
        && fall != 0.0
    {
        let _ = entity.set_fall_distance(host, f64::from(fall * fall_scale));
    }
}

pub(crate) fn entity(host: &mut dyn ServerHost, event: &EntityTickPreEvent<'_>) {
    if event.cancelled { return }
    let gravity = crate::unity_growth::parent_gravity(event.dimension);
    if skip(gravity, false, false, false, false) || event.kind == "minecraft:player" { return }
    if let (Some(level), Some(entity)) = (host.level(event.dimension), host.entity(event.entity)) {
        apply(host, level, entity, None, gravity);
    }
}

pub(crate) fn player(host: &mut dyn ServerHost, player: PlayerRef) {
    let Some(level) = player.entity().level(host) else { return };
    let gravity = crate::unity_growth::parent_gravity(level.dimension_id());
    if gravity == 0.0 { return }
    let Some(mode) = player.game_mode(host) else { return };
    let Some(abilities) = player.abilities(host) else { return };
    let Some(gliding) = host.living(player.entity()).and_then(|l| l.is_gliding(host)) else { return };
    if !skip(gravity, mode == GameMode::Creative, abilities.flying, mode == GameMode::Spectator, gliding) {
        apply(host, level, player.entity(), Some(player), gravity);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn applies_to_walking_creative_and_skips_flight_and_spectating() {
        assert!(!skip(0.07, true, false, false, false));
        assert!(!skip(0.07, false, true, false, false));
        for flags in [(true, true, false, false), (false, false, true, false), (false, false, false, true)] {
            assert!(skip(0.07,flags.0,flags.1,flags.2,flags.3));
        }
        assert!(skip(0.0, false, false, false, false));
    }

    #[test]
    fn four_clock_quarters_and_nonnegative_vertical_pull() {
        for (day, expected, expected_fall) in [(0, [0.07,0.0], 1.0), (6000,[0.0,0.07],0.0),
            (12000,[-0.07,0.0],1.0), (18000,[0.0,0.0],2.0)] {
            let (v, f) = forces(day,0.07);
            assert!((v[0]-expected[0]).abs()<1e-12 && (v[1]-expected[1]).abs()<1e-12);
            assert_eq!((v[2],f),(0.0,expected_fall));
            assert_eq!(forces(day+24000,0.07),(v,f));
        }
        assert_eq!(fall_value(Some(&Tag::Double(2.25f64.to_bits()))), Some(2.25));
    }
}
