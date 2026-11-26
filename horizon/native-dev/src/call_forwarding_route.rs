//! Native wiring for the ordered Java dialing/receiving endpoint list.

#[path = "call_forwarding_generated.rs"]
mod java;

use std::collections::BTreeSet;
use std::ops::Range;

/// Endpoint zero is the sender. Receiving endpoints then follow in Java's
/// getDialedStargates order. The callbacks read the live receiver controller
/// and choose from the original receiver-list indices (zero-based).
pub(crate) fn exit(
    initial: usize,
    receiver_count: usize,
    living: bool,
    spectator: bool,
    mut forwarding: impl FnMut(usize) -> bool,
    mut choose: impl FnMut(Range<usize>) -> Option<usize>,
) -> Option<usize> {
    if receiver_count == 0 || initial > receiver_count {
        return None;
    }
    let mut destination = if initial == 0 { 1 } else { 0 };
    let mut visited = BTreeSet::new();
    while visited.insert(destination) {
        if !forwarding(destination) || !java::denies(living, spectator) {
            return Some(destination);
        }
        destination = if receiver_count > java::FIRST_ALTERNATE {
            let choices = java::FIRST_ALTERNATE..receiver_count;
            let chosen = choose(choices.clone()).filter(|index| choices.contains(index))?;
            chosen + 1
        } else {
            initial
        };
    }
    // A controller may be edited while a wormhole is open. Detect a return to an
    // already examined endpoint before applying position, damage or statistics.
    None
}

pub(crate) use java::{donor_allowed, donor_from, eligible};

pub(crate) fn drawer_enabled(mut contains: impl FnMut(u32, &str) -> bool) -> bool {
    let mut slots = java::DRAWER_SLOTS;
    slots.any(|slot| contains(slot, java::DRAWER_ITEM))
}

#[derive(Debug, Eq, PartialEq)]
pub(crate) enum Detach {
    Missing,
    Terminate,
    Remaining,
}

pub(crate) fn detach<T>(endpoints: &mut Vec<T>, index: usize) -> Detach {
    if index >= endpoints.len() {
        return Detach::Missing;
    }
    if java::terminates_on_remove(index == 0, endpoints.len() - 1) {
        return Detach::Terminate;
    }
    endpoints.remove(index);
    Detach::Remaining
}

// Java's gate and region loops both consume the same bounded RNG stream.
fn shuffle<T>(values: &mut [T], random: &mut impl FnMut(usize) -> usize) {
    for remaining in (2..=values.len()).rev() {
        values.swap(remaining - 1, random(remaining));
    }
}

pub(crate) fn alternate<R, G>(
    forwarding: bool,
    system_wide: bool,
    primary_region: Option<&R>,
    galaxies: impl IntoIterator<Item = Option<Vec<R>>>,
    mut gates: impl FnMut(&R) -> Vec<G>,
    mut accepts: impl FnMut(&G) -> bool,
    mut random: impl FnMut(usize) -> usize,
) -> Option<G> {
    let scope = java::scope(forwarding, primary_region.is_some(), system_wide)?;
    let mut in_region = |region: &R, random: &mut _| {
        let mut entries = gates(region);
        shuffle(&mut entries, random);
        entries.into_iter().find(&mut accepts)
    };
    match scope {
        java::Scope::Region => in_region(primary_region?, &mut random),
        java::Scope::Galaxies => {
            for regions in galaxies {
                let mut regions = regions?;
                shuffle(&mut regions, &mut random);
                for region in &regions {
                    if let Some(gate) = in_region(region, &mut random) {
                        return Some(gate);
                    }
                }
            }
            None
        }
    }
}

