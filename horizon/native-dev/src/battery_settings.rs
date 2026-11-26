//! Local NeoForge Common values and the Horizon world's optional machine overrides.
use std::sync::Mutex;
use mod_api::{ConfigFileError, ConfigPath, Host, ServerHost};
use crate::common_config::{OptionSpec, Values};

include!("battery_settings_generated.rs");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Settings {
    pub capacity: i64,
    pub transfer: i64,
    pub accepts_zpm: bool,
}

const DEFAULT: Settings = Settings {
    capacity: super::CAPACITY, transfer: super::TRANSFER, accepts_zpm: super::ACCEPTS_ZPM,
};
const FILE: &str = "battery-common.tsv";
const LOCAL: &str = "stargatejourney_dev/battery-common.tsv";
static SERVER: Mutex<Settings> = Mutex::new(DEFAULT);
static CLIENT: Mutex<Option<Settings>> = Mutex::new(None);

fn settings(local:&Values, world:Option<&Values>)->Settings {
    let get=|index:usize| {
        let spec=&OPTIONS[index];
        world.and_then(|v|v.get(spec)).unwrap_or_else(||local.value(spec))
    };
    Settings { capacity:get(CAPACITY_INDEX), transfer:get(TRANSFER_INDEX), accepts_zpm:get(ZPM_INDEX)!=0 }
}

pub(crate) fn load(host:&dyn ServerHost) {
    let local=Values::load(host,LOCAL,OPTIONS);
    let path=ConfigPath::new(FILE).expect("static battery settings path");
    let world=match host.world_data_files().read(&path) {
        Ok(bytes)=>std::str::from_utf8(&bytes).ok().and_then(|raw|Values::decode(OPTIONS,raw)),
        Err(ConfigFileError::NotFound)=>Some(Values::default()),
        Err(_)=>None,
    };
    if world.is_none() {
        eprintln!("Stargate Journey ignored invalid world battery settings in {FILE}.");
    }
    *SERVER.lock().unwrap()=settings(&local,world.as_ref());
}

pub(crate) fn stop(){*SERVER.lock().unwrap()=DEFAULT;}
pub(crate) fn clear_client(){*CLIENT.lock().unwrap()=None;}
pub(super) fn server()->Settings{*SERVER.lock().unwrap()}

pub(super) fn client(host:&dyn Host)->Settings {
    *CLIENT.lock().unwrap().get_or_insert_with(||settings(&Values::load(host,LOCAL,OPTIONS),None))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn world_values_overlay_local_without_changing_local_item_capacity() {
        let cap=OPTIONS[CAPACITY_INDEX].key;
        let transfer=OPTIONS[TRANSFER_INDEX].key;
        let zpm=OPTIONS[ZPM_INDEX].key;
        let local=Values::decode(OPTIONS,&format!("{cap}\t1001\n{transfer}\t7\n")).unwrap();
        let world=Values::decode(OPTIONS,&format!("{cap}\t{}\n{zpm}\tfalse\n",i64::MAX)).unwrap();
        assert_eq!(settings(&local,None).capacity,1001);
        assert_eq!(settings(&local,Some(&world)),Settings{capacity:i64::MAX,transfer:7,accepts_zpm:false});
        assert_eq!(settings(&Values::default(),None),DEFAULT);
        assert!(Values::decode(OPTIONS,&format!("{transfer}\t0\n")).is_none());
    }
}
