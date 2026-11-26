//! The reserve-charging and linked-gate branches of AbstractDHDEntity.outputEnergy.
use super::*;
use mod_api::ITEM_ENERGY;
use crate::gate_registry::GateRegistry;
use crate::milky_way::power::{stored_at,receive_gate};
use crate::energy_items::{debit_dhd_zpm,is_zpm};
use crate::dhd_crystals;
use crate::milky_way_generated::DHD_LINK_DISTANCE;

#[derive(Clone,Copy)]
enum Source {Item, ZeroPoint, Buffer}

fn trial_item(host:&mut dyn ServerHost, stack:&ItemStack, requested:u32, relay:bool)->Option<u32>{
    let mut offered=None;
    // Scratch handlers may implement simulation by journalling writes. Always abort this trial.
    let _:Result<(),()>=host.transaction(|host,tx|{
        let slot=host.scratch_slots(tx,stack.clone()).map_err(|_|())?.ok_or(())?;
        let cap=slot.capability(host,&ITEM_ENERGY).ok_or(())?;
        if relay && cap.amount(host)==0{return Err(())}
        let extracted=cap.extract(host,tx,requested);
        if extracted<=requested {offered=Some(extracted)}
        Err(())
    });
    offered
}

fn debit_item(host:&mut dyn ServerHost,tx:&Transaction,stack:ItemStack,accepted:i64)->Option<ItemStack>{
    let cost=u32::try_from(accepted).ok()?;
    let slot=host.scratch_slots(tx,stack).ok()??;
    let cap=slot.capability(host,&ITEM_ENERGY)?;
    if cap.extract(host,tx,cost)!=cost{return None}
    let (stack,spill)=host.scratch_take_slots(tx,&slot)?;
    if spill.is_some(){return None}
    stack
}

fn source(host:&mut dyn ServerHost,stack:Option<&ItemStack>,stored:i64,requested:i64,relay:bool)->Option<(Source,i64)> {
    if let Some(stack)=stack{
        // ZeroPointEnergy.Item specializes SGJourneyEnergy's destination even when its generic FE output is disabled.
        if is_zpm(host,stack) {
            let has_energy=stack.components().and_then(|c|c.as_nbt().get(&crate::energy::ENERGY_COMPONENT.into()))
                .is_none_or(|tag|!matches!(tag,Tag::Long(n) if *n<=0));
            if (!relay && DHD_ACCEPTS_ZPM) || (relay && has_energy) {
                return debit_dhd_zpm(stack.clone(),requested).map(|(_,n)|(Source::ZeroPoint,n));
            }
        } else {
            let bound=requested.min(i64::from(i32::MAX)) as u32;
            if let Some(amount)=trial_item(host,stack,bound,relay) {
                if amount>0 {return Some((Source::Item,i64::from(amount)))}
                if !relay {return None}
            }
        }
    }
    (relay && stored>0).then_some((Source::Buffer,requested.min(stored)))
}

fn transfer(host:&mut dyn ServerHost, level:LevelRef, panel:BlockEntityRef, gate:Option<Pos>,
            stack:Option<ItemStack>, slot:u32, stored:i64, requested:i64){
    if requested<=0{return}
    let Some((source,offered))=source(host,stack.as_ref(),stored,requested,gate.is_some())else{return};
    let _:Result<(),()>=host.transaction(|host,tx|{
        let accepted=if let Some(base)=gate{
            receive_gate(host,level,base,offered,matches!(source,Source::ZeroPoint))?
        }else{offered};
        if accepted==0{return Ok(())}
        if accepted<0||accepted>offered{return Err(())}
        match source{
            Source::Item|Source::ZeroPoint=>{
                let stack=stack.ok_or(())?;
                let next=match source{
                    Source::Item=>debit_item(host,tx,stack,accepted).ok_or(())?,
                    Source::ZeroPoint=>debit_dhd_zpm(stack,accepted).filter(|(_,n)|*n==accepted).ok_or(())?.0,
                    Source::Buffer=>unreachable!()
                };
                if !matches!(panel.set_item_slot(host,tx,slot,Some(next)),Ok(true)){return Err(())}
            }
            Source::Buffer=>{}
        }
        if gate.is_none() || matches!(source,Source::Buffer) {
            let next=if gate.is_none(){stored+accepted}else{stored-accepted};
            if !matches!(panel.merge_data(host,Compound::from([(DHD_ENERGY_KEY.into(),Tag::Long(next))])),Ok(true)){return Err(())}
        }
        Ok(())
    });
}

