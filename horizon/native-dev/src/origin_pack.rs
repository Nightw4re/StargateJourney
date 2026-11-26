//! Original client PointOfOrigin loader, resolving the winning name and baked texture donor.
use mod_api::{AddClientReloadListenersEvent,ClientReloadContext,ClientReloadListener,FileToIdConverter,
    Identifier,ReloadApply,ReloadResourceError};
use mod_api::serde_json::{self,Value};
use std::{collections::BTreeMap,sync::{Arc,RwLock}};

include!("origin_pack_generated.rs");

#[derive(Debug,PartialEq)]
struct Entry { name:String, donor:Option<&'static str> }
type Entries=BTreeMap<String,Entry>;
static PUBLISHED:RwLock<Option<Entries>>=RwLock::new(None);

fn record(bytes:&[u8])->Result<Entry,&'static str>{
    let data:Value=serde_json::from_slice(bytes).map_err(|_|"invalid JSON")?;
    let name=data[NAME].as_str().ok_or("invalid translation key")?.to_owned();
    let raw=data[TEXTURE].as_str().ok_or("invalid texture key")?;
    let texture=Identifier::parse(raw).map_err(|_|"invalid texture identifier")?.to_string();
    let donor=ROWS.iter().find(|r|r.2==texture).map(|r|r.0);
    Ok(Entry{name,donor})
}
fn client_id(server:&str)->&str{
    ROWS.iter().find(|row|row.0==server).map_or(server,|row|row.1)
}
pub(crate) fn donor(id:&str)->Option<&str>{
    let store=PUBLISHED.read().unwrap_or_else(|e|e.into_inner());
    match store.as_ref(){Some(rows)=>rows.get(client_id(id))?.donor,None=>Some(id)}
}
pub(crate) fn name(id:&str)->Option<String>{
    let store=PUBLISHED.read().unwrap_or_else(|e|e.into_inner());
    match store.as_ref(){Some(rows)=>rows.get(client_id(id)).map(|entry|entry.name.clone()),
        None=>ROWS.iter().find(|r|r.0==id).map(|r|r.3.to_owned())}
}

struct Reader;
impl ClientReloadListener for Reader{
    fn prepare(&self,context:&ClientReloadContext)->Result<Box<dyn ReloadApply>,ReloadResourceError>{
        let mut next=Entries::new();
        for id in context.list(){
            let Some(bytes)=context.read(id) else{continue};
            match record(bytes){
                Ok(e)=>{
                    if e.donor.is_none(){eprintln!("Stargate Journey origin {id}: texture outside the converted glyph atlases");}
                    next.insert(id.to_string(),e);
                }
                Err(message)=>eprintln!("Stargate Journey origin {id}: {message}"),
            }
        }
        Ok(<dyn ReloadApply>::new(move||*PUBLISHED.write().unwrap_or_else(|e|e.into_inner())=Some(next)))
    }
}
pub(crate) fn register(event:&mut AddClientReloadListenersEvent<'_>){
    let key=Identifier::parse("sgjourney:client_point_of_origin").expect("valid listener ID");
    let converter=FileToIdConverter::json(ROOT).expect("verified Java client path");
    if let Err(error)=event.listeners.add_listener(key,converter,Arc::new(Reader)){
        eprintln!("Stargate Journey origin listener: {error:?}");
    }
}

#[cfg(test)]mod tests{
    use super::*;
    #[test]fn a_winning_pack_can_choose_another_original_glyph_and_its_own_name(){
        let target=ROWS.iter().find(|r|r.0=="sgjourney:abydos").unwrap();
        let value=serde_json::json!({(NAME):"custom.world",(TEXTURE):target.2});
        assert_eq!(record(&serde_json::to_vec(&value).unwrap()),Ok(Entry{name:"custom.world".into(),donor:Some(target.0)}));
        let unknown=serde_json::json!({(NAME):"custom.world",(TEXTURE):"custom:new_art"});
        assert_eq!(record(&serde_json::to_vec(&unknown).unwrap()).unwrap().donor,None);
        assert!(record(br#"{"texture":"missing:name"}"#).is_err());
    }
}
