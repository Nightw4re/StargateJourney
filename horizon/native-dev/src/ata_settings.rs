//! Original server-side inheritance, therapy rates and ordered player overrides.
use mod_api::{ConfigFileError, ConfigPath, Host};
use mod_api::serde_json::{Map,Value};
use std::sync::{OnceLock,RwLock};
include!("ata_settings_generated.rs");

type Settings = Map<String,Value>;
static WORLD: OnceLock<RwLock<Settings>> = OnceLock::new();
fn world() -> &'static RwLock<Settings> { WORLD.get_or_init(|| RwLock::new(Settings::new())) }

fn decode(bytes: &[u8]) -> Option<Settings> {
    let values:Settings = mod_api::serde_json::from_slice(bytes).ok()?;
    for (key,value) in &values {
        if let Some(&(_,_,min,max))=CHANCES.iter().find(|r|r.0==key) {
            let n=i32::try_from(value.as_i64()?).ok()?;
            if !(min..=max).contains(&n) { return None; }
        } else if OVERRIDE_GROUPS.iter().any(|r|r.0==key) {
            if !value.as_array()?.iter().all(Value::is_string) { return None; }
        } else { return None; }
    }
    Some(values)
}
pub(crate) fn load(host:&dyn Host) {
    let path=ConfigPath::new("stargatejourney_dev/ata-genetics.json").expect("owned configuration path");
    let values=match host.config_files().read(&path) {
        Ok(bytes)=>decode(&bytes),
        Err(ConfigFileError::NotFound)=>Some(Settings::new()),
        Err(_)=>None,
    };
    *world().write().unwrap()=values.unwrap_or_else(|| {
        eprintln!("Stargate Journey could not read its ATA configuration; using the Java defaults.");
        Settings::new()
    });
}
fn configured_chance(settings:&Settings,key:&str)->i32 {
    let default=CHANCES.iter().find(|r|r.0==key).expect("generated CommonGeneticConfig key").1;
    settings.get(key).and_then(Value::as_i64).and_then(|n|i32::try_from(n).ok()).unwrap_or(default)
}
fn override_gene(settings:&Settings,name:&str,id:&str)->Option<&'static str> {
    OVERRIDE_GROUPS.iter().find_map(|&(key,gene,defaults)| {
        let found=if let Some(list)=settings.get(key).and_then(Value::as_array) {
            list.iter().filter_map(Value::as_str).any(|v|v==name||v==id)
        } else { defaults.contains(&name)||defaults.contains(&id) };
        found.then_some(gene)
    })
}
pub(super) fn player(name:&str,id:&str)->(Option<&'static str>,i32) {
    let values=world().read().unwrap();
    (override_gene(&values,name,id),configured_chance(&values,PLAYER_CHANCE_KEY))
}
pub(super) fn npc(human:bool)->i32 {
    configured_chance(&world().read().unwrap(),if human {HUMAN_CHANCE_KEY} else {VILLAGER_CHANCE_KEY})
}
pub(super) fn therapy(id:&str)->Option<i32> {
    let (_,key)=THERAPY_KEYS.iter().find(|r|r.0==id)?;
    Some(configured_chance(&world().read().unwrap(),key))
}
#[cfg(test)] mod tests {
    use super::*;
    #[test] fn empty_list_replaces_defaults_and_overlapping_lists_keep_original_order() {
        let first=OVERRIDE_GROUPS[0];let second=OVERRIDE_GROUPS[1];
        let name=first.2[0];
        assert_eq!(override_gene(&Settings::new(),name,""),Some(first.1));
        let mut values=Settings::new();
        values.insert(first.0.into(),Value::Array(vec![]));
        assert_eq!(override_gene(&values,name,""),None);
        values.insert(second.0.into(),Value::Array(vec![Value::String("id".into())]));
        assert_eq!(override_gene(&values,"name","id"),Some(second.1));
        values.insert(first.0.into(),Value::Array(vec![Value::String("name".into())]));
        assert_eq!(override_gene(&values,"name","id"),Some(first.1));
    }
}
