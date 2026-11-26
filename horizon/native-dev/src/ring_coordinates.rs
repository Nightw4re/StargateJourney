//! Java's coordinate overload reads the block entity at the pointed-to block before consulting the ID registry.
use super::{history::{self,Destination},identity::{self,Id},Origin,Pos};
use crate::gate_loading;
use mod_api::{LevelRef,ServerHost,Tag};
use std::{collections::BTreeMap,sync::{LazyLock,Mutex}};
struct Probe{source_id:Id,target:Pos,origin:Origin,player:u128,lease:gate_loading::LeaseId,wait:u16}
type Pending=BTreeMap<(String,Pos),Probe>;
static PENDING:LazyLock<Mutex<Pending>>=LazyLock::new(Mutex::default);
pub(super) fn reserved(dim:&str,pos:Pos)->bool{PENDING.lock().unwrap().contains_key(&(dim.into(),pos))}
pub(super) fn clear(){PENDING.lock().unwrap().clear();}
pub(crate) fn unload(h:&mut dyn ServerHost,dim:&str){
    let jobs=take(dim);for (_key,r) in jobs{gate_loading::release(h,r.lease);}
}
fn take(dim:&str)->Pending{
    let mut all=PENDING.lock().unwrap();let (ours,keep)=std::mem::take(&mut *all).into_iter().partition(|((world,_),_)|world==dim);*all=keep;ours
}
fn registered(block:bool,live:impl FnOnce()->Option<Id>,network:impl FnOnce(&Id)->Option<(String,Pos)>)->Result<(String,Pos,Id),i32>{
    history::coordinate_lookup(block,||{let id=live()?;network(&id).map(|(dimension,pos)|(dimension,pos,id))})
}
fn lookup(h:&mut dyn ServerHost,l:LevelRef,from:Pos,target:Pos,origin:Origin,player:u128)->Result<(),&'static str>{
    let be=h.block_entity(l,target);
    let block=be.is_some() && super::state(h,l,target).is_some_and(|s|super::source::RINGS.iter().any(|r|s.split('[').next()==Some(r.0)));
    let resolved=registered(block,||{
        let data=be?.data(h)?;
        let Tag::IntArray(symbols)=data.get(&super::source::ID_TAG.into())? else{return None};
        identity::parse_id(symbols)
    }, |id| super::by_id(id));
    let dial=Destination::Coordinates(target);
    match resolved{
        Ok((dim,pos,id))=>super::loading::begin(h,l,origin,from,&dim,pos,id,dial,player),
        Err(code)=>{
            history::record(h,l,from,dial,code);
            let error=history::Failure::feedback("Unknown transport rings",code);
            if let Some(text)=error.translated(){origin.translated(h,l,text);return Err(crate::transporter::panel::DELIVERED)}
            Err(error.message)
        }
    }
}
pub(super) fn begin(h:&mut dyn ServerHost,l:LevelRef,origin:Origin,source:Pos,target:Pos,player:u128)->Result<(),&'static str>{
    if l.in_world_bounds(h,target)==Some(false)||l.is_loaded(h,target){return lookup(h,l,source,target,origin,player)}
    let source_id=super::id_at(l.dimension_id(),source).ok_or("Unknown sending rings")?;
    if super::loading::reserved(l,source){return Err("Transport rings are busy")}
    let lease=gate_loading::hold_route(h,player,l,source,l.dimension_id(),target)?;
    let request=Probe{source_id,target,origin,player,lease,wait:0};
    let inserted=match PENDING.lock().unwrap().entry((l.dimension_id().into(),source)){
        std::collections::btree_map::Entry::Vacant(slot)=>{slot.insert(request);true},
        std::collections::btree_map::Entry::Occupied(_)=>false,
    };
    if inserted{Ok(())}else{gate_loading::release(h,lease);Err("Transport rings are busy")}
}
pub(super) fn tick(h:&mut dyn ServerHost,l:LevelRef){
    let keys:Vec<_>=PENDING.lock().unwrap().keys().filter(|(dim,_)|dim==l.dimension_id()).cloned().collect();
    for key in keys{
        let Some(mut r)=PENDING.lock().unwrap().remove(&key) else{continue};
        let result=if !l.is_loaded(h,key.1)||!l.is_loaded(h,r.target){
            if r.wait<600{r.wait+=1;PENDING.lock().unwrap().insert(key,r);continue}
            Err("Timed out preparing transport rings")
        }else if super::id_at(l.dimension_id(),key.1)!=Some(r.source_id)||r.origin.endpoint(h,l).is_none_or(|row|row.pos!=key.1){
            Err("Sending transport rings have changed")
        }else{lookup(h,l,key.1,r.target,r.origin,r.player)};
        gate_loading::release(h,r.lease);
        if let Err(reason)=result{r.origin.failure(h,l,reason);}
    }
}


#[cfg(test)]mod tests{
    use super::*;
    #[test]fn registered_id_can_redirect_to_a_different_position_and_world(){
        let live=std::array::from_fn(|i|i as i32 + 1);
        let clicked=[4,20,29];
        let registered_pos=[99,110,84];
        assert_ne!(clicked,registered_pos);
        let result=registered(true,||Some(live),|id|(*id==live).then(||("other:world".to_owned(),registered_pos)));
        assert_eq!(result,Ok(("other:world".into(),registered_pos,live)));
        assert_eq!(registered(true,||Some(live),|_|None),Err(history::NO_COORDS));
    }
}
