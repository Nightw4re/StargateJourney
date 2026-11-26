//! Display the Java fluid capability on a direct vial or a holder's nested item.
use mod_api::{ClientHost, ItemBarEvent, ItemResource, ItemStack, Tag, Text, TooltipEvent};
use crate::energy::{FLUID_COMPONENT, world};
use crate::energy_items::held_vial;
#[path = "vial_holders_generated.rs"]
pub(crate) mod original;

include!("fluid_models_generated.rs");

pub(crate) fn register(event:&mut mod_api::RegisterRangeSelectItemModelPropertyEvent<'_>) {
    for &(_,property,_) in MODELS {
        if !event.properties.iter().any(|p|p==property){event.properties.push(property.into());}
    }
}

pub(crate) fn value(host:&dyn ClientHost,event:&mut mod_api::ItemModelRangePropertyEvent<'_>) {
    let item=event.stack.item().id(host);
    let Some(&(_,_,holder))=MODELS.iter().find(|&&(id,property,_)|id==item && property==event.property) else{return};
    let held;
    let stack=if holder {
        held=held_vial(host,&ItemResource::of(event.stack)).ok().flatten();
        held.as_ref()
    } else {Some(event.stack)};
    let amount=stack.and_then(content).map_or(0,|(_,units)|units);
    event.value=fraction(amount,world::client().vial_capacity).clamp(0.0,1.0);
}

fn content(stack: &ItemStack) -> Option<(String, i32)> {
    let Tag::Compound(nbt) = stack.components()?.as_nbt().get(&FLUID_COMPONENT.into())? else {return None};
    match (nbt.get(&"id".into()), nbt.get(&"amount".into())) {
        (Some(Tag::String(id)), Some(Tag::Int(amount))) if *amount > 0 => Some((id.to_string_lossy(), *amount)),
        _ => None,
    }
}

pub(crate) fn tooltip(host: &dyn ClientHost, event: &mut TooltipEvent<'_>, holder: bool) {
    let vial;
    let stack = if holder {
        vial = held_vial(host, &ItemResource::of(event.stack)).ok().flatten();
        let mut line = Text::translate(original::HOLDING, vec![]);
        line.children.push(Text::literal(": "));
        line.children.push(vial.as_ref().map_or_else(|| Text::literal(original::EMPTY),
            |item| Text::translate("chat.square_brackets", vec![Text::literal(host.hover_name(item))])));
        event.lines.push((line, 0xffffffff));
        vial.as_ref()
    } else { Some(&*event.stack) };
    let mut line = Text::translate(original::FLUID, vec![]);
    line.children.push(Text::literal(": "));
    match stack.and_then(content).and_then(|(id, units)| original::label(&id).map(|label| (label, units))) {
        Some(((name, color), units)) => {
            let mut amount = Text::translate(name, vec![]);
            amount.style.color = Some(color.to_owned());
            amount.children.push(Text::literal(format!(": {units} mB")));
            line.children.push(amount);
        }
        None => line.children.push(Text::literal("0 mB")),
    }
    event.lines.push((line, 0xffffffff));
}

pub(crate) fn bar(host: &dyn ClientHost, e: &mut ItemBarEvent<'_>) {
    let amount = held_vial(host, &ItemResource::of(e.stack)).ok().flatten()
        .as_ref().and_then(content).map_or(0, |(_, units)| units);
    let capacity = world::client().vial_capacity;
    let fraction = fraction(amount,capacity);
    let h = (fraction / original::DIVISOR * 6.0).rem_euclid(6.0);
    let x = 1.0 - (h.rem_euclid(2.0) - 1.0).abs();
    let (r,g,b) = match h as u32 {
        0 => (1.0,x,0.0), 1 => (x,1.0,0.0), 2 => (0.0,1.0,x),
        3 => (0.0,x,1.0), 4 => (x,0.0,1.0), _ => (1.0,0.0,x),
    };
    *e.bar = Some(((original::WIDTH * fraction).round() as i32,
        ((r * 255.0) as u32) << 16 | ((g * 255.0) as u32) << 8 | (b * 255.0) as u32));
}

