//! Client-only java.util.Random and transient countdown per visible gate.
use std::collections::BTreeMap;
use std::hash::{BuildHasher,RandomState};
use std::sync::Mutex;
use mod_api::{BlockEntityRef,ClientHost,LegacyRandom,RandomSource};
use super::Pos;
use crate::milky_way_generated::{UNSTABLE_CHANCE,UNSTABLE_SPAN};

struct Flash { entity:BlockEntityRef, rng:LegacyRandom, remaining:i32, tick:i64 }
static VISIBLE:Mutex<BTreeMap<Pos,Flash>>=Mutex::new(BTreeMap::new());

fn advance(remaining:i32,low:bool,rng:&mut LegacyRandom)->i32{
    if remaining>0{return remaining-1}
    if low && rng.next_float()<=UNSTABLE_CHANCE {
        let [lo,hi]=UNSTABLE_SPAN;
        lo+rng.next_int_bound(hi-lo).expect("valid Java flash duration")
    }else{0}
}

pub(crate) fn tick(host:&dyn ClientHost,entity:BlockEntityRef,pos:Pos,connected:bool,low:bool){
    let Some(tick)=entity.level(host).and_then(|l|l.game_time(host))else{return};
    let Ok(mut all)=VISIBLE.lock()else{return};
    if all.get(&pos).is_some_and(|old|old.entity!=entity){all.remove(&pos);}
    if !connected {
        // While disconnecting Java retains its last unstable flag for the remaining horizon.
        // Discard the client instance when its containing chunk unloads.
        return;
    }
    let effect=all.entry(pos).or_insert_with(||Flash{
        entity,rng:LegacyRandom::new(RandomState::new().hash_one((pos,tick)) as i64),remaining:0,tick:i64::MIN
    });
    if effect.tick!=tick{effect.remaining=advance(effect.remaining,low,&mut effect.rng);effect.tick=tick;}
}
pub(crate) fn active(host:&dyn ClientHost,pos:Pos)->bool{
    VISIBLE.lock().ok().and_then(|all|all.get(&pos).map(|v|v.remaining>0 && v.entity.position(host)==Some(pos))).unwrap_or(false)
}
pub(crate) fn prune(host:&dyn ClientHost){
    if let Ok(mut all)=VISIBLE.lock(){all.retain(|_,v|v.entity.position(host).is_some());}
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn low_power_flashes_follow_java_rng_and_finish_after_recharge(){
        let mut rng=LegacyRandom::new(42);
        let mut model=LegacyRandom::new(42);
        let mut remaining=0;let mut bursts=0;
        for _ in 0..1500{
            let expected=if remaining>0{remaining-1}else if model.next_float()<=UNSTABLE_CHANCE{
                bursts+=1;UNSTABLE_SPAN[0]+model.next_int_bound(UNSTABLE_SPAN[1]-UNSTABLE_SPAN[0]).unwrap()
            }else{0};
            remaining=advance(remaining,true,&mut rng);assert_eq!(remaining,expected);
        }
        assert!(bursts>0);
        assert_eq!(advance(2,false,&mut rng),1);
        assert_eq!(advance(0,false,&mut rng),0);
    }
}
