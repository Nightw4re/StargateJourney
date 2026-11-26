//! Lazily perform Java's initial network search for each newly available, empty dimension.
use std::collections::{BTreeSet,VecDeque};
use std::sync::{Arc,Mutex,OnceLock,atomic::{AtomicU8,Ordering}};
use mod_api::{LevelRef,Registrar,ServerHost,StructureSearch,TicketController,TicketOwner,ValidateTicketsEvent};
use crate::{gate_registry::GateRegistry,milky_way::{self,Pos},universe};
mod source {include!("gate_preload_generated.rs");}
type Chunk=[i32;2];
static CONTROLLER:OnceLock<TicketController>=OnceLock::new();
static JOBS:Mutex<VecDeque<Job>>=Mutex::new(VecDeque::new());
const LOAD_TIMEOUT_TICKS:u16=200;

#[derive(Clone)]
pub(crate) struct SearchToken(Arc<AtomicU8>);
impl SearchToken {
    fn new()->Self{Self(Arc::new(AtomicU8::new(0)))}
    fn publish(&self,complete:bool){self.0.store(if complete {1}else{2},Ordering::Release);}
    pub(crate) fn finished(&self)->Option<bool>{match self.0.load(Ordering::Acquire){0=>None,1=>Some(true),_=>Some(false)}}
    fn abandoned(&self)->bool{Arc::strong_count(&self.0)==1}
}

pub(crate) fn search_origin()->Pos{source::ORIGIN}
pub(crate) fn no_stargates()->(i32,&'static str,&'static str){source::NO_GATES}
pub(crate) fn no_dimensions()->(i32,&'static str,&'static str){source::NO_DIMS}

/// Share an active regional search; finish any startup tag scan before starting another.
pub(crate) fn request(dimension:&str)->Option<SearchToken>{
    let mut jobs=JOBS.lock().unwrap();
    if let Some(job)=jobs.iter().find(|j|j.dimension==dimension){return job.demand.clone()}
    let token=SearchToken::new();
    jobs.push_back(Job{dimension:dimension.into(),tags:[source::DIAL_TAG.to_owned()].into(),started:true,scan:None,
        demand:Some(token.clone()),complete:source::RADIUS<=StructureSearch::MAX_RADIUS});
    Some(token)
}
struct Job {
    demand:Option<SearchToken>,
    complete:bool,
    dimension:String,
    tags:VecDeque<String>,
    started:bool,
    scan:Option<Scan>,
}
struct Scan {
    start:Pos,
    index:usize,
    held:BTreeSet<Chunk>,
    waited:u16,
}

pub(crate) fn register(r:&mut dyn Registrar){
    let _=CONTROLLER.set(r.register_ticket_controller("gate_preload",true));
}
pub(crate) fn validate(event:&mut ValidateTicketsEvent<'_>){
    if CONTROLLER.get()==Some(&event.controller) {
        for (owner,_) in event.validation.block_tickets(){event.validation.remove_block_tickets(owner);}
    }
}
pub(crate) fn enqueue(host: &dyn ServerHost, dimension: &str) {
    let tags = crate::unity_growth::preload_tags(host, dimension);
    if tags.is_empty() { return }
    let mut jobs=JOBS.lock().unwrap();
    if jobs.iter().any(|j|j.dimension==dimension){return}
    jobs.push_back(Job{dimension:dimension.into(),tags:tags.into(),started:false,scan:None,demand:None,complete:true});
}
pub(crate) fn startup(host:&dyn ServerHost){
    for level in host.levels().list_levels(){enqueue(host, level.dimension_id());}
}
impl Scan {
    // Existing holders keep their chunk. Record only tickets this scan acquired.
    fn acquire(&mut self,pos:Chunk,loaded:bool,force:impl FnOnce()->bool)->bool {
        if loaded || self.held.contains(&pos){return true}
        if !force(){return false}
        self.held.insert(pos);
        true
    }
    fn release_owned(&mut self,mut remove:impl FnMut(Chunk)){
        for pos in std::mem::take(&mut self.held){remove(pos);}
        self.waited=0;
    }
}
fn release(level:LevelRef,host:&mut dyn ServerHost,scan:&mut Scan){
    let Some(controller)=CONTROLLER.get()else{return};
    let owner=TicketOwner::Block(scan.start);
    scan.release_owned(|pos|{
        if let Some(chunk)=level.chunk_ref(host,pos){
            let _=chunk.set_mod_forced(host,*controller,owner,false,false);
        }
    });
}
pub(crate) fn unload(host:&mut dyn ServerHost,dimension:&str){
    let removed={
        let mut jobs=JOBS.lock().unwrap();
        jobs.iter().position(|j|j.dimension==dimension).and_then(|at|jobs.remove(at))
    };
    if let Some(token)=removed.as_ref().and_then(|j|j.demand.as_ref()){token.publish(false)}
    if let Some(mut scan) = removed.and_then(|job| job.scan)
        && !scan.held.is_empty()
        && let Some(level) = host.level(dimension)
    {
        release(level, host, &mut scan);
    }
}

