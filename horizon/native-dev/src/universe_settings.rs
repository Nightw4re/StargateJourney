//! Common settings and world overrides from the original Stargate network.
use mod_api::{ConfigFileError,ConfigPath,ServerHost};
use std::sync::Mutex;
use super::{NetworkDefaults,NETWORK_DEFAULTS,source::SETTINGS_KEYS};
use crate::common_config::{OptionSpec, Values as CommonValues};

include!("universe_config_generated.rs");

const FILE:&str="stargate-network-settings.tsv";
const COMMON_FILE: &str = "stargatejourney_dev/stargate-network-common.tsv";
type Values=[Option<bool>;4];

struct Loaded {
    common: NetworkDefaults,
    saved: Option<Values>,
}

static SETTINGS: Mutex<Option<Loaded>> = Mutex::new(None);

fn decode(text:&str)->Option<Values>{
    let mut values=[None;4];
    for row in text.lines(){
        let (key,raw)=row.split_once('\t')?;
        let field=SETTINGS_KEYS.iter().position(|name|*name==key)?;
        if values[field].replace(raw.parse().ok()?).is_some(){return None}
    }
    Some(values)
}
pub(super) fn clear(){
    if let Ok(mut settings)=SETTINGS.lock(){*settings=None}
}
pub(super) fn load(host:&dyn ServerHost)->bool{
    let common = apply_common(&CommonValues::load(host, COMMON_FILE, OPTIONS));
    let path=ConfigPath::new(FILE).unwrap();
    let values=match host.world_data_files().read(&path){
        Ok(bytes)=>std::str::from_utf8(&bytes).ok().and_then(decode),
        Err(ConfigFileError::NotFound)=>Some([None;4]),
        Err(_)=>None,
    };
    let readable=values.is_some();
    if !readable{eprintln!("Stargate Journey network settings file could not be decoded; retaining its contents")}
    if let Ok(mut settings)=SETTINGS.lock(){*settings=Some(Loaded { common, saved: values })}
    readable
}
pub(super) fn readable()->bool{
    SETTINGS.lock().is_ok_and(|settings| settings.as_ref().is_some_and(|loaded| loaded.saved.is_some()))
}

pub(super) fn view()->NetworkDefaults{
    SETTINGS.lock().ok().and_then(|settings| {
        settings.as_ref().map(|loaded| effective(loaded.common, loaded.saved))
    }).unwrap_or(NETWORK_DEFAULTS)
}
pub(super) fn set(host:&dyn ServerHost,key:usize,value:bool)->bool{
    let Ok(mut settings)=SETTINGS.lock()else{return false};
    let Some(loaded)=settings.as_mut() else{return false};
    let Some(mut next)=loaded.saved else{return false};
    let Some(field)=next.get_mut(key)else{return false};
    *field=Some(value);
    let mut data=String::new();
    for (&key,opt) in SETTINGS_KEYS.iter().zip(next){
        if let Some(value)=opt{data.push_str(&format!("{key}\t{value}\n"));}
    }
    if host.world_data_files().write(&ConfigPath::new(FILE).unwrap(),data.as_bytes()).is_err(){return false}
    loaded.saved=Some(next);
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn original_world_flags_override_common_options_including_explicit_false() {
        let rows: String = OPTIONS.iter().map(|entry| format!("{}\ttrue\n", entry.key)).collect();
        let common = apply_common(&CommonValues::decode(OPTIONS, &rows).unwrap());
        assert!(common.primary_stargate);
        assert!(common.allow_interstellar_8_chevron_addresses);
        let world = decode(&format!("{}\tfalse\n", SETTINGS_KEYS[3])).unwrap();
        let result = effective(common, Some(world));
        assert!(result.disable_dhd_preference);
        assert!(!result.primary_stargate);
        assert_eq!(result.randomize_addresses, common.randomize_addresses);
        assert!(effective(common, None).primary_stargate);
    }
}

