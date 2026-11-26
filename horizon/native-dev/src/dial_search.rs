//! Resume the original regional dial after locating structures in all installed member dimensions.
use super::{Address, Dialling, LevelRef, PendingKey, Pos, ServerHost, Text, gate_loading, gate_registry, milky_way, record_route, tell, tell_text, universe};
use crate::gate_preload::{self, SearchToken};
use std::collections::{BTreeMap, VecDeque};
use std::sync::Mutex;

#[derive(Debug,PartialEq,Eq)]
pub(super) enum Outcome { Start, NoGates, Incomplete }
pub(super) fn outcome(previous: Option<bool>)->Outcome {
    match previous { None=>Outcome::Start,Some(true)=>Outcome::NoGates,Some(false)=>Outcome::Incomplete }
}
struct Probe {
    dimension: String,
    pos: Pos,
    panel: Option<Pos>,
    player: Option<u128>,
    origin: Address,
    dialed: Address,
    handheld: Option<bool>,
    members: VecDeque<String>,
    ticket: Option<gate_loading::LeaseId>,
    active: Option<SearchToken>,
    wait: u16,
    complete: bool,
}
#[derive(Default)]
pub(super) struct Coordinator(Mutex<BTreeMap<PendingKey, Probe>>);

impl Coordinator {
    fn contains(&self,player:Option<u128>,level:LevelRef,pos:Pos)->bool{
        self.0.lock().unwrap().values().any(|r| (player.is_some() && r.player==player) || (r.dimension==level.dimension_id() && r.pos==pos))
    }
    pub(super) fn cancel(&self,h:&mut dyn ServerHost,player:u128,dim:&str,panel:Pos)->bool{
        let key=PendingKey::Player(player);
        let mut jobs=self.0.lock().unwrap();
        let Some(job)=jobs.get(&key)else{return false};
        if job.owns_panel(dim,panel){
            let mut pending=jobs.remove(&key).unwrap();
            drop(jobs);
            pending.release(h);
            tell(h,player,"DHD: destination search canceled.");
        }else{drop(jobs);tell(h,player,"DHD: your previous destination is still loading.");}
        true
    }
    pub(super) fn discard_origin(&self,h:&mut dyn ServerHost,dim:&str,pos:Pos){
        let removed:Vec<_>=self.0.lock().unwrap().extract_if(..,|_,job|job.dimension==dim && job.pos==pos).collect();
        for (_,mut job) in removed{job.release(h);}
    }
    pub(super) fn clear(&self,h:&mut dyn ServerHost,dim:Option<&str>){
        let removed:Vec<_>=self.0.lock().unwrap().extract_if(..,|_,job|dim.is_none_or(|d|job.dimension==d)).collect();
        for (_,mut job) in removed{job.release(h);}
    }
}
impl Probe {
    fn owns_panel(&self,dim:&str,panel:Pos)->bool{self.dimension==dim && self.panel==Some(panel)}
    fn release(&mut self,h:&mut dyn ServerHost){
        self.active=None;
        if let Some(id)=self.ticket.take(){gate_loading::release(h,id);}
    }
    fn next(&mut self,h:&mut dyn ServerHost,complete:bool){
        self.release(h);
        self.complete &= complete;
        self.members.pop_front();
        self.wait=0;
    }
    fn matches_source(&self,online:bool,assembled:bool,same_address:bool,same_panel:bool)->bool{
        online && assembled && same_address && same_panel
    }
    fn source_valid(&self,h:&dyn ServerHost,level:LevelRef)->bool{
        self.matches_source(self.player.is_none_or(|id|h.player(id).is_some()),
            milky_way::complete(h,level,self.pos),
            gate_registry::has_address(h,level,self.pos,&self.origin),
            self.panel.is_none_or(|panel|super::block_at(h,level,panel).is_some_and(|b|super::DHD_THEMES.iter().any(|t|t.block==b))))
    }
    fn advance(&mut self,h:&mut dyn ServerHost,src:LevelRef){
        let Some(dimension)=self.members.front().cloned()else{return};
        if let Some(token)=&self.active {
            if let Some(complete)=token.finished(){self.next(h,complete)}
            return
        }
        if h.level(&dimension).is_none(){
            if self.ticket.is_none(){
                match gate_loading::hold_route(h,self.player,src,self.pos,&dimension,gate_preload::search_origin()){
                    Ok(id)=>self.ticket=Some(id),
                    Err(_)=>{self.next(h,false);return},
                }
            }
            self.wait+=1;
            if self.wait>=200{self.next(h,false)}
        }else{
            self.active=gate_preload::request(&dimension);
        }
    }
}