// The server has already closed its levels. Unload releases live tickets;
// ticket validation drops any persisted holds left by a failed close.
fn cancel_closed(jobs: &mut VecDeque<Job>) {
    for job in jobs.drain(..) {
        if let Some(token) = job.demand {
            token.publish(false);
        }
    }
}

pub(crate) fn shutdown() {
    cancel_closed(&mut JOBS.lock().unwrap());
}
fn hold(level:LevelRef,host:&mut dyn ServerHost,scan:&mut Scan,pos:Chunk)->Option<bool>{
    let chunk=level.chunk_ref(host,pos)?;
    let controller=*CONTROLLER.get()?;
    let owner=TicketOwner::Block(scan.start);
    let loaded=chunk.loaded(host);
    if !scan.acquire(pos,loaded,||chunk.set_mod_forced(host,controller,owner,true,false)){return None}
    Some(loaded || chunk.loaded(host))
}

fn next_index(index:usize,found:bool)->usize{
    let mut next=index+1;
    if found {
        let ring=source::CELLS[index].0;
        while source::CELLS.get(next).is_some_and(|c|c.0==ring){next+=1;}
    }
    next
}

fn examine(level:LevelRef,host:&mut dyn ServerHost,registry:&GateRegistry,scan:&mut Scan)->Option<bool>{
    let (_,dx,dz)=source::CELLS[scan.index];
    let [x,_,z]=scan.start;
    let c=[x.div_euclid(source::SIZE)+dx,z.div_euclid(source::SIZE)+dz];
    if !hold(level,host,scan,c)?{return None}
    let (bottom,height)=level.height(host)?;
    let [x,z]=c.map(|v|v*source::SIZE);
    let entities=level.block_entities(host,[x,bottom,z],[x+source::SIZE,bottom+height,z+source::SIZE])?;
    let Some(gate)=entities.into_iter().find(|e|universe::gate_profile(&e.id).is_some())else{return Some(false)};
    // A gate can straddle the scanned chunk. Load only its actual companion chunks.
    let needed=milky_way::families::footprint_chunks(host,level,gate.pos)?;
    for pos in needed{if !hold(level,host,scan,pos)?{return None}}
    registry.observe_family(host,level,gate.pos);
    registry.address(level.dimension_id(),gate.pos).map(|_|true)
}
impl Job {
    fn step(&mut self,host:&mut dyn ServerHost,registry:&GateRegistry)->bool{
        let Some(level)=host.level(&self.dimension)else{self.complete=false;return false};
        if self.demand.as_ref().is_some_and(SearchToken::abandoned){
            if let Some(scan)=&mut self.scan{release(level,host,scan)}
            self.complete=false;
            return false
        }
        if !self.started {
            if !registry.list(&self.dimension).is_some_and(|gates|gates.is_empty()) {return false}
            self.started=true;
        }
        if let Some(scan)=&mut self.scan{
            let found=examine(level,host,registry,scan);
            if found.is_none() && scan.waited<LOAD_TIMEOUT_TICKS {scan.waited+=1;return true}
            if found.is_none(){self.complete=false;eprintln!("[StargateJourney] Timed out reading structure chunk in {}",self.dimension);}
            release(level,host,scan);
            scan.index=next_index(scan.index,found==Some(true));
            if scan.index==source::CELLS.len(){self.scan=None;}
            return true
        }
        let Some(tag)=self.tags.pop_front()else{return false};
        let radius=source::RADIUS.min(StructureSearch::MAX_RADIUS);
        let args=StructureSearch::new(source::ORIGIN,radius);
        if let Some(result)=level.find_nearest_structure(host,&format!("#{tag}"),args){
            self.scan=Some(Scan{start:result.position,index:0,held:BTreeSet::new(),waited:0});
        } else if radius<source::RADIUS{
            eprintln!("[StargateJourney] No start for #{tag} within the host's {radius}-cell search in {}; Java searches {} cells.",self.dimension,source::RADIUS);
        }
        self.scan.is_some() || !self.tags.is_empty()
    }
}
pub(crate) fn tick(host:&mut dyn ServerHost,registry:&GateRegistry){
    // Limit the menu/startup cost to one locate or chunk operation per server tick.
    let Some(mut job)=JOBS.lock().unwrap().pop_front()else{return};
    if job.step(host,registry){JOBS.lock().unwrap().push_back(job);}else if let Some(token)=job.demand {token.publish(job.complete);}
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn each_radius_stops_independently_at_its_first_gate(){
        assert_eq!(source::CELLS.len(),25);
        assert_eq!(next_index(0,true),1);
        assert_eq!(next_index(2,true),9);
        assert_eq!(next_index(11,true),25);
        assert_eq!(next_index(2,false),3);
    }
    #[test]
    fn release_only_tickets_this_scan_acquired_once_on_success_or_abort(){
        let mut scan=Scan{start:[0;3],index:0,held:BTreeSet::new(),waited:8};
        assert!(scan.acquire([2,1],true,||panic!("already loaded")));
        assert!(scan.acquire([2,2],false,||true));
        assert!(scan.acquire([2,2],false,||panic!("already owned")));
        assert!(!scan.acquire([2,3],false,||false));
        let mut released=Vec::new();
        scan.release_owned(|p|released.push(p));
        scan.release_owned(|_|panic!("released twice"));
        assert_eq!(released,vec![[2,2]]);
        assert_eq!(scan.waited,0);
    }

    #[test]
    fn subscribers_share_completion_and_cancellation_never_completes_another_request(){
        let worker=SearchToken::new();
        let first=worker.clone();
        let second=worker.clone();
        assert_eq!(first.finished(),None);
        drop(first);
        assert!(!worker.abandoned());
        worker.publish(false);
        assert_eq!(second.finished(),Some(false));
        drop(second);
        assert!(worker.abandoned());
        let fresh=SearchToken::new();
        assert_eq!(fresh.finished(),None);
        fresh.publish(true);
        assert_eq!(fresh.finished(),Some(true));
    }
    #[test]
    fn closed_world_cancels_pending_and_active_searches_without_level_access() {
        let mut jobs = VecDeque::new();
        let mut waiters = Vec::new();
        for started in [false, true] {
            let demand = SearchToken::new();
            waiters.push(demand.clone());
            jobs.push_back(Job {
                demand: Some(demand), dimension: "sgjourney:destiny".into(), started, complete: true,
                tags: VecDeque::new(),
                scan: started.then(|| Scan { start: [0; 3], index: 0, held: [[0, 0]].into(), waited: 1 }),
            });
        }
        cancel_closed(&mut jobs);
        assert!(jobs.is_empty());
        assert!(waiters.iter().all(|w| w.finished() == Some(false)));
        cancel_closed(&mut jobs);
    }

    #[test]
    fn original_and_host_limits_are_distinct(){
        assert_eq!(source::RADIUS,150);
        assert_eq!(source::RADIUS.min(StructureSearch::MAX_RADIUS),100);
    }
}
