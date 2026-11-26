//! Java's unopened map carries the merchant dimension until the recipient opens it.
use mod_api::{ComponentTypesEvent, Hand, HostSide, HostTransaction, InteractionResult,
              ItemPart, ItemPlace, ItemResource, ItemStack, LootFunctionEvent, Registrar,
              ResourceHandler, SoundSource, StatType, Tag, Text, UseItemEvent};

#[path="treasure_maps_generated.rs"]
mod original;
use original::*;

pub(crate) fn components(event: &mut ComponentTypesEvent<'_>) {
    for name in [DIMENSION,TARGET_STRUCTURE,DECORATION_TYPE,SKIP_LOADED_CHUNKS] {
        if !event.types.iter().any(|known| known == name) {
            event.types.push(name.to_owned());
        }
    }
}

pub(crate) fn stamp(event: &mut LootFunctionEvent<'_>) {
    if event.kind != STAMP { return; }
    if let Some(level) = event.ctx.place.as_ref().and_then(|p|p.level.as_ref()) {
        event.stack.components.push((DIMENSION.to_owned(),Some(Tag::String(level.dimension.as_str().into()))));
    } else {
        // Java always binds a traded map to the merchant level.
        event.stack.count = 0;
    }
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    let key = registrar.item_key(ITEM);
    registrar.item_part(key, MapUse);
}

struct MapUse;

fn failure((key,color):(&str,&str),args:Vec<Text>)->Text{
    let mut message=Text::translate(key,args);
    message.style.color=Some(color.to_owned());
    message
}

fn data<'a>(stack:&'a ItemStack,key:&str)->Option<&'a Tag> {
    stack.components()?.as_nbt().get(&key.into())
}

fn string(stack:&ItemStack,key:&str)->Option<String> {
    match data(stack,key)? {
        Tag::String(text)=>text.to_string().ok(),
        _=>None,
    }
}

#[mod_api::horizon_part]
impl ItemPart for MapUse {
    fn use_item(&self,side:HostSide<'_>,event:&mut UseItemEvent<'_>)->Option<InteractionResult> {
        // An unbound Java map uses the normal empty-map behavior inherited from its target template.
        let HostSide::Server(host)=side else {return Some(InteractionResult::Success)};
        if let Some(expected) = string(event.stack,DIMENSION) {
            let Some(player) = host.player(event.player) else {return Some(InteractionResult::Pass)};
            let Some(level) = player.entity().level(host) else {return Some(InteractionResult::Pass)};
            let Some(current) = level.dimension().id(host) else {return Some(InteractionResult::Pass)};
            if wrong_dimension(&expected, current.as_ref()) {
                let _ = player.action_bar(host,failure(WRONG_DIMENSION,vec![Text::literal(expected)]));
                return Some(InteractionResult::Pass);
            }
        }
        let target = string(event.stack,TARGET_STRUCTURE)?;
        Some(open(host,event,&target).unwrap_or(InteractionResult::Pass))
    }
}

fn open(host:&mut dyn mod_api::ServerHost,event:&UseItemEvent<'_>,target:&str)->Option<InteractionResult> {
        let player=host.player(event.player)?;
        let entity=player.entity();
        let level=entity.level(host)?;
        let decoration=string(event.stack,DECORATION_TYPE).unwrap_or_else(||DEFAULT_DECORATION.to_owned());
        let skip=matches!(data(event.stack,SKIP_LOADED_CHUNKS),Some(Tag::Byte(v)) if *v!=0);
        let Some((_,_,_,center,table))=ROUTES.iter().find(|(t,d,s,_,_)|*t==target.trim_start_matches('#') && *d==decoration && *s==skip) else {return Some(InteractionResult::Pass)};
        let pos=entity.position(host)?;
        let origin=if *center {[f64::from(CENTER[0]),0.,f64::from(CENTER[1])]}else{pos.map(f64::floor)};
        let mut result=level.roll_loot(host,table,origin,None,Some(entity)).ok()??;
        if result.len()!=1 || data(&result[0],"minecraft:map_id").is_none() {
            let _=player.action_bar(host,failure(MISSING_STRUCTURE,vec![]));
            player.set_item_cooldown(host,ITEM,COOLDOWN);
            return Some(InteractionResult::Pass);
        }
        let mut filled=result.pop()?;
        filled.copy_component_from(event.stack,"minecraft:item_name");
        let infinite = player.has_infinite_materials(host)?;
        let consume = consume_count(infinite);
        if consume == 0 {
            // Every exploration map has a freshly allocated map ID. Inventory.add can
            // only insert this new one into a free main slot. On overflow the 1.21.1
            // Inventory.add accepts and clears the remainder for an instabuild player.
            let occupied = player.inventory_slots(host)?;
            let free = (0..36).find(|slot| !occupied.iter().any(|(used,_)| used == slot));
            if let Some(slot) = free {
                let place = ItemPlace::PlayerSlot{player:event.player, slot:slot as i32};
                let inserted: Result<(),()> = host.transaction(|host,tx|
                    (place.insert(host,tx,&ItemResource::of(&filled),1)==1).then_some(()).ok_or(()));
                inserted.ok()?;
            } else if !infinite {
                player.drop_stack(host,filled,DROP_BY_PLAYER).ok()?;
            }
        } else {
            let slot=if event.hand==Hand::Off {-106} else {i32::try_from(player.selected_slot(host)?).ok()?};
            let hand=ItemPlace::PlayerSlot{player:event.player,slot};
            let replaced:Result<(),()> = host.transaction(|host,tx|{
                if hand.extract(host,tx,&ItemResource::of(event.stack),consume)!=consume
                    || hand.insert(host,tx,&ItemResource::of(&filled),1)!=1 {return Err(())}
                Ok(())
            });
            replaced.ok()?;
        }
        player.award_stat(host,StatType::Used,ITEM,1);
        level.play_sound(host,SOUND,pos,SoundSource::Players,1.,1.);
        Some(InteractionResult::SuccessServer)
}

