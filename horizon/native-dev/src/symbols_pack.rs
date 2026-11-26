//! Atomically resolve both original symbol registries when resource packs reload.
use mod_api::{AddClientReloadListenersEvent, ClientReloadContext, ClientReloadListener,
    FileToIdConverter, Identifier, ReloadApply, ReloadResourceError};
use mod_api::serde_json::{self,Value};
use std::{collections::BTreeMap, sync::{Arc,RwLock}};

include!("symbols_pack_generated.rs");

struct Entry { name:String, group:Option<String>, textures:Vec<String> }
type Records = BTreeMap<String,Entry>;
#[derive(Default)]
struct Snapshot { symbols:Records, groups:Records }
static LIVE:RwLock<Option<Snapshot>>=RwLock::new(None);

fn key(value:&Value)->Option<String>{Some(Identifier::parse(value.as_str()?).ok()?.to_string())}
fn parse(bytes:&[u8], grouped:bool)->Option<Entry>{
    let value:Value=serde_json::from_slice(bytes).ok()?;
    let group=if !grouped && let Some(value)=value.get(SET){Some(key(value)?)}else{None};
    Some(Entry{name:value[NAME].as_str()?.to_owned(),group,
        textures:value[TEXTURES].as_array()?.iter().map(key).collect::<Option<_>>()?})
}
impl Snapshot {
    fn entries(&self,server:&str)->Option<(&Entry,Option<&Entry>)>{
        let client=ROWS.iter().find(|r|r.0==server).map_or(server,|r|r.1);
        let entry=self.symbols.get(client)?;
        Some((entry,entry.group.as_ref().and_then(|id|self.groups.get(id))))
    }
    fn selected(&self,server:&str,unique:bool)->Option<(&Entry,&Entry)>{
        let (entry,group)=self.entries(server)?;
        Some((entry,if unique{entry}else{group.unwrap_or(entry)}))
    }
}
pub(crate) enum Glyph<'a>{Original(&'a str,i32,bool),Default(i32)}
pub(crate) fn glyph(server:&str,number:i32,unique:bool)->Option<Glyph<'_>>{
    let lock=LIVE.read().unwrap_or_else(|e|e.into_inner());
    let Some(snapshot)=lock.as_ref() else{return Some(Glyph::Original(server,number,unique))};
    let (_,selected)=snapshot.selected(server,unique)?;
    let raw=number.checked_sub(1).and_then(|n|usize::try_from(n).ok()).and_then(|i|selected.textures.get(i));
    match raw{
        Some(raw)=>baked(raw).map(|(server,n,unique)|Glyph::Original(server,n,unique)),
        None=>Some(Glyph::Default(number)),
    }
}
fn composition(entry:&Entry,selected:&Entry)->Option<(&'static str,bool)>{
    let count=entry.textures.len();
    for &(server,_,individual,shared) in ROWS{
        if individual.len()!=count{continue}
        for (unique,values) in [(true,individual),(false,shared)]{
            if selected.textures.iter().take(count).map(String::as_str).eq(values.iter().take(count).copied()){
                return Some((server,unique))
            }
        }
    }
    None
}
pub(crate) fn paper(id:&str,unique:bool)->Option<(&str,bool)>{
    let lock=LIVE.read().unwrap_or_else(|e|e.into_inner());
    let Some(snapshot)=lock.as_ref()else{return Some((id,unique))};
    let (entry,selected)=snapshot.selected(id,unique)?;
    composition(entry,selected)
}
pub(crate) fn names(id:&str)->Option<(String,Option<String>)>{
    let lock=LIVE.read().unwrap_or_else(|e|e.into_inner());
    let Some((entry,group))=lock.as_ref()?.entries(id)else{return Some((ERROR_NAME.to_owned(),None))};
    Some((entry.name.clone(),group.map(|g|g.name.clone())))
}
pub(crate) fn switchable(id:&str)->Option<bool>{
    let lock=LIVE.read().unwrap_or_else(|e|e.into_inner());
    let Some((entry,group))=lock.as_ref()?.entries(id)else{return Some(false)};
    Some(group.is_some_and(|g|g.textures!=entry.textures))
}
struct Reader;
impl ClientReloadListener for Reader{
    fn prepare(&self,ctx:&ClientReloadContext)->Result<Box<dyn ReloadApply>,ReloadResourceError>{
        let mut snapshot=Snapshot::default();
        for id in ctx.list(){
            let location=id.to_string();
            let Some((namespace,path))=location.split_once(':')else{continue};
            let Some((directory,path))=path.split_once('/')else{continue};
            let grouped=directory==GROUP;
            if !grouped && directory!=INDIVIDUAL{continue}
            let Some(bytes)=ctx.read(id)else{continue};
            if let Some(entry)=parse(bytes,grouped){
                let entries=if grouped{&mut snapshot.groups}else{&mut snapshot.symbols};
                entries.insert(format!("{namespace}:{path}"),entry);
            }else{eprintln!("Stargate Journey: invalid client symbol definition {location}");}
        }
        Ok(<dyn ReloadApply>::new(move||*LIVE.write().unwrap_or_else(|e|e.into_inner())=Some(snapshot)))
    }
}
pub(crate) fn register(event:&mut AddClientReloadListenersEvent<'_>){
    let id=Identifier::parse("sgjourney:client_symbols").expect("valid listener ID");
    let converter=FileToIdConverter::json(ROOT).expect("original resource-pack root");
    if let Err(error)=event.listeners.add_listener(id,converter,Arc::new(Reader)){
        eprintln!("Stargate Journey symbols listener: {error:?}");
    }
}

#[cfg(test)]mod tests{
    use super::*;
    #[test]fn old_or_new_namespaces_resolve_after_both_registries_are_loaded(){
        let row=ROWS.iter().find(|r|r.2!=r.3).unwrap();
        let first=serde_json::json!({(NAME):"local.title",(TEXTURES):row.2,(SET):"pack:nested/set"});
        let common=serde_json::json!({(NAME):"shared.title",(TEXTURES):row.3});
        let mut s=Snapshot::default();
        s.symbols.insert(row.1.to_owned(),parse(&serde_json::to_vec(&first).unwrap(),false).unwrap());
        assert_eq!(s.selected(row.0,false).unwrap().1.name,"local.title");
        s.groups.insert("pack:nested/set".to_owned(),parse(&serde_json::to_vec(&common).unwrap(),true).unwrap());
        let (entry,selected)=s.selected(row.0,false).unwrap();
        assert_eq!(selected.name,"shared.title");
        let (donor,option)=composition(entry,selected).unwrap();
        let found=ROWS.iter().find(|r|r.0==donor).unwrap();
        assert_eq!(if option{found.2}else{found.3},row.3);
        assert_eq!(s.selected(row.0,true).unwrap().1.name,"local.title");
        assert!(baked(&selected.textures[0]).is_some());
        assert!(baked("unknown:fresh_texture").is_none());
    }
}
