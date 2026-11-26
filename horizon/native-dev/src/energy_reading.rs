use mod_api::ServerHost;
/// Unclamped stored energy for the source PDA's SGJourneyEnergy branch.
pub(crate) trait EnergyReading { fn true_amount(&self, host: &mut dyn ServerHost) -> Option<i64>; }
pub(crate) const READING:mod_api::CapabilityKey<dyn EnergyReading>=mod_api::CapabilityKey::new("sgjourney:energy_reading");
