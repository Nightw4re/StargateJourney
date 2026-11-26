//! Plans transfers using the generated Java rules. Item and block adapters
//! can preview a plan and commit its state changes in one host transaction.

#![allow(dead_code)]

#[path = "energy_config_generated.rs"]
mod configuration;

#[path = "power_cell_config.rs"]
pub(crate) mod world;

#[allow(warnings)]
#[path = "energy_rules.rs"]
mod rules;

pub(crate) use rules::EnergyRules;

pub(crate) const POWER_CELL_ITEM: &str = configuration::POWER_CELL_ITEM;
pub(crate) const VIAL_ITEM: &str = configuration::VIAL_ITEM;
pub(crate) const ENERGY_COMPONENT: &str = configuration::ENERGY_COMPONENT;
pub(crate) const FLUID_COMPONENT: &str = configuration::FLUID_COMPONENT;
pub(crate) const POWER_CELL_DEFAULTS: PowerCellSettings = configuration::DEFAULTS;
pub(crate) const TECH_ACCEPTS_ZERO_POINT: bool = configuration::TECH_ACCEPTS_ZERO_POINT;
pub(crate) const VIAL_FUELS: &[&str] = configuration::VIAL_FUELS;
pub(crate) const CREATIVE_FUEL_VARIANTS: &[(bool, &str)] = configuration::CREATIVE_FUEL_VARIANTS;

pub(crate) fn format_energy(value: i64) -> String {
    if value < 0 {
        return "NaN".into();
    }
    if value < 1000 {
        return format!("{value} FE");
    }
    format_metric_energy(value as f64)
}

pub(crate) fn format_metric_energy(mut amount: f64) -> String {
    if amount < 1000.0 {
        return format!("{amount:?} FE");
    }
    let mut prefix = b' ';
    for &unit in configuration::ENERGY_PREFIXES {
        if amount < 1000.0 {
            break;
        }
        amount /= 1000.0;
        prefix = unit;
    }
    let rounded = (amount * 100.0).floor() / 100.0;
    format!("{rounded:?} {}FE", char::from(prefix))
}

pub(crate) fn deplete_zero_point(energy: i64, entropy: i32, amount: i64, per_level: i64, limit: i32)
    -> (i64, i64, i32)
{
    let result = EnergyRules::deplete_zero_point_energy(energy, entropy, amount, per_level, limit);
    let [moved, left, updated] = result[..] else {
        unreachable!("shared Zero Point Module calculation returned an invalid tuple");
    };
    (moved, left, updated as i32)
}

#[cfg(test)]
#[test]
fn zero_point_extraction_respects_entropy_boundaries_and_last_available_energy() {
    assert_eq!(deplete_zero_point(8, 0, 3, 10, 3), (3, 5, 0));
    assert_eq!(deplete_zero_point(8, 0, 8, 10, 3), (8, 10, 1));
    assert_eq!(deplete_zero_point(8, 0, 23, 10, 3), (23, 5, 2));
    assert_eq!(deplete_zero_point(8, 0, 99, 10, 3), (28, 0, 3));
}

