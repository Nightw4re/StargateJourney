//! Apply StargateConnection.create's reset to the actual receiver, including its in-flight dialing state.
use super::*;
use crate::pda::{self,ResetValue};

fn reset_data(data:&mut Compound,family:&str)->Result<(),()>{
    reset_data_with_reason(data,family,pda::INCOMING_RESET_FEEDBACK)
}
fn reset_data_with_reason(data:&mut Compound,family:&str,reason:i32)->Result<(),()>{
    let (_,fields)=pda::RESET_FAMILIES.iter().find(|(id,_)|*id==family).ok_or(())?;
    data.remove(&pda::RESET_MAP.into());
    for key in [pda::RESET_ADDRESS,pda::RESET_ENCODED_SYMBOLS]{
        data.insert(key.into(),Tag::IntArray(Vec::new()));
    }
    data.insert(pda::RESET_ENGAGED_CHEVRONS.into(),Tag::IntArray(pda::RESET_CHEVRONS.to_vec()));
    for &(key,op) in *fields{
        data.insert(key.into(),match op{ResetValue::Clear=>Tag::IntArray(Vec::new()),ResetValue::Byte(v)=>Tag::Byte(v),ResetValue::Int(v)=>Tag::Int(v)});
    }
    for key in ["sgjourney_manual_active","is_chevron_open"] {
        if data.contains_key(&key.into()){data.insert(key.into(),Tag::Byte(0));}
    }
    if data.contains_key(&"sgjourney_manual_feedback".into()){
        data.insert("sgjourney_manual_feedback".into(),Tag::Int(reason));
    }
    Ok(())
}

pub(super) fn set_animation(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,family:&str,animation:DialAnimation)->Result<(),()>{
    let entity=host.block_entity(level,pos).ok_or(())?;
    let original=entity.data(host).ok_or(())?;
    let mut data=original.clone();
    reset_data(&mut data,family)?;
    if data!=original && !entity.replace_data(host,data).map_err(|_|())?{return Err(())}
    super::set_animation(host,level,pos,animation)
}

impl Dialling{
    /// A missing registered address and an unreachable physical gate have distinct Java feedback.
    pub(crate) fn disconnect_for_command(&self, host:&mut dyn ServerHost,address:&Address,bypass:bool)->Option<i32>{
        let target=self.registry.by_address(address)?;
        let fallback=crate::gate_admin::UNREACHABLE_FEEDBACK;
        let Some(level)=host.level(&target.dimension) else{return Some(fallback)};
        let pos=target.pos;
        if !crate::gate_registry::has_address(host,level,pos,address){return Some(fallback)}
        let reason=pda::CONNECTION_ENDED_BY_DISCONNECT;
        if let Some(link)=self.connections.at(&target.dimension,pos){
            let index=link.endpoint(&target.dimension,pos)?;
            if !link.pending_receivers.contains(&index){
                if !bypass{return Some(self.request_disconnect(host,level,pos,&link,reason).unwrap_or(fallback))}
                self.connections.close_with_feedback(host,level,&link,Some(reason));
                return Some(reason)
            }
        }
        // A native restart lease may be waiting to authenticate these block entities.
        if self.connections.contains(&target.dimension,pos){return Some(fallback)}
        let Some(family)=block_at(host,level,pos)else{return Some(fallback)};
        let Some(entity)=host.block_entity(level,pos)else{return Some(fallback)};
        let Some(original)=entity.data(host)else{return Some(fallback)};
        let mut data=original.clone();
        if reset_data_with_reason(&mut data,&family,reason).is_err(){return Some(fallback)}
        if data!=original && !matches!(entity.replace_data(host,data),Ok(true)){return Some(fallback)}
        self.cancel_outgoing_at(host,&target.dimension,pos);
        pda::feedback::remember(&target.dimension,pos,reason,Vec::new());
        self.refresh_keypads(host,&target.dimension);
        Some(reason)
    }
    pub(super) fn receiving(&self,dimension:&str,pos:Pos)->Option<bool>{
        let link=self.connections.at(dimension,pos)?;
        let endpoint = link.endpoint(dimension, pos)?;
        (endpoint != 0).then_some(!link.pending_receivers.contains(&endpoint))
    }
    pub(super) fn cancel_outgoing_at(&self,host:&mut dyn ServerHost,dimension:&str,pos:Pos){
        let requests:Vec<_>=self.pending_dials.lock().unwrap().extract_if(..,|_,v|v.request.source_dimension==dimension && v.request.source==pos).collect();
        for (_,v) in requests{gate_loading::release(host,v.lease);}
        self.searches.discard_origin(host,dimension,pos);
        self.entries.lock().unwrap().remove(&(dimension.into(),pos));
    }
    pub(super) fn received_at(&self,host:&mut dyn ServerHost,level:LevelRef,pos:Pos,cue:Option<(&str,[f64;3])>){
        if let Some((id,at))=cue{
            let _=level.play_sound(host,id,at,SoundSource::Blocks,crate::milky_way_generated::CHEVRON_VOLUME,1.);
        }
        self.cancel_outgoing_at(host,level.dimension_id(),pos);
        pda::feedback::remember(level.dimension_id(),pos,pda::INCOMING_RESET_FEEDBACK,vec![]);
        self.refresh_keypads(host,level.dimension_id());
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn incoming_reset_erases_only_transient_receiver_state_and_uses_family_specific_defaults(){
        for (base,wait) in [("sgjourney:universe_stargate",1),("sgjourney:andromeda_stargate",0)]{
            let mut data=Compound::from([("9_chevron_address".into(),Tag::IntArray(vec![1,2])),
                ("energy".into(),Tag::Long(400)),("address".into(),Tag::IntArray(vec![5])),
                ("symbol_map".into(),Tag::IntArray(vec![7])),("can_engage".into(),Tag::Byte(1)),
                ("address_buffer".into(),Tag::IntArray(vec![9]))]);
            reset_data(&mut data,base).unwrap();
            assert_eq!(data.get(&"9_chevron_address".into()),Some(&Tag::IntArray(vec![1,2])));
            assert_eq!(data.get(&"energy".into()),Some(&Tag::Long(400)));
            assert_eq!(data.get(&"address".into()),Some(&Tag::IntArray(vec![])));
            assert_eq!(data.get(&"address_buffer".into()),Some(&Tag::IntArray(vec![])));
            assert_eq!(data.get(&"can_engage".into()),Some(&Tag::Byte(0)));
            assert!(!data.contains_key(&"symbol_map".into()));
            assert_eq!(data.get(&pda::RESET_ENGAGED_CHEVRONS.into()),Some(&Tag::IntArray(pda::RESET_CHEVRONS.to_vec())));
            let key=if wait==1{"sgjourney_universe_wait"}else{"wait_ticks"};
            assert_eq!(data.get(&key.into()),Some(&Tag::Int(wait)));
        }
        let mut x=Compound::new();
        assert!(reset_data(&mut x,"minecraft:stone").is_err());
        assert!(x.is_empty());
    }
}

