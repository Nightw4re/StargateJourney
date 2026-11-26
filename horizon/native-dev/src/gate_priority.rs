//! Index metadata for Java's Stargate.compareTo and bilateral network checks.
use std::collections::BTreeSet;
use mod_api::{Compound, LevelRef, ServerHost, Tag};
use crate::{dhd_crystals, generated_gate_links, universe::NETWORK_DEFAULTS};
use crate::universe::{GATE_LEGACY_NETWORK, GATE_NETWORKS, GATE_RESTRICT_NETWORK, NetworkDefaults};
use crate::milky_way::Pos;
use crate::milky_way_generated::{DHD_LINK_DISTANCE, GATE_TIMES_OPENED_TAG};
use crate::dhd_ui_generated::DHD_THEMES;

pub(super) const PANEL_TAG: &str = "sgjourney:linked_dhd";
pub(super) const BASE_TAG: &str = "sgjourney:linked_base";

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct Preference {
    pub(super) panel: bool,
    pub(super) opened: i32,
    pub(crate) family: String,
    pub(crate) restricted: bool,
    pub(crate) networks: BTreeSet<i32>,
}

impl Default for Preference {
    fn default() -> Self {
        Self { family: crate::milky_way::BASE.into(), panel: false, opened: 0, restricted: false, networks: BTreeSet::from([NETWORK_DEFAULTS.milky_way_network]) }
    }
}

impl Preference {
    pub(crate) fn can_open_wormhole(&self) -> bool {
        // The active implementation must supply a renderer, open/close transition and transit plane.
        crate::milky_way::supports_portal(&self.family) && crate::universe::gate_profile(&self.family).is_some()
    }

    pub(crate) fn compare(&self, other: &Self, settings: NetworkDefaults) -> std::cmp::Ordering {
        let generation = |p: &Self| crate::universe::gate_profile(&p.family).map_or(0, |g| g.generation);
        let order = crate::connection_rules::ConnectionRules::compare_gate_preference(
            !settings.disable_dhd_preference, !settings.disable_stargate_generation_preference,
            self.panel, other.panel, generation(self), generation(other),
            self.opened, other.opened);
        order.cmp(&0)
    }

    pub(super) fn observe(host: &dyn ServerHost, level: LevelRef, pos: Pos, data: &Compound, old: Option<&Self>) -> Self {
        let family = level.block_state(host, pos).and_then(|state| host.block_state_string(state))
            .and_then(|s| crate::universe::gate_profile(s.split('[').next()?));
        let opened = match data.get(&GATE_TIMES_OPENED_TAG.into()) {
            Some(Tag::Int(n)) => *n,
            Some(Tag::Short(n)) => i32::from(*n),
            _ => 0,
        };
        let manual = match data.get(&PANEL_TAG.into()) {
            Some(Tag::IntArray(v)) => <[i32;3]>::try_from(v.as_slice()).ok(),
            _ => None,
        };
        let controller = manual.or_else(|| generated_gate_links::panel_for_gate(host, level, pos, data));
        if let Some(dhd) = controller && !level.is_loaded(host, dhd) && let Some(old) = old {
            return Self { opened, ..old.clone() };
        }
        let mut networks: BTreeSet<_> = if let Some(Tag::Int(legacy)) = data.get(&GATE_LEGACY_NETWORK.into()) {
            BTreeSet::from([*legacy])
        } else if let Some(Tag::IntArray(ns)) = data.get(&GATE_NETWORKS.into()) {
            ns.iter().copied().collect()
        } else { BTreeSet::new() };
        let panel = controller.filter(|&dhd| level.block_state(host, dhd)
            .and_then(|s| host.block_state_string(s))
            .is_some_and(|s| DHD_THEMES.iter().any(|theme| s.split('[').next() == Some(theme.block)))
            && host.block_entity(level, dhd).and_then(|entity| entity.data(host)).is_some_and(|data| {
                match data.get(&BASE_TAG.into()) {
                    Some(Tag::IntArray(base)) => base.as_slice() == pos.as_slice(),
                    _ => manual.is_none(),
                }
            }));
        let mut restricted = false;
        if let Some(dhd) = panel {
            let effects = dhd_crystals::effects(host, level, dhd, DHD_LINK_DISTANCE);
            restricted = effects.has_network_restrictions;
            networks.extend(effects.networks);
        }
        if let Some(Tag::Byte(value)) = data.get(&GATE_RESTRICT_NETWORK.into()) && *value != 0 {
            restricted = *value == 1;
        }
        if networks.is_empty() { networks.insert(family.map_or(NETWORK_DEFAULTS.milky_way_network, |g| g.network)); }
        Self { family: family.map_or(crate::milky_way::BASE, |g| g.block).into(), opened, panel: panel.is_some(), restricted, networks }
    }

    pub(super) fn denies(&self, other: &Self) -> bool {
        crate::transporter_rules::TransporterRules::network_restricted(
            self.restricted, self.networks.is_disjoint(&other.networks))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cmp::Ordering::Less;

    #[test]
    fn preference_between_registered_families_honors_dhd_generation_and_usage_in_order() {
        let milky_way = Preference { panel: true, opened: 5, ..Preference::default() };
        let pegasus = Preference { family: "sgjourney:pegasus_stargate".into(), opened: 1, ..Preference::default() };
        let classic = Preference { family: "sgjourney:classic_stargate".into(), opened: 15, ..Preference::default() };
        let mut settings = NetworkDefaults {
            disable_dhd_preference: false, disable_stargate_generation_preference: false, ..NETWORK_DEFAULTS
        };
        assert_eq!(milky_way.compare(&pegasus, settings), Less);
        assert_eq!(milky_way.compare(&classic, settings), Less);
        settings.disable_dhd_preference = true;
        assert_eq!(pegasus.compare(&milky_way, settings), Less);
        assert_eq!(pegasus.compare(&classic, settings), Less);
        settings.disable_stargate_generation_preference = true;
        assert_eq!(classic.compare(&milky_way, settings), Less);
        assert_eq!(classic.compare(&pegasus, settings), Less);
    }
}
