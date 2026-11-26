//! Join the cancellable Horizon strike with its confirmed full-precision game event.
use std::collections::BTreeSet;
use std::sync::Mutex;

use crate::milky_way::{power, Pos};
use mod_api::{Direction, LevelRef, LightningStrikeEvent, ServerHost, VanillaGameEventEvent};

include!("gate_lightning_generated.rs");

fn java_round(value: f64) -> i32 {
    // Math.round(double) returns a long and resolves halfway values toward +infinity.
    let fraction = value.fract();
    let rounded = if fraction >= 0.5 {
        value.trunc() + 1.0
    } else if fraction < -0.5 {
        value.trunc() - 1.0
    } else {
        value.trunc()
    };
    rounded as i64 as i32
}

#[derive(Default)]
pub(crate) struct Strikes(Mutex<Option<(LevelRef, i64, Pos)>>);

impl Strikes {
    pub(crate) fn starting(&self, host: &dyn ServerHost, event: &LightningStrikeEvent<'_>) {
        let ticket = host.level(host.dimension()).and_then(|level| {
            (!event.cancelled).then_some((level, level.game_time(host)?, event.pos))
        });
        *self.0.lock().unwrap() = ticket;
    }

    pub(crate) fn confirmed(&self, host: &mut dyn ServerHost, event: &VanillaGameEventEvent<'_>) {
        if event.event != "minecraft:lightning_strike" || event.cause.is_some() || event.affected_state.is_some() {
            return;
        }
        let Some(level) = host.level(event.dimension) else { return };
        let Some(tick) = level.game_time(host) else { return };
        let key = (level, tick, event.pos.map(|v| v.floor() as i32));
        {
            let mut pending = self.0.lock().unwrap();
            if *pending != Some(key) { return }
            *pending = None;
        }
        // An event canceled for sculk listeners still came from a real spawned bolt.
        let bases = visit_gates(event.pos, |cell| power::base_at_port(host, level, cell));
        let charge = crate::cable_models::common_setting(LIGHTNING_SETTING).unwrap_or(LIGHTNING_ENERGY);
        for base in bases {
            let _ = power::receive_gate(host, level, base, charge, false);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn java_rounds_half_up_on_both_sides_of_zero() {
        assert_eq!([-1.5, -0.5000000000000001, -0.5, 0.49999999999999994, 0.5].map(java_round),
                   [-1, -1, 0, 0, 1]);
        assert_eq!(java_round(2_147_483_648.0), i32::MIN);
    }

    #[test]
    fn repeated_gate_parts_resolve_once_and_another_gate_is_included() {
        let mut checked = BTreeSet::new();
        let bases = visit_gates([-0.5, 64.5, 15.5], |cell| {
            checked.insert(cell);
            match cell {
                [0,64,16] | [0,65,16] => Some([0,61,16]),
                [1,64,16] => Some([4,61,16]),
                _ => None,
            }
        });
        assert_eq!(checked, BTreeSet::from([[0,64,16], [0,63,16], [0,65,16], [-1,64,16],
                                          [1,64,16], [0,64,15], [0,64,17]]));
        assert_eq!(bases, BTreeSet::from([[0,61,16], [4,61,16]]));
    }
}
