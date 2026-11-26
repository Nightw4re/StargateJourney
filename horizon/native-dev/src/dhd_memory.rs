//! Persist CrystalDHDEntity.onDialAttempt into the original item components.
use mod_api::{LevelRef, ServerHost};

use crate::{connection_rules::ConnectionRules, crystal_memory as memory, milky_way::Pos, universe};

include!("dhd_memory_generated.rs");

#[path="stargate_policy.rs"] pub(crate) mod policy;

pub(super) fn denies_system_wide(kind:i32)->bool {
    ConnectionRules::rejects_system_wide_dial(policy::system(),kind==ConnectionRules::SYSTEM_WIDE)
}

#[cfg(test)]mod system_tests{
    use super::*;
    #[test]fn java_rejects_only_system_wide_connections_when_disabled(){
        assert!(ConnectionRules::rejects_system_wide_dial(false,true));
        for (enabled,system) in [(true,true),(true,false),(false,false)] {
            assert!(!ConnectionRules::rejects_system_wide_dial(enabled,system));
        }
    }
}

pub(super) fn connection_type(from: &str, to: &str) -> i32 {
    let same_dimension = from == to;
    let regions = universe::route_dimension(from)
        .zip(universe::route_dimension(to));
    let same_region = regions.as_ref().is_some_and(|(a, b)| a.id == b.id);
    let common_galaxy = regions.is_some_and(|(a, b)| a.shares_galaxy(&b));
    ConnectionRules::connection_type(same_dimension, same_region, common_galaxy)
}

pub(super) fn success(connection_type: i32) -> i32 {
    match connection_type {
        ConnectionRules::SYSTEM_WIDE => OK_SYSTEM_WIDE,
        ConnectionRules::INTERSTELLAR => OK_INTERSTELLAR,
        _ => OK_DEFAULT,
    }
}

pub(super) fn record<T: Copy + Into<i32>>(
    host: &mut dyn ServerHost, level: LevelRef, dhd: impl Into<Option<Pos>>, symbols: &[T], feedback: i32,
) {
    let Some(dhd)=dhd.into() else{return};
    let Some(time) = level.game_time(host) else {return};
    let symbols: Vec<i32> = symbols.iter().copied().map(Into::into).collect();
    let entry = memory::gate_result(time,RESULT,FEEDBACK,&symbols,feedback);
    if memory::record_history(host,level,dhd,SLOTS,entry).is_err() {
        eprintln!("Stargate Journey: could not persist the DHD dial history at {dhd:?}");
    }
}
