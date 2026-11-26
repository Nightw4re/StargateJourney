//! Lookup of the original saved bloodstream flag for Java capability holders.
use std::{collections::BTreeSet,sync::{LazyLock,RwLock}};
use mod_api::{Compound, ConfigFileError, ConfigPath, EntityRef, ServerHost, Tag};
use super::{HOST_ATTACHMENT, HOST_FIELD, HOST_FILE, HOST_HEADER, HOST_KINDS};

type Readings = BTreeSet<(&'static str,u128)>;
static IMPORTED: LazyLock<RwLock<Readings>> = LazyLock::new(|| RwLock::new(BTreeSet::new()));

fn decode(text: &str) -> Option<Readings> {
    let mut lines=text.lines();
    if lines.next()!=Some(HOST_HEADER) {return None}
    let mut readings=Readings::new();
    for row in lines {
        let (kind,uuid)=row.split_once('\t')?;
        let kind=*HOST_KINDS.iter().find(|&&s|s==kind)?;
        if uuid.len()!=32 || !uuid.bytes().all(|b|b.is_ascii_hexdigit()) {return None}
        if !readings.insert((kind,u128::from_str_radix(uuid,16).ok()?)) {return None}
    }
    Some(readings)
}

pub(crate) fn load(host: &dyn ServerHost) {
    let path=ConfigPath::new(HOST_FILE).expect("generated PDA host data path");
    let readings=match host.world_data_files().read(&path) {
        Ok(bytes)=>std::str::from_utf8(&bytes).ok().and_then(decode),
        Err(ConfigFileError::NotFound)=>Some(Readings::new()),
        Err(_)=>None,
    };
    *IMPORTED.write().unwrap()=readings.unwrap_or_else(||{
        eprintln!("Stargate Journey could not read the imported PDA host records.");
        Readings::new()
    });
}

fn saved(data: &Compound)->Option<bool> {
    let Tag::Compound(attachments)=data.get(&"neoforge:attachments".into())? else{return None};
    let Tag::Compound(host)=attachments.get(&HOST_ATTACHMENT.into())? else{return None};
    // GoauldHost.update writes a boolean. CompoundTag.getBoolean on a missing tag yields false.
    Some(matches!(host.get(&HOST_FIELD.into()),Some(Tag::Byte(v)) if *v!=0))
}

pub(super) fn detectable(host:&mut dyn ServerHost,entity:EntityRef)->bool {
    let Some(key)=entity.kind(host) else{return false};
    let kind=key.id(host);
    let Some(&kind)=HOST_KINDS.iter().find(|&&s|s==kind.as_str()) else{return false};
    if let Some(value)=entity.nbt(host).and_then(|tag|saved(&tag)) {return value}
    entity.uuid(host).is_some_and(|id|IMPORTED.read().unwrap().contains(&(kind,id)))
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn snapshot_entries_require_a_registered_kind_and_full_uuid() {
        let read=|line:&str|decode(&format!("{HOST_HEADER}\n{line}"));
        let key="minecraft:villager\t0000000000000000000000000000002a";
        assert!(read(key).unwrap().contains(&("minecraft:villager",42)));
        assert!(read(&format!("{key}\n{key}")).is_none());
        assert!(read("minecraft:villager\t2a").is_none());
        assert!(read("minecraft:boat\t0000000000000000000000000000002a").is_none());
    }

    #[test]
    fn explicit_negative_attachment_overrides_older_import() {
        let mut data=Compound::new();
        assert_eq!(saved(&data),None);
        for value in [0_i8,1] {
            let record=Compound::from([(HOST_FIELD.into(),Tag::Byte(value))]);
            let attachments=Compound::from([(HOST_ATTACHMENT.into(),Tag::Compound(record))]);
            data.insert("neoforge:attachments".into(),Tag::Compound(attachments));
            assert_eq!(saved(&data),Some(value!=0));
        }
    }
}