pub(super) fn charge(host:&mut dyn ServerHost,level:LevelRef,entity:BlockEntityRef,core:Option<ItemStack>,
                     slot:u32,stored:i64,profile:DhdProfile) {
    transfer(host,level,entity,None,core,slot,stored,(profile.capacity-stored).min(profile.receive));
}

pub(super) fn relay(host:&mut dyn ServerHost,registry:&GateRegistry,level:LevelRef,pos:Pos,entity:BlockEntityRef,
                    slot:u32,stored:i64,profile:DhdProfile){
    let effects=dhd_crystals::effects(host,level,pos,DHD_LINK_DISTANCE);
    let target=if effects.energy_target<0{DEFAULT_TARGET}else{effects.energy_target};
    let limit=if effects.max_energy_transfer<0{profile.transfer}else{effects.max_energy_transfer};
    if target<=0||limit<=0{return}
    let Some(base)=registry.dhd_energy_link(host,level,pos,effects.range)else{return};
    let Some(held)=stored_at(host,level,base)else{return};
    if held>=target{return}
    let needed=crate::energy::energy_to_target(target,held,limit);
    if let Ok(stack)=entity.item_slot(host,slot){transfer(host,level,entity,Some(base),stack,slot,stored,needed)}
}

pub(crate) fn input(side:BlockSide,id:&str)->Option<Box<dyn EnergyHandler>> {
    let profile=*DHD_PROFILES.iter().find(|p|p.id==id)?;
    (side.side!=Some(Direction::Up)).then(||Box::new(Input{profile,side}) as Box<dyn EnergyHandler>)
}
pub(crate) fn reading(side:BlockSide,id:&str)->Option<Box<dyn crate::pda::EnergyReading>> {
    let profile=*DHD_PROFILES.iter().find(|p|p.id==id)?;
    (side.side!=Some(Direction::Up)).then(||Box::new(Input{profile,side}) as Box<dyn crate::pda::EnergyReading>)
}
pub(crate) fn long_input(side:BlockSide,id:&str)->Option<Box<dyn crate::milky_way::power::LongEnergyReceiver>> {
    let profile=*DHD_PROFILES.iter().find(|p|p.id==id)?;
    (side.side!=Some(Direction::Up)).then(||Box::new(Input{profile,side}) as Box<dyn crate::milky_way::power::LongEnergyReceiver>)
}
struct Input {profile:DhdProfile,side:BlockSide}
impl crate::pda::EnergyReading for Input {
    fn true_amount(&self, host: &mut dyn ServerHost) -> Option<i64> {
        host.block_entity(self.side.level,self.side.pos)?.data(host).map(|data|number(&data,DHD_ENERGY_KEY))
    }
}
impl EnergyHandler for Input{
    fn capacity(&self,_:&mut dyn ServerHost)->u32{self.profile.capacity.min(i64::from(u32::MAX)) as u32}
    fn amount(&self,h:&mut dyn ServerHost)->u32 {
        crate::pda::EnergyReading::true_amount(self,h).unwrap_or(0).clamp(0,i64::from(u32::MAX)) as u32
    }
    fn insert(&self,h:&mut dyn ServerHost,_:&Transaction,n:u32)->u32{
        crate::milky_way::power::LongEnergyReceiver::insert(self,h,i64::from(n.min(i32::MAX as u32)),false).unwrap_or(0) as u32
    }
    fn extract(&self,_:&mut dyn ServerHost,_:&Transaction,_:u32)->u32{0}
}

impl crate::milky_way::power::LongEnergyReceiver for Input {
    fn insert(&self,h:&mut dyn ServerHost,n:i64,zero:bool)->Result<i64,()>{
        if n<=0 || (zero && !DHD_ACCEPTS_ZPM) {return Ok(0)}
        let e=h.block_entity(self.side.level,self.side.pos).ok_or(())?;
        let data=e.data(h).ok_or(())?;
        let old=number(&data,DHD_ENERGY_KEY);
        let moved=self.profile.capacity.saturating_sub(old).clamp(0,self.profile.receive).min(n);
        if moved>0 && !matches!(e.merge_data(h,Compound::from([(DHD_ENERGY_KEY.into(),Tag::Long(old+moved))])),Ok(true)){return Err(())}
        Ok(moved)
    }
}
