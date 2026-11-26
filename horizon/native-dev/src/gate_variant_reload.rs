//! Client resource-pack overrides for the two permanent glyph registry references.
use mod_api::{AddClientReloadListenersEvent, ClientReloadContext, ClientReloadListener,
    FileToIdConverter, Identifier, ReloadApply, ReloadResourceError};
use mod_api::serde_json::{self, Value};
use std::{collections::BTreeMap, sync::{Arc,RwLock}};

include!("gate_variant_reload_generated.rs");

#[path="gate_glyph_styles.rs"]
pub(crate) mod styles;
#[path="universe_view_pack.rs"] pub(crate) mod universe_view;

type Bindings = [Option<String>; 2];
#[path="gate_surface_reload.rs"]
pub(crate) mod surface;
#[derive(Debug,PartialEq,Clone)]
struct Change {
    model:Option<[Option<bool>;2]>,
    bindings:Option<Bindings>,
    surface:Option<surface::Target>,
    styles:Option<Arc<[styles::Style]>>,
}
type Snapshot = BTreeMap<&'static str, Change>;
static ACTIVE: RwLock<Snapshot> = RwLock::new(BTreeMap::new());
static STOCK:RwLock<Snapshot>=RwLock::new(BTreeMap::new());
pub(crate) fn visuals(stock:Option<&str>,server:&str)->(Option<Bindings>,Option<Arc<[styles::Style]>>){
    let (store,key)=stock.map_or((&ACTIVE,server),|key|(&STOCK,key));
    let entries=store.read().unwrap_or_else(|error|error.into_inner());
    entries.get(key).map_or((None,None),|v|(v.bindings.clone(),v.styles.clone()))
}


pub(crate) fn has_listener_entry(server: &str) -> bool {
    DEFINITIONS.iter().any(|row| row.0 == server)
}
pub(crate) fn overrides(server: &str) -> Option<Bindings> {
    ACTIVE.read().unwrap_or_else(|error|error.into_inner()).get(server).and_then(|row|row.bindings.clone())
}

pub(crate) fn model_flags(server:&str)->Option<[Option<bool>;2]>{
    ACTIVE.read().unwrap_or_else(|e|e.into_inner()).get(server)?.model
}
fn change_model(server:&str,old:&mut Value,winning:&mut Value)->Result<Option<[Option<bool>;2]>,&'static str>{
    if !crate::milky_way::family_portal::has_locking_mesh(server){return Ok(None)}
    let keys=[MOVIE_PRIMARY_CHEVRON,MOVIE_CHEVRON_LOCKING];
    if keys.iter().all(|key|old[STARGATE_MODEL].get(key)==winning[STARGATE_MODEL].get(key)){return Ok(None)}
    let mut values=[None;2];
    let before=old[STARGATE_MODEL].as_object_mut().ok_or("missing original stargate model")?;
    let after=winning[STARGATE_MODEL].as_object_mut().ok_or("missing pack stargate model")?;
    for (i,key) in keys.into_iter().enumerate(){
        before.remove(key);
        if let Some(value)=after.remove(key){values[i]=Some(value.as_bool().ok_or("invalid movie model flag")?);}
    }
    Ok(Some(values))
}
fn take_bindings(profile: &mut Value) -> Option<Bindings> {
    let model=profile.get_mut(GLYPHS)?.as_object_mut()?;
    let mut result=[None,None];
    for (slot,key) in FIELDS.iter().enumerate() {
        if let Some(value)=model.remove(*key) {
            let name=value.as_str()?;
            result[slot]=Some(Identifier::parse(name).ok()?.to_string());
        }
    }
    Some(result)
}

