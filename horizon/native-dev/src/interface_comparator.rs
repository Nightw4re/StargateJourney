//! Comparator sampling for the energy block selected by AbstractInterfaceEntity.findEnergyBlockEntity.
use super::{interface_energy, property, progress};
use crate::{dhd::Dialling,dial_animation::DialAnimation,milky_way::{manual,power,Pos}};
use mod_api::{AnalogOutputEvent,BlockEntityRef,Compound,LevelHost,LevelRef,NeighbourUpdate,ServerHost,Tag};
use std::{collections::BTreeMap,sync::{LazyLock,Mutex}};

#[path="interface_signal_rules.rs"] #[allow(warnings)] mod rules;
use rules::InterfaceSignalRules as Rules;
#[derive(Clone,Copy,PartialEq)]
enum Mode {Off,Segment,Symbol,Chevrons,Connection,Iris}
#[derive(Clone,Copy)]
enum Family {Rotating(i32),Stop(i32),Universe(i32)}
include!("interface_comparator_generated.rs");

type Outputs = BTreeMap<(String,Pos),(BlockEntityRef,i32)>;
static OUTPUTS:LazyLock<Mutex<Outputs>>=LazyLock::new(Default::default);
pub(crate) fn clear(){if let Ok(mut outputs)=OUTPUTS.lock(){outputs.clear();}}
pub(super) fn forget(world:&str,pos:Pos){
    if let Ok(mut outputs)=OUTPUTS.lock(){outputs.remove(&(world.to_owned(),pos));}
}
pub(super) fn read(host:&dyn LevelHost,e:&AnalogOutputEvent)->i32{
    let pos=[e.pos.x,e.pos.y,e.pos.z];
    let entry=OUTPUTS.lock().ok().and_then(|m|m.get(&(e.dimension.key().id().into(),pos)).copied());
    entry.filter(|(reference,_)|host.block_entity_data(*reference).is_some()).map_or(0,|(_,signal)|signal)
}
pub(super) fn sync(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,state:&str,dialling:&Dialling){
    let mode=mode(property(state,"mode").unwrap_or_default());
    let value=if mode==Mode::Off{0}else{signal(host,level,pos,state,mode,dialling).unwrap_or(0)};
    let key=(level.dimension_id().into(),pos);
    let Some(reference)=host.block_entity(level,pos)else{return};
    let Ok(mut outputs)=OUTPUTS.lock()else{return};
    if outputs.get(&key).copied()==(value!=0).then_some((reference,value)){return}
    if value==0{outputs.remove(&key);}else{outputs.insert(key,(reference,value));}
    drop(outputs);
    if let Some(state)=level.block_state(host,pos){
        let _=level.update_neighbors(host,pos,state,NeighbourUpdate::OutputSignal);
    }
}
fn signal(host:&dyn ServerHost,level:LevelRef,pos:Pos,state:&str,mode:Mode,dialling:&Dialling)->Option<i32>{
    let (_,delta)=interface_energy::direction(state)?;
    let target=std::array::from_fn(|i|pos[i]+delta[i]);
    let base=power::base_at_port(host,level,target)?;
    let gate_state=host.block_state_string(level.block_state(host,base)?)?;
    let id=gate_state.split('[').next()?;
    let data=host.block_entity(level,base)?.data(host)?;
    if mode==Mode::Iris{return Some(Rules::iris(i32::from(progress(&data)),i32::from(super::source::MAX)))}
    let encoded=match data.get(&"address".into()){Some(Tag::IntArray(v)) if manual::has_manual(&data) || crate::milky_way::family_portal::has_buffer(id)=>Some(v.as_slice()),_=>None};
    let (direction,count,last)=dialling.interface_address(level.dimension_id(),base,encoded);
    match mode{
        Mode::Connection=>Some(Rules::connection(direction.is_some(),direction==Some(true))),
        Mode::Chevrons=>Some(count as i32),
        Mode::Symbol|Mode::Segment=>{
            let family=source_profile(id)?;
            let rotation=match family{
                Family::Universe(_)=>manual::read_rotation(id,&data,None),
                Family::Rotating(_)=>{
                    let displayed=DialAnimation::from_nbt(&data).filter(|a|a.outgoing())
                        .and_then(|a|level.game_time(host).map(|t|a.rotation_degrees(t)));
                    manual::read_rotation(id,&data,displayed)
                }
                Family::Stop(_)=>None,
            };
            ring(mode,family,rotation,last)
        }
        _=>Some(0),
    }
}
fn ring(mode:Mode,family:Family,rotation:Option<(i32,i32)>,last:i32)->Option<i32>{
    let symbol=mode==Mode::Symbol;
    match family{
        Family::Universe(third)=>{
            let (angle,index)=rotation?;
            if symbol{Rules::universe_symbol(index).ok()}else{Rules::universe_segment(angle,third).ok()}
        }
        Family::Rotating(count)=>{
            let (_,index)=rotation?;
            if symbol{Rules::rotating_symbol(index,count,SEGMENTS).ok()}else{Rules::rotating_segment(index,count,SEGMENTS).ok()}
        }
        Family::Stop(count)=>{
            if symbol{Rules::stop_symbol(last).ok()}else{Rules::stop_segment(last,count,SEGMENTS).ok()}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn source_comparator_modes_cover_receiving_and_endpoints() {
        assert_eq!(Rules::connection(false,true),0);
        assert_eq!(Rules::connection(true,false),7);
        assert_eq!(Rules::connection(true,true),15);
        for (progress,output) in [(0,0),(1,0),(50,8),(100,15)] {
            assert_eq!(Rules::iris(progress,100),output);
        }
        assert!(mode("shielding")==Mode::Off);
        assert!(mode("wormhole_active")==Mode::Connection);
        assert!(mode("chevrons_active")==Mode::Chevrons);
    }
    #[test] fn actual_families_keep_distinct_ring_signal_formulas() {
        let pegasus=source_profile("sgjourney:pegasus_stargate").unwrap();
        let classic=source_profile("sgjourney:classic_stargate").unwrap();
        let universe=source_profile("sgjourney:universe_stargate").unwrap();
        assert!(source_profile("sgjourney:tollan_stargate").is_none());
        assert_eq!(ring(Mode::Segment,pegasus,None,16),Some(10));
        assert_eq!(ring(Mode::Symbol,pegasus,None,16),Some(5));
        assert_eq!(ring(Mode::Symbol,classic,Some((0,0)),0),Some(1));
        assert_eq!(ring(Mode::Segment,universe,Some((216,-1)),0),Some(15));
        assert_eq!(ring(Mode::Symbol,universe,Some((216,-1)),0),Some(0));
    }
}

