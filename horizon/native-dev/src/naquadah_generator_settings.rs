//! World configuration imported using the original Java registration keys and bounds.
use std::collections::BTreeMap;
use std::sync::{Mutex, OnceLock};

use mod_api::{ConfigFileError, ConfigPath, IPayloadContext, PayloadId, PlayerRef, Registrar, ServerHost, ToClient};

use super::{DEVICES, ROD_FUEL, Setting};

const FILE: &str = "naquadah-generator-settings.tsv";
const HEADER: &str = "sgjourney-generator-settings-v1";
static SERVER: Mutex<BTreeMap<String, i64>> = Mutex::new(BTreeMap::new());
static CLIENT_ROD_FUEL: Mutex<i32> = Mutex::new(ROD_FUEL.default as i32);
static CHANNEL: OnceLock<ToClient<RodFuel>> = OnceLock::new();

#[derive(mod_api::PayloadCodec)]
struct RodFuel {
    maximum: i32,
}

fn decode(text: &str) -> Option<BTreeMap<String, i64>> {
    let bounds: BTreeMap<_, _> = std::iter::once(ROD_FUEL)
        .chain(DEVICES.iter().flat_map(|device| [device.period, device.rate, device.capacity, device.limit]))
        .map(|setting| (setting.key, setting.min..=setting.max))
        .collect();
    let mut lines = text.lines();
    if lines.next()? != HEADER { return None }
    let mut values = BTreeMap::new();
    for line in lines {
        let (key, raw) = line.split_once('\t')?;
        let value = raw.parse().ok()?;
        if !bounds.get(key)?.contains(&value) || values.insert(key.to_owned(), value).is_some() {
            return None;
        }
    }
    Some(values)
}

pub(crate) fn load(host: &dyn ServerHost) {
    let path = ConfigPath::new(FILE).expect("constant settings filename");
    let settings = match host.world_data_files().read(&path) {
        Ok(bytes) => std::str::from_utf8(&bytes).ok().and_then(decode),
        Err(ConfigFileError::NotFound) => Some(BTreeMap::new()),
        Err(_) => None,
    };
    if settings.is_none() {
        eprintln!("Stargate Journey could not read Naquadah generator settings. Using Java defaults and preserving the file.");
    }
    *SERVER.lock().unwrap() = settings.unwrap_or_default();
}

pub(crate) fn stop() {
    SERVER.lock().unwrap().clear();
}

pub(crate) fn clear_client() {
    *CLIENT_ROD_FUEL.lock().unwrap() = ROD_FUEL.default as i32;
}

pub(super) fn server(setting: Setting) -> i64 {
    SERVER.lock().unwrap().get(setting.key).copied().unwrap_or(setting.default)
}

pub(super) fn client_rod_fuel() -> i32 {
    *CLIENT_ROD_FUEL.lock().unwrap()
}

fn receive(fuel: RodFuel, context: &mut dyn IPayloadContext) -> Result<(), String> {
    context.client_host().map_err(|error| format!("{error:?}"))?;
    if !(ROD_FUEL.min..=ROD_FUEL.max).contains(&i64::from(fuel.maximum)) {
        return Err("Invalid synced Naquadah rod fuel limit".into());
    }
    *CLIENT_ROD_FUEL.lock().unwrap() = fuel.maximum;
    Ok(())
}

pub(super) fn register(registrar: &mut dyn Registrar) {
    let channel = registrar.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:naquadah_generator_settings".into()), receive,
    );
    let _ = CHANNEL.set(channel);
}

pub(crate) fn sync(host: &mut dyn ServerHost, player: PlayerRef) {
    if let Some(channel) = CHANNEL.get() {
        let _ = channel.send(host, player, &RodFuel { maximum: server(ROD_FUEL) as i32 });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decoder_uses_source_ranges_for_every_generator_and_rod() {
        let generator = &DEVICES[0];
        let key = generator.capacity.key;
        let high = generator.capacity.max;
        let text = format!("{HEADER}\n{key}\t{high}\n{}\t{}\n", ROD_FUEL.key, ROD_FUEL.min);
        let overrides = decode(&text).unwrap();
        assert_eq!(overrides.get(key), Some(&high));
        assert!(!overrides.contains_key(generator.rate.key));
        assert!(decode(&format!("{text}{key}\t{}\n", generator.capacity.default)).is_none());
        assert!(decode(&format!("{HEADER}\n{}\t{}\n", ROD_FUEL.key, ROD_FUEL.max + 1)).is_none());
        assert!(decode(&format!("{HEADER}\nmissing\t1\n")).is_none());
    }
}
