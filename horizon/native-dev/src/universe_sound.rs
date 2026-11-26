//! Original Universe dial-start, mechanical spin loop and per-encoded-symbol sounds.
use super::{one_shot,start_loop};
use crate::dial_animation::DialAnimation;
use crate::milky_way::family_portal::universe_motion::{integer,symbols};
use crate::milky_way_generated::{RING_FADE_TICKS,RING_LOOP_VOLUME,RING_START_VOLUME};
use mod_api::{BlockEntityRef,ClientHost,Compound,SoundRef};
use std::sync::Mutex;
use std::collections::BTreeMap;

pub(crate) struct Profile{
    pub start:&'static str,pub volume:f32,pub incoming_start:i64,
}
struct State {
    entity:BlockEntityRef, buffered:bool, spinning:bool, incoming:Option<i64>,
    playing:Option<SoundRef>, stop_at:Option<i64>, encoded:i32,
}
static STATES:Mutex<BTreeMap<[i32;3],State>>=Mutex::new(BTreeMap::new());
fn stop(host:&dyn ClientHost,state:&mut State){
    if let Some(sound)=state.playing.take(){let _=sound.stop(host);}
    state.stop_at=None;
}
pub(super) fn prune(host:&dyn ClientHost){
    if let Ok(mut states)=STATES.lock(){
        states.retain(|_,s|{
            if s.entity.position(host).is_some(){true}else{stop(host,s);false}
        });
    }
}
pub(super) fn tick(host:&dyn ClientHost,entity:BlockEntityRef,pos:[i32;3],at:[f64;3],nbt:&Compound,
                   profile:Option<&Profile>,rotation:&[Option<&str>;3],now:i64){
    let mut guard=match STATES.lock(){Ok(g)=>g,Err(_)=>return};
    if guard.get(&pos).is_some_and(|s|s.entity!=entity) && let Some(mut old)=guard.remove(&pos){stop(host,&mut old);}
    let manual=crate::milky_way::manual::has_manual(nbt);
    let discrete=profile.is_none() && integer(nbt,"current_symbol").is_some() && !manual;
    let encoded=integer(nbt,"symbol_buffer").unwrap_or(0).max(0);
    let pending=discrete && (encoded as usize)<symbols(nbt).len();
    if profile.is_none() && !pending && !manual && !guard.contains_key(&pos){return}
    let buffered=profile.is_some() && !symbols(nbt).is_empty();
    let spinning=pending || (profile.is_some() || manual) && integer(nbt,"rotation").zip(integer(nbt,"old_rotation")).is_some_and(|(a,b)|a!=b);
    let incoming=profile.and_then(|p|DialAnimation::from_nbt(nbt).filter(|a|!a.outgoing()).map(|a|a.started_at()+p.incoming_start))
        .filter(|t|now>=*t);
    let state=guard.entry(pos).or_insert_with(||State{entity,buffered,spinning:false,incoming:None,playing:None,stop_at:None,encoded});
    if let Some(profile)=profile && ((!state.buffered && buffered) || incoming.is_some_and(|t|state.incoming!=Some(t) && now.saturating_sub(t)<=2)){
        let _=one_shot(host,profile.start,at,profile.volume);
    }
    if spinning && (!state.spinning || (discrete && encoded!=state.encoded)){
        stop(host,state);
        if !manual && let Some(startup)=rotation[0]{let _=one_shot(host,startup,at,RING_START_VOLUME);}
        if let Some(loop_id)=rotation[1]{state.playing=start_loop(host,loop_id,at,RING_LOOP_VOLUME,RING_FADE_TICKS);}
    }
    if !spinning && state.spinning && let Some(sound)=state.playing{
        let _=sound.fade(host,0.,RING_FADE_TICKS);
        state.stop_at=Some(now+i64::from(RING_FADE_TICKS));
    }
    if state.stop_at.is_some_and(|end|now>=end){stop(host,state);}
    state.buffered=buffered;state.spinning=spinning;state.incoming=incoming;state.encoded=encoded;
    if profile.is_none() && !manual && state.playing.is_none(){guard.remove(&pos);}
}