fn member_dimensions(host:&dyn ServerHost,region:&str)->VecDeque<String>{
    let mut possible:Vec<_>=host.levels().list_levels().into_iter().map(|l|l.dimension_id().to_owned()).collect();
    possible.extend(universe::SPACE_LOCATIONS.iter().filter(|l|l.pattern.is_none()).map(|l|l.id.to_owned()));
    possible.extend(universe::saved_dimensions());
    possible.extend(host.registry_entries("minecraft:dimension").into_iter().flatten().map(|id|id.to_string()));
    let mut seen=std::collections::BTreeSet::new();
    possible.into_iter().filter(|id|seen.insert(id.clone()) && crate::dimension_commands::is_known(host,id)
        && universe::route_dimension(id).is_some_and(|r|r.id==region)).collect()
}

impl Dialling {
    pub(super) fn begin_search(&self,host:&mut dyn ServerHost,level:LevelRef,player:Option<u128>,panel:Option<Pos>,pos:Pos,
        origin:Address,dialed:Address,handheld:Option<bool>,region:&str){
        let members=member_dimensions(host,region);
        if members.is_empty(){
            report(host,level,player,panel,pos,&dialed,gate_preload::no_dimensions());
            return
        }
        let job=Probe{dimension:level.dimension_id().into(),pos,panel,player,origin,dialed,handheld,members,ticket:None,active:None,wait:0,complete:true};
        self.searches.0.lock().unwrap().insert(PendingKey::new(player,level.dimension_id(),pos),job);
    }
    pub(super) fn tick_searches(&self,host:&mut dyn ServerHost,level:LevelRef){
        let keys:Vec<_>=self.searches.0.lock().unwrap().iter().filter(|(_,v)|v.dimension==level.dimension_id()).map(|(k,_)|k.clone()).collect();
        for key in keys{
            let Some(mut job)=self.searches.0.lock().unwrap().remove(&key)else{continue};
            if let Some(committed)=self.receiving(&job.dimension,job.pos){
                if committed{job.release(host);}else{self.searches.0.lock().unwrap().insert(key,job);}
                continue
            }
            if !job.source_valid(host,level){job.release(host);continue}
            job.advance(host,level);
            if !job.members.is_empty(){self.searches.0.lock().unwrap().insert(key,job);continue}
            self.route_after_search(host,level,job.player,job.panel,job.pos,
                &job.dialed.symbols().iter().copied().map(i32::from).collect::<Vec<_>>(),job.handheld,Some(job.complete));
        }
    }
    pub(crate) fn clear_searches(&self,h:&mut dyn ServerHost,dimension:Option<&str>){self.searches.clear(h,dimension)}
    pub(super) fn discard_searches(&self){self.searches.0.lock().unwrap().clear();}
    pub(super) fn searching(&self,player:Option<u128>,level:LevelRef,pos:Pos)->bool{self.searches.contains(player,level,pos)}
}

pub(super) fn report(h:&mut dyn ServerHost,l:LevelRef,player:Option<u128>,panel:Option<Pos>,pos:Pos,dial:&Address,
    (code,key,color):(i32,&str,&str)){
    record_route(h,l,pos,panel,dial.symbols(),code);
    let mut text=Text::translate(key,vec![]);text.style.color=Some(color.into());tell_text(h,player,text);
}


#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn cancel_and_resume_require_original_panel_world_and_source(){
        let address=Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let job=Probe{dimension:"minecraft:overworld".into(),pos:[1;3],panel:Some([2;3]),player:Some(2),
            origin:address.clone(),dialed:address,handheld:None,members:VecDeque::new(),ticket:None,active:None,wait:0,complete:true};
        assert_eq!(outcome(None),Outcome::Start);
        assert_eq!(outcome(Some(false)),Outcome::Incomplete);
        assert_eq!(outcome(Some(true)),Outcome::NoGates);
        assert!(job.owns_panel("minecraft:overworld",[2;3]));
        assert!(!job.owns_panel("minecraft:the_end",[2;3]));
        assert!(!job.owns_panel("minecraft:overworld",[7;3]));
        assert!(!job.matches_source(false,true,true,true));
        assert!(!job.matches_source(true,true,false,true));
        assert!(!job.matches_source(true,false,true,true));
        assert!(!job.matches_source(true,true,true,false));
    }
}
