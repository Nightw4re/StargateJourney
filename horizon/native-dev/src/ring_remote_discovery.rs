//! Horizon supplies asynchronous chunk tickets for Java's Level.getChunk lookup.
use super::{original,Action,dispatch};
use mod_api::{LevelRef,Registrar,ServerHost,TicketController,TicketOwner,ValidateTicketsEvent};
use std::{collections::{BTreeSet,VecDeque},sync::{Mutex,OnceLock}};
type Pos=[i32;3];
type Chunk=[i32;2];
static CONTROLLER:OnceLock<TicketController>=OnceLock::new();
static QUEUE:Mutex<VecDeque<Request>>=Mutex::new(VecDeque::new());
struct Request{dimension:String,center:Pos,player:u128,action:Action,wait:u16,held:BTreeSet<Chunk>}
pub(super) fn register(r:&mut dyn Registrar){
    let _=CONTROLLER.set(r.register_ticket_controller("ring_remote",true));
}
pub(crate) fn validate(e:&mut ValidateTicketsEvent<'_>){
    if CONTROLLER.get()==Some(&e.controller){for (owner,_) in e.validation.block_tickets(){e.validation.remove_block_tickets(owner);}}
}
fn window(center:Pos)->impl Iterator<Item=Chunk>{
    original::source_chunks(center[0]).flat_map(move|x|original::source_chunks(center[2]).map(move|z|[x,z]))
}
fn ready(h:&dyn ServerHost,l:LevelRef,p:Pos)->bool{
    window(p).all(|c|l.chunk_ref(h,c).is_some_and(|chunk|chunk.loaded(h)))
}
pub(super) fn begin(h:&mut dyn ServerHost,l:LevelRef,center:Pos,player:u128,action:Action){
    let queued=QUEUE.lock().unwrap().iter().any(|r|r.center==center&&r.dimension==l.dimension_id());
    if !queued && ready(h,l,center){dispatch(h,l,center,player,action);return}
    QUEUE.lock().unwrap().push_back(Request{dimension:l.dimension_id().into(),center,player,action,wait:0,held:BTreeSet::new()});
}
fn release(h:&mut dyn ServerHost,r:&mut Request){
    if let (Some(l),Some(&key))=(h.level(&r.dimension),CONTROLLER.get()){
        for c in std::mem::take(&mut r.held){
            if let Some(chunk)=l.chunk_ref(h,c){chunk.set_mod_forced(h,key,TicketOwner::Block(r.center),false,false);}
        }
    }
}
enum Outcome{Ready,Waiting,Unavailable}
fn prepare(h:&mut dyn ServerHost,l:LevelRef,r:&mut Request)->Outcome{
    let Some(&key)=CONTROLLER.get()else{return Outcome::Unavailable};
    inspect_window(r.center,|c|{
        let chunk=l.chunk_ref(h,c)?;
        if !chunk.loaded(h) && !r.held.contains(&c){
            if !chunk.set_mod_forced(h,key,TicketOwner::Block(r.center),true,false){return None}
            r.held.insert(c);
        }
        Some(chunk.loaded(h))
    })
}
fn inspect_window(center:Pos,mut read:impl FnMut(Chunk)->Option<bool>)->Outcome{
    let mut all_loaded=true;
    for c in window(center){
        match read(c){None=>return Outcome::Unavailable,Some(false)=>all_loaded=false,Some(true)=>{}}
    }
    if all_loaded{Outcome::Ready}else{Outcome::Waiting}
}
pub(crate) fn tick(h:&mut dyn ServerHost){
    let pending=std::mem::take(&mut *QUEUE.lock().unwrap());
    let mut busy=BTreeSet::new();let mut waiting=VecDeque::new();
    for mut r in pending{
        let owner=(r.dimension.clone(),r.center);
        if busy.contains(&owner){waiting.push_back(r);continue}
        if let Some(l)=h.level(&r.dimension) && h.player(r.player).and_then(|p|p.level(h))==Some(l){
            match prepare(h,l,&mut r){
                Outcome::Ready=>dispatch(h,l,r.center,r.player,r.action),
                Outcome::Waiting if r.wait<200=>{
                    r.wait+=1;busy.insert(owner);waiting.push_back(r);continue
                },
                Outcome::Waiting|Outcome::Unavailable=>{
                    if let Some(p)=h.player(r.player){let _=p.action_bar(h,super::remote_error(original::NO_RINGS,original::NO_RINGS_COLOR));}
                }
            }
        }
        release(h,&mut r);
    }
    let mut queue=QUEUE.lock().unwrap();waiting.append(&mut *queue);*queue=waiting;
}
pub(crate) fn unload(h:&mut dyn ServerHost,dim:Option<&str>){
    let pending=std::mem::take(&mut *QUEUE.lock().unwrap());
    let (discard,mut keep):(VecDeque<_>,VecDeque<_>)=pending.into_iter().partition(|r|dim.is_none_or(|id|id==r.dimension));
    for mut r in discard{release(h,&mut r);}
    QUEUE.lock().unwrap().append(&mut keep);
}
pub(crate) fn clear(){
    QUEUE.lock().unwrap().clear();
}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn wait_until_entire_area_is_ready(){
        let mut checked=Vec::new();
        assert!(matches!(inspect_window([0,0,0],|c|{checked.push(c);Some(c!=[0,0])}),Outcome::Waiting));
        assert_eq!(checked.len(),9);
        assert!(matches!(inspect_window([0,0,0],|_|Some(true)),Outcome::Ready));
        assert!(matches!(inspect_window([0,0,0],|_|None),Outcome::Unavailable));
    }
    #[test]fn discovery_keeps_java_negative_chunk_window_and_order(){
        assert_eq!(window([-1,70,16]).collect::<Vec<_>>(),[[-2,0],[-2,1],[-2,2],[-1,0],[-1,1],[-1,2],[0,0],[0,1],[0,2]]);
    }
}

