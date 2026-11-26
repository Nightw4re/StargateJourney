//! Java Common item lookup and the SyncedConfig used by the energy capability.
use std::sync::{Mutex, OnceLock};
use mod_api::{ConfigFileError, ConfigPath, Host, IPayloadContext, PayloadId, PlayerRef, Registrar, ServerHost, ToClient};
use crate::common_config::{OptionSpec, Values};

include!("zpm_settings_generated.rs");

static SERVER: Mutex<Option<i64>> = Mutex::new(None);
static CLIENT_LOCAL: Mutex<Option<i64>> = Mutex::new(None);
static CLIENT_SYNCED: Mutex<Option<i64>> = Mutex::new(None);
static CHANNEL: OnceLock<ToClient<LevelEnergy>> = OnceLock::new();
const LOCAL: &str = "stargatejourney_dev/zpm-common.tsv";
const WORLD: &str = "zpm-common.tsv";

#[derive(mod_api::PayloadCodec)]
struct LevelEnergy { value: i64 }

pub(crate) fn load(host: &dyn ServerHost) {
    let local = Values::load(host, LOCAL, OPTIONS);
    let path = ConfigPath::new(WORLD).expect("static ZPM config path");
    let world = match host.world_data_files().read(&path) {
        Ok(bytes) => std::str::from_utf8(&bytes).ok().and_then(|text| Values::decode(OPTIONS, text)),
        Err(ConfigFileError::NotFound) => Some(Values::default()),
        Err(_) => None,
    };
    if world.is_none() { eprintln!("Stargate Journey ignored invalid world ZPM settings in {WORLD}."); }
    let value = world.and_then(|values| values.get(&OPTIONS[0])).unwrap_or_else(|| local.value(&OPTIONS[0]));
    *SERVER.lock().unwrap() = Some(value);
}
pub(crate) fn stop() { *SERVER.lock().unwrap() = None; }
pub(crate) fn clear_client() {
    *CLIENT_LOCAL.lock().unwrap() = None;
    *CLIENT_SYNCED.lock().unwrap() = None;
}
pub(super) fn server() -> i64 { SERVER.lock().unwrap().unwrap_or(super::LEVEL_ENERGY) }
pub(super) fn client_local(host: &dyn Host) -> i64 {
    *CLIENT_LOCAL.lock().unwrap().get_or_insert_with(|| Values::load(host, LOCAL, OPTIONS).value(&OPTIONS[0]))
}
pub(super) fn client_synced(host: &dyn Host) -> i64 {
    CLIENT_SYNCED.lock().unwrap().unwrap_or_else(|| client_local(host))
}

// The custom recipe interface has no Host on either prediction or assembly.
pub(crate) fn crafting() -> i64 {
    let server = *SERVER.lock().unwrap();
    let synced = *CLIENT_SYNCED.lock().unwrap();
    server.or(synced).or(*CLIENT_LOCAL.lock().unwrap()).unwrap_or(super::LEVEL_ENERGY)
}
pub(super) fn register(registrar: &mut dyn Registrar) {
    let channel = registrar.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:zpm_level_energy".into()), receive);
    let _ = CHANNEL.set(channel);
}
pub(crate) fn sync(host: &mut dyn ServerHost, player: PlayerRef) {
    if let Some(channel) = CHANNEL.get() {
        let _ = channel.send(host, player, &LevelEnergy { value: server() });
    }
}
fn receive(payload: LevelEnergy, ctx: &mut dyn IPayloadContext) -> Result<(), String> {
    ctx.client_host().map_err(|err| format!("{err:?}"))?;
    if !(OPTIONS[0].min..=OPTIONS[0].max).contains(&payload.value) {
        return Err("Out-of-range ZPM level energy".into());
    }
    *CLIENT_SYNCED.lock().unwrap() = Some(payload.value);
    Ok(())
}
