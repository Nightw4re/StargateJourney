//! Behavioral checks against the same translated Java rules packaged by Horizon.
#[allow(warnings)]
mod generated {
    include!(concat!(env!("OUT_DIR"), "/transporter_rules.rs"));
}
use generated::TransporterRules as Rules;

#[test]
fn partial_ids_are_valid_inputs_but_only_full_ids_select_a_device() {
    let length = i32::from(Rules::FULL_ID_LENGTH);
    for size in [0, length - 1] {
        assert!(Rules::accepts_id_length(size));
        assert!(!Rules::is_id_complete(size));
    }
    assert!(Rules::accepts_id_length(length));
    assert!(Rules::is_id_complete(length));
    assert!(!Rules::accepts_id_length(length + 1));
    assert!(!Rules::is_id_complete(length + 1));
    let lo = i32::from(Rules::MIN_SYMBOL);
    let hi = i32::from(Rules::MAX_SYMBOL);
    assert!(!Rules::accepts_symbol(lo - 1));
    assert!(Rules::accepts_symbol(lo));
    assert!(Rules::accepts_symbol(hi));
    assert!(!Rules::accepts_symbol(hi + 1));
}

#[test]
fn locality_precedes_relays_and_a_restricted_network_requires_a_shared_frequency() {
    for (dimension, region, galaxy, relay, expected) in [
        (true, true, true, true, Rules::DIMENSIONAL),
        (true, false, false, false, Rules::DIMENSIONAL),
        (false, true, false, true, Rules::SYSTEM_WIDE),
        (false, true, true, false, Rules::SYSTEM_WIDE),
        (false, false, true, false, Rules::NO_ROUTE),
        (false, false, false, false, Rules::NO_ROUTE),
        (false, false, true, true, Rules::RELAYED_INTERSTELLAR),
        (false, false, false, true, Rules::RELAYED_INTERGALACTIC),
    ] {
        assert_eq!(Rules::connection_type(dimension, region, galaxy, relay), expected);
    }
    for restricted in [true, false] {
        assert!(!Rules::network_restricted(restricted, false));
        assert_eq!(Rules::network_restricted(restricted, true), restricted);
    }
}

#[test]
fn discovery_includes_the_last_reachable_block() {
    let range = Rules::estimate_max_range(7000, 5000, 400, 2);
    assert_eq!(range, 10.0);
    assert!(Rules::within_discovery_range(100.0, range * range));
    assert!(!Rules::within_discovery_range(101.0, range * range));
    assert_eq!(Rules::estimate_max_range(4999, 5000, 400, 2), 0.0);
    assert_eq!(Rules::estimate_max_range(5000, 5000, 400, 2), 0.0);
    assert_eq!(Rules::estimate_max_range(0, 5000, 0, 2), f64::INFINITY);
}

#[test]
fn distance_charge_has_a_one_unit_floor_and_uses_java_rounding() {
    assert_eq!(Rules::distance_energy_cost(0.0, 400, 1), 1);
    assert_eq!(Rules::distance_energy_cost(200.0, 0, 1), 1);
    assert_eq!(Rules::distance_energy_cost(2.49, 2, 2), 2);
    assert_eq!(Rules::distance_energy_cost(2.5, 2, 2), 3);
    assert_eq!(Rules::total_energy_cost(5000, 3, 0), 5003);
    assert_eq!(Rules::total_energy_cost(5000, 3, 50000), 55003);
}
