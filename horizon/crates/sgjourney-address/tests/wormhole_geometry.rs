//! Geometry and permissions from the Java source translated by build.rs.
#[allow(warnings)]
mod generated {
    include!(concat!(env!("OUT_DIR"), "/wormhole_rules.rs"));
}

use generated::WormholeRules as Rules;

#[test]
fn a_crossing_has_to_move_through_the_front_of_the_plane() {
    assert!(Rules::crosses_plane(0.5, -0.25, -0.75));
    for (before, after, motion) in [
        (-0.5, 0.25, 0.75), (0.5, 0.25, -0.25), (0.5, -0.25, 0.0),
        (0.0, -0.25, -0.25), (0.5, 0.0, -0.5),
    ] {
        assert!(!Rules::crosses_plane(before, after, motion));
    }
    let rim = Rules::INNER_RADIUS * Rules::INNER_RADIUS;
    assert!(!Rules::is_outside_opening(rim));
    assert!(Rules::is_outside_opening(rim + 0.0001));
}

#[test]
fn a_disabled_return_route_requires_both_an_exception_and_the_game_mode() {
    for enabled in [false, true] {
        for creative_only in [false, true] {
            for eligible in [false, true] {
                assert_eq!(Rules::allows_travel(enabled, creative_only, eligible),
                           enabled || (creative_only && eligible));
            }
        }
    }
}

#[test]
fn unequal_dimension_scales_transform_horizontal_coordinates_and_preserve_height() {
    let forward = Rules::distance_across_dimensions_sqr(1., 8., 80., 60., -40., 10., 64., -5.);
    let reverse = Rules::distance_across_dimensions_sqr(8., 1., 10., 64., -5., 80., 60., -40.);
    assert_eq!(forward, 16.);
    assert_eq!(reverse, forward);
    assert_eq!(Rules::distance_across_dimensions_sqr(1., 1., 0., 1., 2., 3., 5., 2.), 25.);
}

#[test]
fn both_current_bounds_center_and_motion_must_match_java_wormhole_entry() {
    let rim = Rules::INNER_RADIUS_SQR;
    assert!(Rules::can_enter_opening(rim, 0.2, -0.1, -0.3));
    assert!(!Rules::can_enter_opening(rim + 0.001, 0.2, -0.1, -0.3));
    assert!(!Rules::can_enter_opening(0., -0.2, 0.1, 0.3));
    assert!(!Rules::can_enter_opening(0., 0.2, 0., -0.2));
}
