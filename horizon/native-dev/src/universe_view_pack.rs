//! Client pack can set or clear the same nullable rotation preference as upstream.
use mod_api::serde_json::{self,Value};
use std::sync::RwLock;

include!("universe_view_generated.rs");

static ACTIVE:RwLock<Option<Option<bool>>>=RwLock::new(None);

pub(super) fn read(bytes:&[u8])->Result<Option<bool>,&'static str>{
    let mut source:Value=serde_json::from_str(SOURCE).map_err(|_|"invalid compiled profile")?;
    let mut value:Value=serde_json::from_slice(bytes).map_err(|_|"invalid client profile")?;
    source.as_object_mut().ok_or("invalid compiled profile")?.remove(FIELD);
    let flag=value.as_object_mut().ok_or("invalid client profile")?.remove(FIELD);
    if source!=value{return Err("changed fields outside supported Universe rotation")}
    flag.map(|v|v.as_bool().ok_or("invalid rotation override")).transpose()
}
pub(super) fn apply(value:Option<Option<bool>>){
    *ACTIVE.write().unwrap_or_else(|e|e.into_inner())=value;
}
pub(crate) fn selected(compiled:Option<bool>,user:bool)->bool{
    ACTIVE.read().unwrap_or_else(|e|e.into_inner()).unwrap_or(compiled).unwrap_or(user)
}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn original_universe_model_can_pin_or_release_the_client_preference(){
        let mut profile:Value=serde_json::from_str(SOURCE).unwrap();
        profile.as_object_mut().unwrap().remove(FIELD);
        let read_value=|v:&Value|read(&serde_json::to_vec(v).unwrap());
        assert_eq!(read_value(&profile),Ok(None));
        for forced in [false,true]{
            profile[FIELD]=Value::Bool(forced);
            assert_eq!(read_value(&profile),Ok(Some(forced)));
        }
        profile[FIELD]=Value::String("false".into());
        assert!(read_value(&profile).is_err());
        profile[FIELD]=Value::Bool(true);
        profile["texture"]=Value::String("pack:unconverted".into());
        assert!(read_value(&profile).is_err());
    }
}
