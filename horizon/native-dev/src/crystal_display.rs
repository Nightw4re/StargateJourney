//! Bridge the source crystal charge bar and localized tooltip rows into the item callbacks.
use mod_api::{ClientHost, ItemBarEvent, ItemPart, ItemStack, Registrar, Tag, Text, TooltipEvent};

enum Field { Plain, Stored, Target, Rate, Efficiency }
type Line = (Field,&'static str,&'static str,&'static str,&'static str);
include!("crystal_display_generated.rs");

struct CrystalItem { tier:usize, energy:bool }

pub(super) fn register(registrar:&mut dyn Registrar) {
    for (index,tier) in super::TIERS.iter().enumerate() {
        for (id,energy) in [(tier.item,true),(tier.transfer_item,false)] {
            let key=registrar.item_key(id);
            registrar.item_part(key,CrystalItem{tier:index,energy});
        }
    }
}
fn stored(stack:&ItemStack)->i64 {
    match stack.components().and_then(|c|c.as_nbt().get(&ENERGY_COMPONENT.into())) {
        Some(Tag::Long(value))=>*value, _=>DEFAULT_ENERGY,
    }
}
fn meter(energy:i64,capacity:i64)->(i32,u32) {
    let width=(METER_WIDTH*(energy as f32)/(capacity as f32)).round() as i32;
    let hue=(energy as f32 / capacity as f32).max(0.)/HUE_DIVISOR;
    let sector=(hue*6.) as i32;
    let value=hue*6.-sector as f32;
    let (r,g,b)=match sector%6 {
        0=>(1.,value,0.),1=>(1.-value,1.,0.),2=>(0.,1.,value),
        3=>(0.,1.-value,1.),4=>(value,0.,1.),_=>(1.,0.,1.-value),
    };
    let channel=|v:f32|((v*255.) as i32).clamp(0,255) as u32;
    (width, channel(r)<<16 | channel(g)<<8 | channel(b))
}
#[mod_api::horizon_part]
impl ItemPart for CrystalItem {
    fn item_bar(&self,host:&dyn ClientHost,event:&mut ItemBarEvent<'_>) {
        if !self.energy { return; }
        let amount=stored(event.stack);
        if amount<=0 || crate::creative_tabs::energy_bar_disabled(host) {
            *event.bar=None;
            return;
        }
        let tier=&super::TIERS[self.tier];
        let values=super::values(true).read().unwrap();
        *event.bar=Some(meter(amount,values.value(&super::OPTIONS[tier.capacity])));
    }
    fn tooltip(&self,_:&dyn ClientHost,event:&mut TooltipEvent<'_>) {
        let tier=&super::TIERS[self.tier];
        let values=super::values(true).read().unwrap();
        let get=|index:usize|values.value(&super::OPTIONS[index]);
        for (field,key,color,prefix,suffix) in if self.energy {ENERGY_LINES} else {TRANSFER_LINES} {
            let amount=match field {
                Field::Stored=>format!("{}{}{}",crate::energy::format_energy(stored(event.stack)),CAPACITY_SEPARATOR,
                                       crate::energy::format_energy(get(tier.capacity))),
                Field::Target=>crate::energy::format_energy(get(tier.target)),
                Field::Rate=>crate::energy::format_energy(get(tier.transfer_rate)),
                Field::Efficiency=>MULTIPLIERS[self.tier].to_string(),
                Field::Plain=>String::new(),
            };
            let mut row=Text::translate(*key,vec![]);
            if !amount.is_empty() {row.children.push(Text::literal(format!("{prefix}{amount}{suffix}")));}
            row.style.color=Some((*color).into());
            event.lines.push((row,0xffffffff));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn bar_interpolates_using_synced_capacity() {
        assert_eq!(meter(1,2), (7,0xffff00));
        assert_eq!(meter(2,2), (13,0x00ff00));
        assert_eq!(meter(0,i64::MAX),(0,0xff0000));
    }
}