#[cfg(test)]
#[test]
fn energy_display_matches_java_rounding_and_units() {
    assert_eq!(format_energy(-1), "NaN");
    assert_eq!(format_energy(999), "999 FE");
    assert_eq!(format_energy(1000), "1.0 kFE");
    assert_eq!(format_energy(1999), "1.99 kFE");
    assert_eq!(format_energy(1_000_000), "1.0 MFE");
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct PowerCellSettings {
    pub(crate) capacity: i64,
    pub(crate) max_transfer: i64,
    pub(crate) vial_capacity: i32,
}

struct FuelDefinition {
    id: &'static str,
    energy_per_unit: i64,
    config_key: &'static str,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct EnergyTransfer {
    pub(crate) moved: i64,
    pub(crate) stored_after: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct EnergyStorage {
    pub(crate) stored: i64,
    pub(crate) capacity: i64,
    pub(crate) max_receive: i64,
    pub(crate) max_extract: i64,
}

impl EnergyStorage {
    pub(crate) fn receive(self, requested: i64) -> EnergyTransfer {
        let moved = if requested > 0 && self.max_receive > 0 && self.stored < self.capacity {
            EnergyRules::received_energy(self.stored, self.capacity, self.max_receive, requested)
        } else {
            0
        };
        EnergyTransfer { moved, stored_after: self.stored.wrapping_add(moved) }
    }

    pub(crate) fn extract(self, requested: i64) -> EnergyTransfer {
        let allowed = if self.max_extract > 0 {
            EnergyRules::limited_extraction(self.max_extract, requested)
        } else {
            return EnergyTransfer { moved: 0, stored_after: self.stored };
        };
        self.deplete(allowed)
    }

    /// A device's own use of energy bypasses the public extraction limit.
    pub(crate) fn deplete(self, requested: i64) -> EnergyTransfer {
        deplete_buffer(self.stored, requested)
    }
}

pub(crate) fn deplete_buffer(stored: i64, requested: i64) -> EnergyTransfer {
    let moved = EnergyRules::depleted_energy(stored.max(0), requested.max(0));
    EnergyTransfer { moved, stored_after: stored.wrapping_sub(moved) }
}

pub(crate) fn energy_to_target(target: i64, stored: i64, limit: i64) -> i64 {
    EnergyRules::energy_to_target(target, stored, limit)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct PowerCellPlan {
    pub(crate) fuel_units: i32,
    pub(crate) energy: EnergyTransfer,
}

pub(crate) fn extract_power_cell(
    settings: PowerCellSettings,
    buffered: i64,
    fuel: Option<(&str, i32)>,
    requested: i64,
) -> PowerCellPlan {
    if settings.max_transfer <= 0 {
        return PowerCellPlan { fuel_units: 0, energy: EnergyTransfer { moved: 0, stored_after: buffered } };
    }
    deplete_power_cell(settings, buffered, fuel, EnergyRules::limited_extraction(settings.max_transfer, requested))
}

pub(crate) fn deplete_power_cell(
    settings: PowerCellSettings,
    buffered: i64,
    fuel: Option<(&str, i32)>,
    requested: i64,
) -> PowerCellPlan {
    if EnergyRules::power_cell_needs_fuel(buffered, requested)
        && let Some((id, available)) = fuel
        && available > 0
        && let Some(fuel) = configuration::FUELS.iter().find(|fuel| fuel.id == id)
    {
        let rate = world::fuel_rate(fuel.config_key, fuel.energy_per_unit);
        let fuel_units = EnergyRules::power_cell_fuel_units(available, requested, rate)
            .expect("the configured fuel conversion rate is positive");
        let converted = EnergyRules::fuel_energy(fuel_units, rate);
        if converted > 0 {
            let total = buffered.wrapping_add(converted);
            let moved = EnergyRules::depleted_energy(total, requested);
            let stored_after = EnergyRules::power_cell_buffer_after_conversion(total, moved, settings.capacity);
            return PowerCellPlan { fuel_units, energy: EnergyTransfer { moved, stored_after } };
        }
    }
    PowerCellPlan { fuel_units: 0, energy: deplete_buffer(buffered, requested) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordinary_transfer_respects_rates_capacity_and_internal_consumption() {
        let storage = EnergyStorage { stored: 70, capacity: 100, max_receive: 20, max_extract: 10 };
        assert_eq!(storage.receive(100), EnergyTransfer { moved: 20, stored_after: 90 });
        assert_eq!(EnergyStorage { stored: 95, ..storage }.receive(100), EnergyTransfer { moved: 5, stored_after: 100 });
        assert_eq!(storage.extract(100), EnergyTransfer { moved: 10, stored_after: 60 });
        let sealed = EnergyStorage { max_extract: 0, ..storage };
        assert_eq!(sealed.extract(100), EnergyTransfer { moved: 0, stored_after: 70 });
        assert_eq!(sealed.deplete(100), EnergyTransfer { moved: 70, stored_after: 0 });
        assert_eq!(energy_to_target(100, 80, 10), 10);
        assert_eq!(energy_to_target(70, 80, 10), 0);
    }

    #[test]
    fn reducing_capacity_or_loading_legacy_negative_values_does_not_create_energy() {
        let old = EnergyStorage { stored: 11, capacity: 10, max_receive: 5, max_extract: 5 };
        assert_eq!(old.receive(3), EnergyTransfer { moved: 0, stored_after: 11 });
        assert_eq!(old.receive(-3), EnergyTransfer { moved: 0, stored_after: 11 });
        assert_eq!(old.extract(-3), EnergyTransfer { moved: 0, stored_after: 11 });
        assert_eq!(deplete_buffer(-2, 3), EnergyTransfer { moved: 0, stored_after: -2 });
    }

    #[test]
    fn a_power_cell_uses_its_buffer_before_draining_whole_fluid_units() {
        let fuel = &configuration::FUELS[0];
        let unit = fuel.energy_per_unit;
        let settings = PowerCellSettings { capacity: unit, max_transfer: 3 * unit, vial_capacity: 10 };
        let vial = Some((fuel.id, 10));
        let from_buffer = extract_power_cell(settings, unit, vial, unit);
        assert_eq!(from_buffer, PowerCellPlan { fuel_units: 0, energy: EnergyTransfer { moved: unit, stored_after: 0 } });
        let remainder = extract_power_cell(settings, unit - 1, vial, unit + 1);
        assert_eq!(remainder, PowerCellPlan { fuel_units: 1, energy: EnergyTransfer { moved: unit + 1, stored_after: unit - 2 } });
        let below_one_unit = extract_power_cell(settings, 1, vial, unit - 1);
        assert_eq!(below_one_unit, PowerCellPlan { fuel_units: 0, energy: EnergyTransfer { moved: 1, stored_after: 0 } });
    }

    #[test]
    fn power_cell_simulation_caps_extraction_preserves_fuel_and_rejects_other_fluids() {
        let fuel = &configuration::FUELS[1];
        let unit = fuel.energy_per_unit;
        let settings = PowerCellSettings { capacity: unit, max_transfer: 3 * unit, vial_capacity: 10 };
        let limited = extract_power_cell(settings, 0, Some((fuel.id, 10)), 5 * unit);
        assert_eq!(limited, PowerCellPlan { fuel_units: 3, energy: EnergyTransfer { moved: 3 * unit, stored_after: 0 } });
        let scarce = deplete_power_cell(settings, 0, Some((fuel.id, 1)), 5 * unit);
        assert_eq!(scarce, PowerCellPlan { fuel_units: 1, energy: EnergyTransfer { moved: unit, stored_after: 0 } });
        let wrong = deplete_power_cell(settings, 42, Some(("minecraft:water", 10)), 5 * unit);
        assert_eq!(wrong, PowerCellPlan { fuel_units: 0, energy: EnergyTransfer { moved: 42, stored_after: 0 } });
        let capped = deplete_power_cell(settings, 2 * unit, Some((fuel.id, 10)), 3 * unit);
        assert_eq!(capped, PowerCellPlan { fuel_units: 3, energy: EnergyTransfer { moved: 3 * unit, stored_after: unit } });
    }
}
