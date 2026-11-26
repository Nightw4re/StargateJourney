//! SGJourney's fictional ore reactions; Java supplies the probabilities, thresholds and variants.
use std::cell::RefCell;
use std::collections::BTreeMap;
use std::sync::{LazyLock,Mutex};
use mod_api::{BlockInteraction,BlockKey,BlockState,BlockUpdateFlags,ExplosionDetonateEvent,ExplosionInteraction,
    ExplosionSettings,ExplosionStartEvent,Flow,HostTransaction,LevelRef,LevelWriteHost,OnBlockExplodedEvent,RandomSource,
    RandomTickEvent,ServerHost,TickBlockEvent};
type Pos=[i32;3];
#[derive(Clone,Copy,PartialEq)]
pub(super) enum Kind{Inert,Radiating,Convertible(&'static str)}
include!("ore_reactions_generated.rs");
fn flags()->BlockUpdateFlags{BlockUpdateFlags::NEIGHBORS|BlockUpdateFlags::CLIENTS}
#[path="ore_spread.rs"]mod spread_rule;
use spread_rule::{Action,Change,spread,split,prop,excitement};
pub(super) use spread_rule::rules;
impl<T:RandomSource> spread_rule::Draws for T{
    fn roll(&mut self)->f32{self.next_float()}
    fn between(&mut self,min:i32,max:i32)->Option<i32>{self.next_int_between(min,max).ok()}
}

pub(super) fn random_tick(host:&mut dyn LevelWriteHost,e:&RandomTickEvent,keys:&BTreeMap<&'static str,BlockKey>)->Flow{
    let Some(state)=host.state_string(e.state)else{return Flow::Continue};
    let Some(value)=excitement(&state).filter(|n|*n>0)else{return Flow::Cancel};
    let Some(mut rng)=host.random()else{return Flow::Cancel};
    let pos=[e.pos.x,e.pos.y,e.pos.z];
    if rng.next_float()>release_chance(value){host.set_random(rng);return Flow::Cancel}
    let (radius,remaining)=decay(value);
    let finished = spread(&mut rng, pos, radius, host,
        |host, p| { let state = host.block_state(p)?; Some((state, host.state_string(state)?)) },
        |host, rng, Change(p, before, action)| {
            // Java applies each mutation before visiting the next cell. Neighbor callbacks
            // can change later targets and consume the same random stream.
            if !host.set_random(rng.clone()) { return false; }
            match action {
                Action::Set(id) => {
                    if let Some(state) = host.block_state_id(&id) { host.set_block(p,state,flags()); }
                }
                Action::Arm => {
                    if let Some(key) = host.state_block(before).and_then(|id| keys.get(id)).copied()
                        && let Some(state) = host.state_with_property(before, UNSTABLE, "true") {
                        host.set_block(p, state, flags());
                        if let Some(mut current) = host.random() {
                            let delay = current.next_int_between(FUSE.0, FUSE.1).ok();
                            if host.set_random(current) && let Some(delay) = delay {
                                host.schedule_block_tick(p, key, delay);
                            }
                        }
                    }
                }
            }
            let Some(current) = host.random() else { return false; };
            *rng = current;
            true
        });
    if finished && host.set_random(rng)
        && let Some(decayed) = host.state_with_property(e.state, EXCITEMENT, &remaining.to_string()) {
        host.set_block(pos, decayed, flags());
    }
    Flow::Cancel
}

// Server callbacks can launch explosions, while scheduled block callbacks alone can queue native block ticks.
type Job=(String,Pos);
thread_local!{static SCHEDULE:RefCell<Option<(Job,i32,bool)>>=const{RefCell::new(None)};}
static DUE:Mutex<Vec<(String,Pos,&'static str)>>=Mutex::new(Vec::new());
static BLASTS:LazyLock<Mutex<BTreeMap<(String,[u64;3]),Vec<(bool,crate::protected_explosions::Source)>>>>=LazyLock::new(Default::default);
fn arm(host:&mut dyn ServerHost,level:LevelRef,p:Pos,before:BlockState,delay:Option<i32>)->bool{
    let Some(s)=host.block_state_string(before)else{return false};
    let Some(state)=host.block_state_id(&with_unstable(&s))else{return false};
    if state!=before && !matches!(level.set_block(host,p,state,flags()),Ok(true)){return false}
    let delay = delay.or_else(|| level.with_random(host, |rng| rng.next_int_between(FUSE.0, FUSE.1).ok()).flatten());
    let ok = delay.is_some_and(|delay| {
        let job=(level.dimension_id().to_owned(),p);
        let previous=SCHEDULE.with(|s|s.replace(Some((job,delay,false))));
        level.block_tick(host,p);
        SCHEDULE.with(|s|s.replace(previous)).is_some_and(|(_,_,done)|done)
    });
    if !ok && state!=before && level.block_state(host,p)==Some(state){let _=level.set_block(host,p,before,flags());}
    ok
}
fn with_unstable(state:&str)->String{
    state.replace(&format!("{UNSTABLE}=false"),&format!("{UNSTABLE}=true"))
}
pub(super) fn scheduled(host:&mut dyn LevelWriteHost,e:&TickBlockEvent,key:BlockKey,id:&'static str)->Flow{
    let p=[e.pos.x,e.pos.y,e.pos.z];
    let dim=e.dimension.key().id().to_string();
    if SCHEDULE.with(|slot|{
        let mut slot=slot.borrow_mut();
        if let Some(((d,pos),delay,done))=slot.as_mut(){
            if *pos==p && *d==dim{*done=host.schedule_block_tick(p,key,*delay);return true}
        }
        false
    }){return Flow::Cancel}
    if host.state_string(e.state).is_some_and(|s|prop(&s,UNSTABLE)==Some("true")){
        DUE.lock().unwrap().push((dim,p,id));
    }
    Flow::Cancel
}
pub(super) fn hit(host:&mut dyn ServerHost,e:&OnBlockExplodedEvent){
    let Some(level)=host.level(e.explosion.dimension)else{return};
    let Some(mut rng)=level.random(host)else{return};
    let finished = spread(&mut rng, [e.pos.x,e.pos.y,e.pos.z], EXPLOSION_SPREAD, host,
        |host, p| { let state = level.block_state(host,p)?; Some((state, host.block_state_string(state)?)) },
        |host, rng, Change(p, before, action)| {
            if !level.set_random(host, rng.clone()) { return false; }
            match action {
                Action::Arm => { arm(host, level, p, before, None); }
                Action::Set(id) => {
                    if let Some(state) = host.block_state_id(&id) { let _ = level.set_block(host,p,state,flags()); }
                }
            }
            let Some(current) = level.random(host) else { return false; };
            *rng = current;
            true
        });
    if finished { level.set_random(host,rng); }
}
pub(crate) fn start(host:&mut dyn ServerHost,e:&ExplosionStartEvent){
    let blast=e.explosion;
    let should_break=matches!(blast.interaction,BlockInteraction::Destroy|BlockInteraction::DestroyWithDecay);
    BLASTS.lock().unwrap().entry((blast.dimension.into(),blast.center.map(f64::to_bits))).or_default().push((should_break,crate::protected_explosions::Source::capture(host,blast.owner)));
}
pub(crate) fn detonate(host:&mut dyn ServerHost,e:&mut ExplosionDetonateEvent){
    let key=(e.dimension.to_owned(),e.center.map(f64::to_bits));
    let Some((should_break,owner))=BLASTS.lock().unwrap().get_mut(&key).and_then(Vec::pop) else{return};
    let Some(level)=host.level(e.dimension)else{return};
    crate::protected_explosions::filter(host,level,owner,e.blocks);
    if !should_break{return}
    let retained= TYPES.iter().filter(|r|r.1!=Kind::Radiating).filter_map(|r|host.block_key(r.0)).collect::<Vec<_>>();
    e.blocks.retain(|&p|{
        let Some(before)=level.block_state(host,p)else{return true};
        if !retained.contains(&before.block()){return true}
        let Some(s)=host.block_state_string(before)else{return true};
        let Some((_,kind,_))=rules(split(&s))else{return true};
        if kind==Kind::Radiating{return true}
        if prop(&s,UNSTABLE)==Some("true"){return false}
        !arm(host,level,p,before,None)
    });
}
pub(crate) fn flush(host:&mut dyn ServerHost,level:LevelRef){
    let dim=level.dimension_id();
    BLASTS.lock().unwrap().retain(|(world,_),_|world!=dim);
    let jobs={
        let mut due=DUE.lock().unwrap();
        let (jobs,other):(Vec<_>,Vec<_>)=std::mem::take(&mut *due).into_iter().partition(|j|j.0==dim);
        *due=other;
        jobs
    };
    for (_,p,id) in jobs{
        let Some(original)=level.block_state(host,p)else{
            DUE.lock().unwrap().push((dim.to_owned(),p,id));continue
        };
        let Some(s)=host.block_state_string(original)else{continue};
        if split(&s)!=id || prop(&s,UNSTABLE)!=Some("true"){continue}
        let Some((_,_,radius))=rules(id)else{continue};
        let Some(air)=host.block_state_id("minecraft:air")else{continue};
        let fired=host.transaction(|host,_|{
            if !matches!(level.set_block(host,p,air,flags()),Ok(true)){return Err(())}
            level.explode(host,None,p.map(f64::from),radius,false,ExplosionInteraction::Block,ExplosionSettings::default()).map_err(|_|())
        });
        if fired.is_err(){
            if level.block_state(host,p)==Some(air){let _=level.set_block(host,p,original,flags());}
            if level.block_state(host,p)==Some(original) && !arm(host,level,p,original,Some(1)){
                DUE.lock().unwrap().push((dim.to_owned(),p,id));
            }
        }
    }
}
pub(crate) fn clear(){DUE.lock().unwrap().clear();BLASTS.lock().unwrap().clear();}
