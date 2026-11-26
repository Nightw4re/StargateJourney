//! The winning pack can select a complete, already baked normal/shiny surface pair.
use super::{ACTIVE,DEFINITIONS,MW_FAMILY,STOCK_SURFACE,SURFACE_FIELDS,Value};
use crate::milky_way::family_portal::baked_film;

#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub(crate) enum Target{Stock,Film(&'static str)}

pub(crate) fn target(server:&str)->Option<Target>{
    ACTIVE.read().unwrap_or_else(|e|e.into_inner()).get(server)?.surface
}
fn in_family(client:&str)->bool{
    client.split_once(':').and_then(|(_,path)|path.split_once('/')).is_some_and(|(family,_)|family==MW_FAMILY)
}
fn extract(profile:&mut Value)->[Value;2]{
    SURFACE_FIELDS.map(|key|profile.as_object_mut().and_then(|obj|obj.remove(key)).unwrap_or(Value::Null))
}
pub(super) fn change(server:&str,expected:&mut Value,actual:&mut Value)->Result<Option<Target>,&'static str>{
    if !DEFINITIONS.iter().any(|row|row.0==server && in_family(row.1)){return Ok(None)}
    let original=extract(expected);
    let winning=extract(actual);
    if original==winning{return Ok(None)}
    let stock:[Value;2]=mod_api::serde_json::from_str(STOCK_SURFACE).map_err(|_|"invalid converted stock surface")?;
    if winning==stock{return Ok(Some(Target::Stock))}
    for &(donor,client,json) in DEFINITIONS{
        if in_family(client) && baked_film(donor).is_some(){
            let mut profile=mod_api::serde_json::from_str(json).map_err(|_|"invalid converted film surface")?;
            if extract(&mut profile)==winning{return Ok(Some(Target::Film(donor)))}
        }
    }
    Err("changed wormhole requires new or mismatched surface materials")
}

#[cfg(test)]
mod tests{
    use super::*;
    use mod_api::serde_json;
    fn original(id:&str)->(&'static str,Value){
        let text=DEFINITIONS.iter().find(|entry|entry.0==id).unwrap().2;
        (text,serde_json::from_str(text).unwrap())
    }
    #[test]fn swap_complete_surfaces_in_both_directions_without_changing_geometry(){
        let movie="sgjourney:milky_way_movie";
        let sg1="sgjourney:milky_way_sg-1";
        for (server,donor,result) in [(movie,sg1,Target::Stock),(sg1,movie,Target::Film(movie))]{
            let(text,mut value)=original(server);
            let(_,donor_value)=original(donor);
            for field in SURFACE_FIELDS{value[field]=donor_value[field].clone();}
            let published=super::super::difference(server,text,&serde_json::to_vec(&value).unwrap()).unwrap().unwrap();
            assert_eq!(published.surface,Some(result));
            assert_eq!(published.bindings,None);
            assert_eq!(baked_film(server).is_some(),server==movie);
        }
        let (text,mut changed)=original(sg1);
        changed[SURFACE_FIELDS[0]]=original(movie).1[SURFACE_FIELDS[0]].clone();
        assert!(super::super::difference(sg1,text,&serde_json::to_vec(&changed).unwrap()).is_err());
        let unrelated="sgjourney:pegasus_atlantis";
        let(text,mut value)=original(unrelated);
        for field in SURFACE_FIELDS{value[field]=original(movie).1[field].clone();}
        assert!(super::super::difference(unrelated,text,&serde_json::to_vec(&value).unwrap()).is_err());
    }
}
