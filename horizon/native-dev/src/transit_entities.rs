//! Shared identity-preserving movement for rings and wormholes. The SDK carries riders with their vehicle.
use mod_api::{EntityRef, PlayerRef, LevelRef, ServerHost, GameMode, RemovalReason};
use std::collections::BTreeSet;

pub(crate) mod source{include!("wormhole_travelers_generated.rs");}
pub(crate) fn register_stats(registrar:&mut dyn mod_api::Registrar){
    for &id in source::CUSTOM_STATS{
        if let Err(error)=registrar.register_custom_stat(id){eprintln!("Stargate Journey statistic {id}: {error}");}
    }
}
pub(crate) fn player(h:&mut dyn ServerHost,e:EntityRef)->Option<PlayerRef>{
    if e.kind(h)?.id(h)!="minecraft:player"{return None}
    let id=e.uuid(h)?;
    h.player(id)
}
pub(crate) fn privileged(host:&dyn ServerHost,player:Option<PlayerRef>)->bool{
    matches!(player.and_then(|p|p.game_mode(host)),Some(GameMode::Creative|GameMode::Spectator))
}
pub(crate) fn alive(host:&dyn ServerHost,e:EntityRef)->bool{
    e.added_to_level(host) && host.living(e).is_none_or(|l|l.health(host).is_some_and(|v|v>0.))
}
pub(crate) fn fatal(host:&mut dyn ServerHost,entity:EntityRef,damage:&str){
    if host.living(entity).is_some(){let _=entity.hurt(host,damage,f32::MAX,None,None);}
    else{let _=entity.remove(host,RemovalReason::Killed);}
}

fn post_order<T:Copy,K:Ord>(root:T,key:impl Fn(T)->K,mut children:impl FnMut(T)->Vec<T>)->Vec<T>{
    let mut seen=BTreeSet::new();
    let mut work=vec![(root,false)];
    let mut completed=Vec::new();
    while let Some((node,visited))=work.pop(){
        if visited{completed.push(node)}
        else if seen.insert(key(node)){
            work.push((node,true));
            work.extend(children(node).into_iter().rev().map(|child|(child,false)));
        }
    }
    completed
}
pub(crate) fn group(host:&mut dyn ServerHost,root:EntityRef)->Vec<(EntityRef,Option<PlayerRef>)>{
    post_order(root,|entity|entity.id(),|e|e.passengers(host).unwrap_or_default())
        .into_iter().map(|e|(e,player(host,e))).collect()
}

pub(crate) fn move_root(host:&mut dyn ServerHost,entity:EntityRef,from:LevelRef,to:LevelRef,
    position:[f64;3],rotation:Option<[f32;2]>,motion:Option<[f64;3]>)->bool {
    if entity.level(host)!=Some(from)||entity.is_passenger(host)!=Some(false){return false}
    let player=player(host,entity);
    if player.is_some_and(|p|p.is_fake(host)==Some(true)) && from!=to {return false}
    if from==to {
        if !entity.teleport_to(host,position,rotation){return false}
        if let Some(v)=motion{
            if let Some(p)=player{let _=p.set_velocity(host,v);}else{let _=entity.set_velocity(host,v);}
        }
        return true
    }
    // The source handle is invalidated on a successful non-player dimensional move.
    // Set its transformed momentum before the engine copies it to the new entity.
    let old=motion.and_then(|_|entity.velocity(host));
    let adjusted=player.is_none() && motion.zip(old).is_some_and(|(v,_)|entity.set_velocity(host,v));
    let requested=entity.teleport_to_level(host,to.dimension_id(),position,rotation);
    if !requested || (player.is_none() && entity.added_to_level(host) && entity.level(host)==Some(from)){
        if adjusted && let Some(old)=old{let _=entity.set_velocity(host,old);}
        return false
    }
    true
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn passengers_are_handled_before_their_root_once_even_with_duplicate_refs(){
        let nodes=post_order(1,|n|n,|n|match n{1=>vec![2,3],2=>vec![4],3=>vec![4,1],_=>vec![]});
        assert_eq!(nodes,vec![4,2,3,1]);
    }
}

