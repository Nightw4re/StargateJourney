use super::*;

#[derive(Clone,Copy,Debug,Eq,PartialEq)]
struct Reaction { progress:Option<i64>, fuel:Option<i32>, generated:i64 }

fn generator_core(progress:i64, fuel:Option<i32>) -> Reaction {
    if progress < CORE_MAX {
        Reaction {progress:Some(progress.wrapping_add(CORE_STEP)),fuel:None,generated:CORE_RATE}
    } else if let Some(n)=fuel.filter(|n|*n>0) {
        Reaction {progress:Some(CORE_REFILL),fuel:Some(n-1),generated:0}
    } else {Reaction {progress:None,fuel:None,generated:0}}
}

pub(super) fn fusion_fuel(stack:&ItemStack)->i32 {
    stack.components().and_then(|c|c.as_nbt().get(&FUSION_FUEL.into())).and_then(|t|
        if let Tag::Int(n)=t{Some(*n)}else{None}).unwrap_or(FUSION_CAP)
}

fn below_reserve(stored:i64,capacity:i64)->bool {stored<capacity*RESERVE[0]/RESERVE[1]}

pub(crate) fn tick(host:&mut dyn ServerHost, registry:&crate::gate_registry::GateRegistry, id:&str, pos:Pos, core_slot:u32) {
    let Some(&profile)=DHD_PROFILES.iter().find(|p|p.id==id) else{return};
    let Some(level)=host.level(host.dimension())else{return};
    let Some(entity)=host.block_entity(level,pos)else{return};
    let Some(data)=entity.data(host)else{return};
    let stored=number(&data,DHD_ENERGY_KEY);
    if !below_reserve(stored,profile.capacity) {
        relay::relay(host,registry,level,pos,entity,core_slot,stored,profile);
        return
    }
    let Ok(Some(mut core))=entity.item_slot(host,core_slot)else{return};
    let id=core.item().id(host);
    let rate=if id==CORE {Some(CORE_RATE)} else if id==FUSION {Some(FUSION_RATE)} else {None};
    let Some(rate)=rate.filter(|rate|*rate<=profile.capacity-stored) else {
        relay::charge(host,level,entity,Some(core),core_slot,stored,profile);
        return
    };
    let mut input=None;
    let (modified,generated)=if id==CORE{
        let Ok(held)=entity.item_slot(host,core_slot+1)else{return};
        let mut rod=held.filter(|stack|stack.item().id(host)==ROD);
        let maximum = settings::server(ROD_FUEL) as i32;
        let action=generator_core(core_progress(&core),rod.as_ref().map(|rod| fuel(rod, maximum)));
        let Some(next)=action.progress else{return};
        if core.apply_components(&Compound::from([(CORE_PROGRESS.into(),Tag::Long(next))])).is_err(){return}
        if let Some(remaining)=action.fuel {
            let Some(mut rod)=rod.take()else{return};
            if !fuel_after(&mut rod,remaining){return}
            input=Some(rod);
        }
        (true,action.generated)
    }else if FUSION_INFINITE{(false,rate)}
    else {
        let fuel=fusion_fuel(&core);if fuel<=0{return}
        if core.apply_components(&Compound::from([(FUSION_FUEL.into(),Tag::Int(fuel-FUSION_COST))])).is_err(){return}
        (true,rate)
    };
    let _:Result<(),()>=host.transaction(|host,tx|{
        if modified && !matches!(entity.set_item_slot(host,tx,core_slot,Some(core)),Ok(true)){return Err(())}
        if let Some(rod)=input {
            if !matches!(entity.set_item_slot(host,tx,core_slot+1,Some(rod)),Ok(true)){return Err(())}
        }
        let accepted=generated.min(profile.receive);
        if accepted>0 && !matches!(entity.merge_data(host,Compound::from([(DHD_ENERGY_KEY.into(),Tag::Long(stored+accepted))])),Ok(true)){return Err(())}
        Ok(())
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn store_and_relay_are_mutually_exclusive_at_the_original_reserve(){
        assert!(below_reserve(65,100));
        assert!(!below_reserve(66,100));
        assert!(!below_reserve(100,100));
    }
    #[test] fn core_restarts_on_rod_without_producing_energy_on_refill_tick(){
        assert_eq!(generator_core(CORE_DEFAULT,None).generated,CORE_RATE);
        assert_eq!(generator_core(CORE_MAX-1,None).progress,Some(CORE_MAX));
        assert_eq!(generator_core(CORE_MAX,None).progress,None);
        assert_eq!(generator_core(CORE_MAX,Some(0)).progress,None);
        assert_eq!(generator_core(CORE_MAX,Some(2)),Reaction{progress:Some(CORE_REFILL),fuel:Some(1),generated:0});
    }
}
