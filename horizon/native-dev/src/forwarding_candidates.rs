//! Bind generated forwarding selection to the effective universe and gate registry.
use std::collections::{BTreeSet, VecDeque};

use mod_api::{LegacyRandom, LevelRef, RandomSource, ServerHost};

use crate::address::Address;
use crate::connection_rules::ConnectionRules;
use crate::gate_registry::{self, GateLocation, GateRegistry};
use crate::milky_way::{self, Pos};
use crate::universe;
use crate::wormhole::{self, call_forwarding};

pub(super) fn search(
    host: &dyn ServerHost,
    registry: &GateRegistry,
    sender: &GateLocation,
    primary: (LevelRef, Pos),
    connection_type: i32,
    server_tick: i32,
) -> Search {
    let (level, base) = primary;
    let region = universe::route_dimension(level.dimension_id());
    let region_id = region.as_ref().map(|region| &region.id);
    let ordered_galaxies = region.as_ref().filter(|region| region.galaxies.len() <= 1 || region.first_galaxy().is_some());
    let galaxies = ordered_galaxies.into_iter().flat_map(|region| &region.galaxies)
        .map(|galaxy| universe::regions_in_galaxy(galaxy).and_then(call_forwarding::java_region_order));
    let registry_dimensions = registry.listed_dimensions();
    let settings = universe::settings();
    let mut random = LegacyRandom::new(i64::from(server_tick));
    let mut order = VecDeque::new();
    let mut seen = BTreeSet::new();
    let _: Option<super::GateTarget> = call_forwarding::alternate(
        wormhole::gate_forwards(registry, host, level, base),
        connection_type == ConnectionRules::SYSTEM_WIDE,
        region_id,
        galaxies,
        |id| {
            let mut gates = Vec::new();
            for dimension in &registry_dimensions {
                if universe::route_dimension(dimension).is_some_and(|region| region.id == *id) {
                    gates.extend(registry.list(dimension).into_iter().flatten().map(|(pos, address)| {
                        (GateLocation { dimension: dimension.clone(), pos }, address)
                    }));
                }
            }
            let mut gates: Vec<_> = gates.into_iter().map(|(gate, address)| {
                let preference = registry.preference(&address);
                (gate, address, preference)
            }).collect();
            gates.sort_by(|(_, a, pa), (_, b, pb)| pa.compare(pb, settings).then_with(|| b.symbols().cmp(a.symbols())));
            gates.into_iter().map(|(gate, address, _)| (gate, address)).collect()
        },
        |(candidate, address)| {
            if candidate != sender
                && (candidate.dimension != level.dimension_id() || candidate.pos != base)
                && seen.insert(address.to_string())
            {
                order.push_back((candidate.clone(), address.clone()));
            }
            false
        },
        |bound| {
            let bound = i32::try_from(bound).expect("Java registry length fits an int");
            random.next_int_bound(bound).expect("positive registry length") as usize
        },
    );
    Search { order, awaiting: None }
}

pub(super) struct Search {
    order: VecDeque<super::GateTarget>,
    pub(super) awaiting: Option<GateLocation>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Probe {
    Skip,
    Load,
    Ready,
}

#[derive(Debug, Eq, PartialEq)]
pub(super) enum Candidate<T> {
    None,
    Load(T),
    Ready(T),
}

fn next<T: Clone>(ordered: &mut VecDeque<T>, mut probe: impl FnMut(&T) -> Probe) -> Candidate<T> {
    while let Some(candidate) = ordered.front() {
        match probe(candidate) {
            Probe::Skip => { ordered.pop_front(); }
            Probe::Load => return Candidate::Load(candidate.clone()),
            Probe::Ready => return Candidate::Ready(candidate.clone()),
        }
    }
    Candidate::None
}

impl Search {
    pub(super) fn skip_current(&mut self) {
        self.order.pop_front();
    }

    pub(super) fn next(
        &mut self, host: &dyn ServerHost, registry: &GateRegistry, connections: &super::Connections,
    ) -> Candidate<super::GateTarget> {
        next(&mut self.order, |(candidate, address)| {
            if registry.by_address(address).as_ref() != Some(candidate)
                || connections.contains(&candidate.dimension, candidate.pos)
                || !registry.preference(address).can_open_wormhole()
            {
                return Probe::Skip;
            }
            let Some(level) = host.level(&candidate.dimension) else { return Probe::Load };
            match milky_way::integrity(host, level, candidate.pos) {
                None => Probe::Load,
                Some(false) => Probe::Skip,
                Some(true) if call_forwarding::eligible(
                    gate_registry::has_address(host, level, candidate.pos, address),
                    false, false,
                    || milky_way::connected(host, level, candidate.pos),
                    || wormhole::gate_forwards(registry, host, level, candidate.pos),
                ) => Probe::Ready,
                Some(true) => Probe::Skip,
            }
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_cold_first_choice_stays_ahead_of_a_loaded_alternate_without_reshuffling() {
        let mut ordered = VecDeque::from([7, 2, 9]);
        let mut visited = Vec::new();
        assert_eq!(next(&mut ordered, |id| {
            visited.push(*id);
            if *id == 7 { Probe::Load } else { Probe::Ready }
        }), Candidate::Load(7));
        assert_eq!(visited, [7]);
        assert_eq!(next(&mut ordered, |_| Probe::Ready), Candidate::Ready(7));
    }

    #[test]
    fn a_rejected_loaded_candidate_leaves_the_remaining_java_order_intact() {
        let mut ordered = VecDeque::from([7, 2, 9]);
        assert_eq!(next(&mut ordered, |id| if *id == 7 { Probe::Skip } else { Probe::Load }), Candidate::Load(2));
        assert_eq!(ordered, [2, 9]);
        assert_eq!(next(&mut ordered, |_| Probe::Skip), Candidate::None);
        assert!(ordered.is_empty());
    }
}