/// Stock Java galaxies start empty, and HashMap traverses its buckets in order.
/// A collision needs the insertion order, which is absent from imported saves.
pub(crate) fn java_region_order<R>(entries: Vec<(R, Vec<u8>)>) -> Option<Vec<R>> {
    let mut capacity = 16usize;
    while entries.len() > capacity - capacity / 4 {
        capacity = capacity.checked_mul(2)?;
    }
    let mut buckets = std::collections::BTreeMap::new();
    for (region, address) in entries {
        let hash = java::address_hash(&address);
        let bucket = ((hash ^ (hash >> 16)) as usize) & (capacity - 1);
        if buckets.insert(bucket, region).is_some() {
            return None;
        }
    }
    Some(buckets.into_values().collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn no_selection(_: Range<usize>) -> Option<usize> {
        panic!("route must not sample an alternate")
    }

    #[test]
    fn direct_and_reverse_travel_use_the_original_primary_and_sender() {
        assert_eq!(exit(0, 1, true, false, |_| false, no_selection), Some(1));
        assert_eq!(exit(1, 1, true, false, |_| false, no_selection), Some(0));
        assert_eq!(exit(2, 2, true, false, |_| false, no_selection), Some(0));
    }

    #[test]
    fn only_living_non_spectators_are_forwarded() {
        assert_eq!(exit(0, 2, false, false, |_| true, no_selection), Some(1));
        assert_eq!(exit(0, 2, true, true, |_| true, no_selection), Some(1));
    }

    #[test]
    fn a_forwarding_receiver_uses_the_original_alternate_range() {
        assert_eq!(
            exit(0, 2, true, false, |endpoint| endpoint == 1, |range| {
                assert_eq!(range, 1..2);
                Some(range.start)
            }),
            Some(2),
        );
        assert_eq!(
            exit(0, 2, true, false, |endpoint| endpoint == 1, |_| Some(0)),
            None,
        );
    }

    #[test]
    fn without_an_alternate_the_traveler_returns_to_its_entry() {
        assert_eq!(exit(0, 1, true, false, |endpoint| endpoint == 1, no_selection), Some(0));
        assert_eq!(exit(1, 1, true, false, |endpoint| endpoint == 0, no_selection), Some(1));
    }

    #[test]
    fn stale_controller_cycles_are_refused_without_a_transfer() {
        assert_eq!(exit(0, 1, true, false, |_| true, no_selection), None);
        assert_eq!(exit(0, 2, true, false, |endpoint| endpoint != 0, |_| Some(1)), None);
        assert_eq!(exit(2, 1, true, false, |_| false, no_selection), None);
    }

    #[test]
    fn removing_a_receiver_preserves_the_order_of_remaining_receivers() {
        let mut all = vec!["sender", "first", "second", "third"];
        assert_eq!(detach(&mut all, 1), Detach::Remaining);
        assert_eq!(all, ["sender", "second", "third"]);
        assert_eq!(detach(&mut all, 2), Detach::Remaining);
        assert_eq!(detach(&mut all, 2), Detach::Missing);
        assert_eq!(detach(&mut all, 1), Detach::Terminate);
        assert_eq!(detach(&mut all, 0), Detach::Terminate);
        assert_eq!(all, ["sender", "second"]);
    }

    #[test]
    fn only_the_original_region_is_searched_for_a_system_wide_call() {
        let mut reads = Vec::new();
        let selected = alternate(true, true, Some(&"local"), [Some(vec!["remote"])], |region| {
            reads.push(*region);
            vec![1, 2, 3]
        }, |gate| *gate != 3, |_| 0);
        assert_eq!(selected, Some(2));
        assert_eq!(reads, ["local"]);
        assert_eq!(alternate(false, false, Some(&"local"), [Some(vec!["remote"])],
            |_| panic!("no region lookup"), |_: &i32| false, |_| 0), None);
    }

    #[test]
    fn galactic_search_shuffles_each_level_and_stops_at_the_first_eligible_gate() {
        let mut reads = Vec::new();
        let mut bounds = Vec::new();
        let selected = alternate(true, false, Some(&"home"),
            [Some(vec!["a", "b"]), Some(vec!["other"])], |region| {
                reads.push(*region);
                if *region == "b" { vec![10] } else { vec![20, 30, 40] }
            }, |gate| *gate > 10, |bound| { bounds.push(bound); 0 });
        assert_eq!(selected, Some(30));
        assert_eq!(bounds, [2, 3, 2]);
        assert_eq!(reads, ["b", "a"]);
    }

    #[test]
    fn galactic_order_follows_occupied_java_buckets_and_refuses_unknown_ties() {
        assert_eq!(java_region_order(vec![("first", vec![1]), ("second", vec![2])]),
                   java_region_order(vec![("second", vec![2]), ("first", vec![1])]));
        assert_eq!(java_region_order(vec![("first", vec![1]), ("second", vec![1, 0])]), None);
        let selected = alternate(true, false, Some(&"home"), [None, Some(vec!["later"])],
            |_| panic!("unknown Java scope must not skip to a later galaxy"), |_: &i32| true, |_| 0);
        assert_eq!(selected, None);
    }

    #[test]
    fn funding_stops_at_the_first_eligible_endpoint_and_can_resume_after_a_refusal() {
        let mut reads = Vec::new();
        assert_eq!(donor_from(0, 4, |endpoint| {
            reads.push(endpoint);
            endpoint == 2 || endpoint == 3
        }), Some(2));
        assert_eq!(reads, [0, 1, 2]);
        assert_eq!(donor_from(3, 4, |endpoint| endpoint == 3), Some(3));
        assert!(!donor_allowed(|| false, || panic!("original short circuit")));
        assert!(donor_allowed(|| true, || true));
    }

    #[test]
    fn drawer_reads_original_device_id_and_stops_at_first_device() {
        let mut reads = Vec::new();
        assert!(drawer_enabled(|slot, item| {
            assert_eq!(item, java::DRAWER_ITEM);
            reads.push(slot);
            slot == 3
        }));
        assert_eq!(reads, [1, 2, 3]);
        assert!(!drawer_enabled(|slot, _| slot == 0 || slot == 9));
    }

    #[test]
    fn eligibility_does_not_read_a_rejected_gate_or_a_busy_controller() {
        assert!(!eligible(false, false, false, || panic!(), || panic!()));
        assert!(!eligible(true, false, true, || panic!(), || panic!()));
        assert!(!eligible(true, false, false, || true, || panic!()));
        assert!(eligible(true, false, false, || false, || false));
    }
}

