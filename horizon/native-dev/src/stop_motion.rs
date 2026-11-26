//! SDK persistence for the Java stop-motion controller. Angles are discrete glyph positions.
use super::{manual,universe_motion as buffer};
use crate::gate_variant_rules::GateVariantRules as Rules;
use mod_api::{Compound,Tag};

const CURSOR:&str="current_symbol";
const PASSED:&str="passed_over";
const WAIT:&str="wait_ticks";

#[derive(Clone,Copy)]
pub(super) struct StopProfile{
    pub(super) count:i32,pub(super) max_slot:i32,pub(super) pegasus:bool,pub(super) wait:i32,
}
pub(crate) fn reset(delta:&mut Compound){
    delta.insert(CURSOR.into(),Tag::Int(0));
    delta.insert(PASSED.into(),Tag::Byte(0));
    delta.insert(WAIT.into(),Tag::Int(0));
}
impl StopProfile{
    pub(super) fn tick(self,data:&mut Compound,connected:bool)->bool{
        if connected{return false}
        let cursor=buffer::integer(data,buffer::ENCODED).unwrap_or(0).max(0) as usize;
        let Some(&symbol)=buffer::symbols(data).get(cursor)else{return false};
        let wait=buffer::integer(data,WAIT).unwrap_or(0);
        if self.wait>0 && wait>0{
            data.insert(WAIT.into(),Tag::Int(Rules::after_wait_tick(wait,self.wait)));return true
        }
        let current=buffer::integer(data,CURSOR).unwrap_or(0);
        let Some(original)=buffer::original_symbol(self.count,data,symbol)else{return false};
        let target=if symbol==0{0}else if self.pegasus{
            let physical=match data.get(&"engaged_chevrons".into()){Some(Tag::IntArray(a))=>a.get(cursor).copied(),_=>None};
            Rules::pegasus_chevron_position(physical.or_else(||manual::default_chevron(cursor)).unwrap_or(0))
        }else{original};
        let passed=matches!(data.get(&PASSED.into()),Some(Tag::Byte(n)) if *n!=0);
        let additional_lap=self.pegasus && original!=0 && Rules::pegasus_clockwise(cursor as i32) && !passed;
        if current==target && !additional_lap{
            let mut address=match data.get(&"address".into()){Some(Tag::IntArray(a))=>a.clone(),_=>vec![]};
            if address.contains(&symbol){return false}
            address.push(symbol);
            data.insert("address".into(),Tag::IntArray(address));
            data.insert(buffer::ENCODED.into(),Tag::Int(cursor as i32+1));
            data.insert(PASSED.into(),Tag::Byte(0));
            if self.wait>0{data.insert(WAIT.into(),Tag::Int(1));}
        }else{
            if current==target && additional_lap{data.insert(PASSED.into(),Tag::Byte(1));}
            let clockwise=if self.pegasus{Rules::pegasus_clockwise(cursor as i32)}else{
                let start=match data.get(&"address".into()){Some(Tag::IntArray(a))=>a.last().copied().unwrap_or(0),_=>0};
                Rules::andromeda_best_anticlockwise(start,original,self.max_slot)
            };
            data.insert(CURSOR.into(),Tag::Int(Rules::step_symbol(current,if clockwise{1}else{-1},self.max_slot)));
        }
        true
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    fn buffered(values:&[i32])->Compound{
        Compound::from([(buffer::BUFFER.into(),Tag::IntArray(values.to_vec()))])
    }
    #[test]
    fn pegasus_uses_chevron_positions_and_passes_the_odd_target_once(){
        let p=super::super::profile("sgjourney:pegasus_stargate").unwrap().stop.unwrap();
        let mut data=buffered(&[5,4,0]);
        data.insert("engaged_chevrons".into(),Tag::IntArray(vec![1,2,3,4,5,6,7,8]));
        assert!(!p.tick(&mut data,true));
        for _ in 0..32{assert!(p.tick(&mut data,false));}
        assert_eq!(buffer::integer(&data,CURSOR),Some(4));
        p.tick(&mut data,false);
        assert_eq!(buffer::integer(&data,buffer::ENCODED),Some(1));
        for _ in 0..4{p.tick(&mut data,false);}
        assert_eq!(buffer::integer(&data,CURSOR),Some(8));
        p.tick(&mut data,false);
        assert_eq!(buffer::integer(&data,CURSOR),Some(9));
        assert_eq!(buffer::integer(&data,buffer::ENCODED),Some(1));
        let mut reload=data.clone();
        for _ in 0..36{p.tick(&mut reload,false);}
        assert_eq!(buffer::integer(&reload,buffer::ENCODED),Some(2));
        for _ in 0..9{p.tick(&mut reload,false);}
        assert_eq!(buffer::integer(&reload,buffer::ENCODED),Some(3));
        assert_eq!(reload.get(&"address".into()),Some(&Tag::IntArray(vec![5,4,0])));
        assert!(!p.tick(&mut reload,false));
    }
    #[test]
    fn andromeda_uses_original_mapped_symbol_wait_and_direction(){
        let p=super::super::profile("sgjourney:andromeda_stargate").unwrap().stop.unwrap();
        let mut state=buffered(&[16,20]);
        let mut map:Vec<i32>=(0..p.count).collect();map[41]=16;
        state.insert("symbol_map".into(),Tag::IntArray(map));
        // Target 41 selects CLOCKWISE after the opposite of bestRotationDirection.
        for _ in 0..42{p.tick(&mut state,false);}
        assert_eq!(buffer::integer(&state,buffer::ENCODED),Some(1));
        assert_eq!(buffer::integer(&state,WAIT),Some(1));
        let mut restored=state.clone();
        for _ in 0..p.wait{p.tick(&mut restored,false);}
        assert_eq!(buffer::integer(&restored,WAIT),Some(0));
        assert_eq!(buffer::integer(&restored,CURSOR),Some(41));
        p.tick(&mut restored,false);
        assert_eq!(buffer::integer(&restored,CURSOR),Some(40));
        let mut cleared=Compound::new();reset(&mut cleared);
        assert_eq!(buffer::integer(&cleared,CURSOR),Some(0));
    }
}
