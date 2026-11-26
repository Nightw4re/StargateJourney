//! Block interaction and redstone callbacks for the original Ancient Gene Detector.
use mod_api::{AnalogOutputEvent,BlockKey,BlockPart,BlockUpdateFlags,Flow,HasAnalogOutputEvent,Holder,
    InteractionResult,LevelHost,LevelRef,LevelTicksHost,LevelWriteHost,NeighborChangedEvent,Registrar,
    ServerHost,TickBlockEvent,UseWithoutItemEvent};
use std::{cell::Cell,collections::BTreeMap,sync::{Mutex,OnceLock}};
#[path="gene_detector_rules.rs"] #[allow(warnings)] mod rules;
include!("gene_detector_generated.rs");
use rules::GeneDetectorRules;
type Pos=[i32;3];

#[derive(Default)]
struct Input { strength:i32, scans:BTreeMap<String,Vec<(Pos,i32)>> }
static INPUT:Mutex<Option<Input>>=Mutex::new(None);
static KEY:OnceLock<BlockKey>=OnceLock::new();
thread_local!{static ARM:Cell<Option<Pos>>=const{Cell::new(None)};}
struct Detector;
pub(crate) fn register(r:&mut dyn Registrar){let key=r.block_key(BLOCK);let _=KEY.set(key);r.block_part(key,Detector);}
pub(crate) fn stopped(){*INPUT.lock().unwrap()=None;}

fn set(h:&mut dyn ServerHost,l:LevelRef,p:Pos,value:i32){
    let Some(state)=l.block_state(h,p)else{return};
    let Some(before)=h.block_state_string(state)else{return};
    if before.split('[').next()!=Some(BLOCK){return}
    let Some(old)=crate::milky_way::property(&before,PROPERTY)else{return};
    let new=value.to_string();
    if new==old{return}
    let Some(after)=h.block_state_id(&before.replace(&format!("{PROPERTY}={old}"),&format!("{PROPERTY}={new}")))else{return};
    let _=l.set_block(h,p,after,BlockUpdateFlags::NEIGHBORS|BlockUpdateFlags::CLIENTS);
}
fn measure(h:&mut dyn ServerHost,holder:Holder)->i32{
    crate::ata::gene(h,holder).as_deref().map_or(IDLE,crate::ata::measurement)
}
#[mod_api::horizon_part]
impl BlockPart for Detector{
    fn use_without_item(&self,h:&mut dyn ServerHost,e:&mut UseWithoutItemEvent<'_>)->Option<InteractionResult>{
        let level=h.player(e.click.player)?.level(h)?;
        let value=measure(h,Holder::Player(e.click.player));
        set(h,level,e.click.pos,value);
        ARM.with(|q|{let old=q.replace(Some(e.click.pos));level.block_tick(h,e.click.pos);q.set(old);});
        Some(InteractionResult::Success)
    }
    fn tick_block(&self,h:&mut dyn LevelWriteHost,e:&mut TickBlockEvent)->Flow{
        let p=[e.pos.x,e.pos.y,e.pos.z];
        if ARM.with(|q|q.get()==Some(p)){
            if let Some(&key)=KEY.get(){h.schedule_block_tick(p,key,DURATION);}
        }else{h.set_block_property(p,PROPERTY,&IDLE.to_string(),FLAGS);}
        Flow::Cancel
    }
    fn neighbor_changed(&self,h:&mut dyn LevelTicksHost,e:&mut NeighborChangedEvent){
        let p=[e.pos.x,e.pos.y,e.pos.z];let new=h.best_neighbor_signal(p) as i32;
        let mut lock=INPUT.lock().unwrap();let input=lock.get_or_insert_with(Input::default);
        input.strength=GeneDetectorRules::next_strength(input.strength,new);
        if GeneDetectorRules::should_scan(h.has_neighbor_signal(p),input.strength,new){
            input.scans.entry(e.dimension.key().id().into()).or_default().push((p,new));
        }
    }
    fn has_analog_output(&self,_:&dyn LevelHost,e:&mut HasAnalogOutputEvent){e.output=true;}
    fn analog_output(&self,h:&dyn LevelHost,e:&mut AnalogOutputEvent){
        e.output=h.state_string(e.state).and_then(|s|crate::milky_way::property(&s,PROPERTY)?.parse().ok()).map_or(0,signal);
    }
}

pub(crate) fn tick(h:&mut dyn ServerHost,l:LevelRef){
    let jobs=INPUT.lock().unwrap().as_mut().and_then(|i|i.scans.remove(l.dimension_id())).unwrap_or_default();
    for (p,strength) in jobs{
        let radius=f64::from(strength)*RANGE;
        let Some(entities)=l.entities_in(h,p.map(|n|f64::from(n)-radius),p.map(|n|f64::from(n)+1.0+radius))else{continue};
        let mut highest=IDLE;
        for entity in entities{
            let holder=match entity.uuid(h).filter(|&id|h.player(id).is_some()){
                Some(id)=>Holder::Player(id),None=>Holder::Entity(entity.id())
            };
            highest=highest.max(measure(h,holder));
        }
        set(h,l,p,highest);
    }
}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn detector_matches_original_analogue_states(){assert_eq!([0,1,2,3].map(signal),[0,9,12,15]);}
    #[test]fn decreasing_nonzero_power_keeps_the_global_latch(){
        let mut prev=0;let mut scans=Vec::new();
        for value in [9,3,7,9,0,3]{
            prev=GeneDetectorRules::next_strength(prev,value);
            if GeneDetectorRules::should_scan(value!=0,prev,value){scans.push(value);}
        }
        assert_eq!(scans,[9,9,3]);
    }
}

