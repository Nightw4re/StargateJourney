//! Preserve vanilla arrow flight, pickup and bow enchantments. Only override the Java specialized block hit.
use mod_api::{Compound,Flow,ProjectileImpactEvent,ServerHost,Tag};
#[allow(warnings)]
#[path="trinium_arrow_rules.rs"]
mod original;
include!("trinium_arrow_generated.rs");

fn ammunition(data:&Compound)->bool {
    // In AbstractArrow, the item is the saved pickup stack and the weapon is only present when fired.
    // ArrowItem.asProjectile makes a regular arrow for a dispenser, even for this ammunition.
    let Some(Tag::Compound(item))=data.get(&"item".into())else{return false};
    matches!(data.get(&"weapon".into()),Some(Tag::Compound(_)))
        && matches!(item.get(&"id".into()),Some(Tag::String(id)) if id.to_string_lossy()==AMMO)
}

pub(crate) fn impact(host:&mut dyn ServerHost,e:&mut ProjectileImpactEvent<'_>)->Flow{
    if e.cancelled || e.entity.is_some() || e.kind!="minecraft:arrow"{return Flow::Continue}
    let Some(level)=host.level(e.dimension)else{return Flow::Continue};
    let Some(state)=level.block_state(host,e.block)else{return Flow::Continue};
    let Some(key)=host.block_state_string(state).and_then(|s|host.block_key(s.split('[').next()?))else{return Flow::Continue};
    if host.block_in_tag(key,BREAKABLE)!=Some(true){return Flow::Continue}
    let Some(arrow)=host.entity(e.projectile)else{return Flow::Continue};
    let Some([x,y,z])=arrow.velocity(host)else{return Flow::Continue};
    if !original::TriniumArrowRules::breaks_block(true,x*x+y*y+z*z)
        || !arrow.nbt(host).is_some_and(|d|ammunition(&d)){
        return Flow::Continue;
    }
    // The original override does not invoke AbstractArrow.onHitBlock on the breaking branch.
    let _=level.destroy_block(host,e.block,true,None,false);
    e.cancelled=true;
    Flow::Cancel
}

#[cfg(test)]
mod tests{
    use super::*;
    fn pickup(id:&str,weapon:bool)->Compound{
        let mut nbt=Compound::from([("item".into(),Tag::Compound(Compound::from([("id".into(),Tag::String(id.into()))])))]);
        if weapon{nbt.insert("weapon".into(),Tag::Compound(Compound::new()));}
        nbt
    }
    #[test]
    fn only_fired_trinium_ammunition_gets_the_override(){
        assert!(ammunition(&pickup(AMMO,true)));
        assert!(!ammunition(&pickup("minecraft:arrow",true)));
        assert!(!ammunition(&pickup(AMMO,false)));
    }
    #[test]
    fn tag_and_original_squared_speed_are_both_required(){
        let threshold=original::TriniumArrowRules::MIN_BREAK_SPEED_SQR;
        assert!(original::TriniumArrowRules::breaks_block(true,threshold));
        assert!(!original::TriniumArrowRules::breaks_block(true,threshold-0.001));
        assert!(!original::TriniumArrowRules::breaks_block(false,threshold+1.));
    }
}

