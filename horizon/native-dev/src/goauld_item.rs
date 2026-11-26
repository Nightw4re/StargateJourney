//! The Goa'uld stack shows its original saved float health when it is wounded.
use mod_api::{HostSide, InteractionResult, ItemInteractMobEvent, ClientHost,ComponentTypesEvent,ItemBarEvent,ItemPart,Registrar,Tag};
include!("goauld_item_generated.rs");

struct Symbiote;

pub(crate) fn register(r:&mut dyn Registrar) {
    let item=r.item_key(ITEM);
    r.item_part(item,Symbiote);
}

pub(crate) fn components(e:&mut ComponentTypesEvent<'_>) {e.types.push(COMPONENT.to_owned());}

fn health_bar(info:Option<&Tag>)->Option<(i32,u32)>{
    let Tag::Compound(fields)=info? else{return None};
    let Tag::Float(n)=fields.get(&HEALTH.into())? else{return None};
    let health=f32::from_bits(*n);
    let (width,hue)=display(health)?;
    // The original passes full saturation and brightness to Minecraft Mth.hsvToRgb.
    let h=hue*6.0;
    let index=h as u32%6;
    let fraction=h-index as f32;
    let up=1.0-(1.0-fraction);
    let down=1.0-fraction;
    let (r,g,b)=match index {
        0=>(1.0,up,0.0),1=>(down,1.0,0.0),2=>(0.0,1.0,up),
        3=>(0.0,down,1.0),4=>(up,0.0,1.0),_=>(1.0,0.0,down),
    };
    let channel=|n:f32|(n*255.0).clamp(0.,255.) as u32;
    Some((width,channel(r)<<16|channel(g)<<8|channel(b)))
}

#[mod_api::horizon_part]
impl ItemPart for Symbiote {
    fn item_interact_mob(&self,side:HostSide<'_>,event:&mut ItemInteractMobEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(host)=side else{return None};
        let target=host.entity(u32::try_from(event.entity).ok()?)?;
        let kind=target.kind(host)?.id(host);
        // Eligible host success needs all takeover side effects before the Java stack debit.
        (!MOB_HOSTS.contains(&kind.as_str())).then_some(InteractionResult::Fail)
    }
    fn item_bar(&self,_:&dyn ClientHost,e:&mut ItemBarEvent<'_>){
        *e.bar=health_bar(e.stack.components().and_then(|c|c.as_nbt().get(&COMPONENT.into())));
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    use mod_api::Compound;
    fn for_health(n:Tag)->Option<(i32,u32)>{
        health_bar(Some(&Tag::Compound(Compound::from([(HEALTH.into(),n)]))))
    }
    #[test]
    fn original_item_uses_typed_wounded_health_only(){
        assert_eq!(health_bar(None),None);
        assert_eq!(for_health(Tag::Int(3)),None);
        assert_eq!(for_health(Tag::Float(0_f32.to_bits())),None);
        assert_eq!(for_health(Tag::Float(MAX_HEALTH.to_bits())),None);
        assert_eq!(for_health(Tag::Float((MAX_HEALTH/2.).to_bits())),Some(((WIDTH/2.).round() as i32,0xffff00)));
    }
}