fn difference(server:&str,original:&str,winning:&[u8]) -> Result<Option<Change>, &'static str> {
    let mut expected: Value=serde_json::from_str(original).map_err(|_|"invalid generated client definition")?;
    let mut actual: Value=serde_json::from_slice(winning).map_err(|_|"invalid client JSON")?;
    let base=take_bindings(&mut expected).ok_or("invalid generated glyph bindings")?;
    let result=take_bindings(&mut actual).ok_or("invalid resource-pack glyph bindings")?;
    let model=change_model(server,&mut expected,&mut actual)?;
    let styles=styles::change(server,&mut expected,&mut actual)?;
    let surface=surface::change(server,&mut expected,&mut actual)?;
    // Other fields depend on pre-baked surfaces, materials and models. Require the
    // upstream definition for those until their codecs have a live renderer.
    if expected!=actual { return Err("resource pack changed fields outside the supported glyph bindings"); }
    let bindings=(base!=result).then_some(result);
    Ok((bindings.is_some()||surface.is_some()||styles.is_some()||model.is_some()).then_some(Change{bindings,surface,styles,model}))
}

fn stock_difference(source:&str,order:&[&str],bytes:&[u8])->Result<Option<Change>,&'static str>{
    let mut expected:Value=serde_json::from_str(source).map_err(|_|"invalid generated stock profile")?;
    let mut actual:Value=serde_json::from_slice(bytes).map_err(|_|"invalid stock client JSON")?;
    let base=take_bindings(&mut expected).ok_or("invalid compiled stock glyphs")?;
    let result=take_bindings(&mut actual).ok_or("invalid client stock glyphs")?;
    let styles=styles::change_for(order,&mut expected,&mut actual)?;
    if expected!=actual{return Err("stock model fields outside supported glyph bindings and styles changed")}
    let bindings=(result!=base).then_some(result);
    Ok((bindings.is_some()||styles.is_some()).then_some(Change{bindings,styles,surface:None,model:None}))
}
struct Reader;
impl ClientReloadListener for Reader {
    fn prepare(&self,ctx:&ClientReloadContext)->Result<Box<dyn ReloadApply>,ReloadResourceError>{
        let mut next=Snapshot::new();
        let mut stock=Snapshot::new();
        let mut universe=None;
        for key in ctx.list() {
            let id=key.to_string();
            let Some(bytes)=ctx.read(key) else {continue};
            if let Some((lookup,source,order))=super::super::family_portal::stock_glyph_profile(&id){
                match stock_difference(source,order,bytes){
                    Ok(Some(change))=>{stock.insert(lookup,change);}
                    Ok(None)=>{}
                    Err(error)=>eprintln!("Stargate Journey stock profile {id}: {error}"),
                }
            }
            if id==universe_view::ID{
                match universe_view::read(bytes){Ok(value)=>universe=Some(value),Err(error)=>eprintln!("Stargate Journey Universe profile {id}: {error}")}
            }
            for &(server,_,source) in DEFINITIONS.iter().filter(|row|row.1==id) {
                match difference(server,source,bytes){
                    Ok(Some(binding))=>{ next.insert(server,binding); }
                    Ok(None)=>{}
                    Err(error)=>eprintln!("Stargate Journey client variant {id}: {error}"),
                }
            }
        }
        Ok(<dyn ReloadApply>::new(move||{
            *STOCK.write().unwrap_or_else(|error|error.into_inner())=stock;
            universe_view::apply(universe);
            *ACTIVE.write().unwrap_or_else(|error|error.into_inner())=next;
        }))
    }
}
pub(crate) fn register(event:&mut AddClientReloadListenersEvent<'_>){
    let id=Identifier::parse("sgjourney:client_gate_variants").expect("valid listener ID");
    let converter=FileToIdConverter::json(ROOT).expect("verified Java directory");
    if let Err(error)=event.listeners.add_listener(id,converter,Arc::new(Reader)){
        eprintln!("Stargate Journey client gate variant listener: {error:?}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]fn stock_shader_controls_update_only_the_resource_chosen_by_the_gate(){
        for id in ["sgjourney:classic/classic","sgjourney:pegasus/pegasus","sgjourney:pegasus/pegasus_back_chevron","sgjourney:andromeda/andromeda","sgjourney:andromeda/andromeda_back_chevron"]{
            let (_,source,order)=crate::milky_way::family_portal::stock_glyph_profile(id).unwrap();
            assert_eq!(stock_difference(source,order,source.as_bytes()),Ok(None));
            let mut winning:Value=serde_json::from_str(source).unwrap();
            winning[GLYPHS][FIELDS[0]]=Value::String("pack:origin".into());
            winning[GLYPHS][order[0]][COLOR_KEY]=serde_json::json!({"r":6,"g":12,"b":24});
            let change=stock_difference(source,order,&serde_json::to_vec(&winning).unwrap()).unwrap().unwrap();
            assert_eq!(change.bindings.unwrap()[0].as_deref(),Some("pack:origin"));
            assert_eq!(change.styles.unwrap()[0].0,0x060c18);
            winning["texture"]=Value::String("pack:new_material".into());
            assert!(stock_difference(source,order,&serde_json::to_vec(&winning).unwrap()).is_err());
        }
        assert!(crate::milky_way::family_portal::stock_glyph_profile("sgjourney:pegasus/atlantis").is_none());
    }
    #[test] fn winning_file_can_replace_or_clear_both_bindings_for_all_registered_variants(){
        assert_eq!(DEFINITIONS.len(),5);
        for &(server,_,source) in DEFINITIONS{
            assert_eq!(difference(server,source,source.as_bytes()),Ok(None));
            let mut replacement:Value=serde_json::from_str(source).unwrap();
            let bindings=replacement[GLYPHS].as_object_mut().unwrap();
            bindings.insert(FIELDS[0].into(),Value::String("sgjourney:abydos".into()));
            bindings.remove(FIELDS[1]);
            let value=difference(server,source,&serde_json::to_vec(&replacement).unwrap()).unwrap();
            if let Some(Change{bindings:Some(result),..})=value{
                assert_eq!(result,[Some("sgjourney:abydos".to_owned()),None]);
            }else{
                assert_eq!(take_bindings(&mut serde_json::from_str(source).unwrap()),Some([Some("sgjourney:abydos".into()),None]));
            }
        }
    }
    #[test] fn movie_lock_can_be_overridden_for_each_baked_material(){
        use mod_api::serde_json;
        for (id,requested) in [("sgjourney:milky_way_movie",false),("sgjourney:milky_way_promo",false),("sgjourney:milky_way_sg-1",true)] {
            let source=DEFINITIONS.iter().find(|row|row.0==id).unwrap().2;
            let mut file:Value=serde_json::from_str(source).unwrap();
            file[STARGATE_MODEL][MOVIE_CHEVRON_LOCKING]=Value::Bool(requested);
            let result=difference(id,source,&serde_json::to_vec(&file).unwrap()).unwrap().unwrap();
            assert_eq!(result.model.unwrap()[1],Some(requested));
            assert!(result.styles.is_none() && result.bindings.is_none() && result.surface.is_none());
            file[STARGATE_MODEL].as_object_mut().unwrap().remove(MOVIE_CHEVRON_LOCKING);
            assert_eq!(difference(id,source,&serde_json::to_vec(&file).unwrap()).unwrap().unwrap().model.unwrap()[1],None);
        }
    }
    #[test] fn unsupported_material_or_bad_glyph_identifier_does_not_publish(){
        let (server,_,source)=DEFINITIONS[0];
        let mut replacement:Value=serde_json::from_str(source).unwrap();
        replacement[GLYPHS][FIELDS[0]]=Value::String("INVALID*".into());
        assert!(difference(server,source,&serde_json::to_vec(&replacement).unwrap()).is_err());
        replacement[GLYPHS].as_object_mut().unwrap().remove(FIELDS[0]);
        replacement["texture"]=Value::String("other:new_material".into());
        assert!(difference(server,source,&serde_json::to_vec(&replacement).unwrap()).is_err());
    }
}
