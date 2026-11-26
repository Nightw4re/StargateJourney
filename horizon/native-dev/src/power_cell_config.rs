//! World-scoped settings imported from the original NeoForge tech configuration.
use std::collections::BTreeMap;
use std::sync::{Mutex, OnceLock};

use mod_api::{ConfigFileError, ConfigPath, IPayloadContext, PayloadId, PlayerRef, Registrar, ServerHost, ToClient};
use super::{PowerCellSettings, POWER_CELL_DEFAULTS, configuration};

const FILE: &str = "power-cell-settings.tsv";
static SERVER: Mutex<BTreeMap<String, i64>> = Mutex::new(BTreeMap::new());
static CLIENT: Mutex<PowerCellSettings> = Mutex::new(POWER_CELL_DEFAULTS);
static CHANNEL: OnceLock<ToClient<VisibleSettings>> = OnceLock::new();

#[derive(mod_api::PayloadCodec)]
struct VisibleSettings {
    capacity: i64,
    vial_capacity: i32,
}

fn limit(name: &str) -> Option<i64> {
    if name == configuration::VIAL_CAPACITY_KEY {
        return Some(i64::from(i32::MAX));
    }
    if name == configuration::CAPACITY_KEY || name == configuration::MAX_TRANSFER_KEY
        || configuration::FUELS.iter().any(|fuel| fuel.config_key == name)
    {
        return Some(i64::MAX);
    }
    None
}

fn decode(text: &str) -> Option<BTreeMap<String, i64>> {
    let mut lines = text.lines();
    if lines.next()? != "sgjourney-power-cell-settings-v1" {
        return None;
    }
    let mut values = BTreeMap::new();
    for line in lines {
        let (name, raw) = line.split_once('\t')?;
        let value = raw.parse().ok()?;
        let maximum = limit(name)?;
        if !(1..=maximum).contains(&value) || values.insert(name.to_owned(), value).is_some() {
            return None;
        }
    }
    Some(values)
}

pub(crate) fn load(host: &dyn ServerHost) {
    let path = ConfigPath::new(FILE).expect("constant config filename");
    let overrides = match host.world_data_files().read(&path) {
        Ok(bytes) => std::str::from_utf8(&bytes).ok().and_then(decode),
        Err(ConfigFileError::NotFound) => Some(BTreeMap::new()),
        Err(_) => None,
    };
    if overrides.is_none() {
        eprintln!("Stargate Journey could not read Power Cell settings. Using Java defaults and preserving the file.");
    }
    *SERVER.lock().unwrap() = overrides.unwrap_or_default();
}

pub(crate) fn stop() {
    SERVER.lock().unwrap().clear();
}

pub(crate) fn clear_client() {
    *CLIENT.lock().unwrap() = POWER_CELL_DEFAULTS;
}

fn settings(overrides: &BTreeMap<String, i64>) -> PowerCellSettings {
    let defaults = POWER_CELL_DEFAULTS;
    let get = |key: &str, default: i64| overrides.get(key).copied().unwrap_or(default);
    PowerCellSettings {
        capacity: get(configuration::CAPACITY_KEY, defaults.capacity),
        max_transfer: get(configuration::MAX_TRANSFER_KEY, defaults.max_transfer),
        vial_capacity: get(configuration::VIAL_CAPACITY_KEY, i64::from(defaults.vial_capacity)) as i32,
    }
}

pub(crate) fn server() -> PowerCellSettings {
    settings(&SERVER.lock().unwrap())
}

pub(crate) fn client() -> PowerCellSettings {
    *CLIENT.lock().unwrap()
}

pub(super) fn fuel_rate(key: &str, default: i64) -> i64 {
    SERVER.lock().unwrap().get(key).copied().unwrap_or(default)
}

fn receive(view: VisibleSettings, context: &mut dyn IPayloadContext) -> Result<(), String> {
    context.client_host().map_err(|error| format!("{error:?}"))?;
    if view.capacity <= 0 || view.vial_capacity <= 0 {
        return Err("Invalid synced Power Cell settings".into());
    }
    *CLIENT.lock().unwrap() = PowerCellSettings {
        capacity: view.capacity,
        vial_capacity: view.vial_capacity,
        ..POWER_CELL_DEFAULTS
    };
    Ok(())
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    let channel = registrar.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:power_cell_settings".into()), receive,
    );
    let _ = CHANNEL.set(channel);
}

pub(crate) fn sync(host: &mut dyn ServerHost, player: PlayerRef) {
    let current = server();
    if let Some(channel) = CHANNEL.get() {
        let _ = channel.send(host, player, &VisibleSettings {
            capacity: current.capacity,
            vial_capacity: current.vial_capacity,
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn imported_settings_are_per_key_and_allow_the_original_numeric_ranges() {
        let text = format!("sgjourney-power-cell-settings-v1\n{}\t{}\n{}\t420\n",
                           configuration::CAPACITY_KEY, i64::MAX, configuration::VIAL_CAPACITY_KEY);
        let overrides = decode(&text).unwrap();
        assert_eq!(settings(&overrides), PowerCellSettings {
            capacity: i64::MAX, vial_capacity: 420, ..POWER_CELL_DEFAULTS
        });
        assert!(decode(&format!("{text}{}\t12\n", configuration::VIAL_CAPACITY_KEY)).is_none());
        assert!(decode(&format!("sgjourney-power-cell-settings-v1\n{}\t2147483648\n",
                               configuration::VIAL_CAPACITY_KEY)).is_none());
        assert!(decode("sgjourney-power-cell-settings-v1\nunknown\t11\n").is_none());
    }
}
