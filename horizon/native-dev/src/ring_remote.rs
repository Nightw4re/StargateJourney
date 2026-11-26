//! Item use and tooltip adapters for the source RingRemoteItem.
use mod_api::{ClientHost, ComponentId, Hand, HostSide, HostTransaction, InteractionResult, ItemComponentHandler,
    ItemPart, ItemPlace, ItemStack, Registrar, ServerHost, Tag, Text, TooltipEvent, UseItemEvent};
use crate::{crystal_computer::held_data_ref, crystal_memory as memory, ring_route::{self, Origin, history::Destination, remote_route}};

#[path = "ring_remote_generated.rs"]
pub(crate) mod original;
#[path="ring_remote_discovery.rs"] pub(crate) mod discovery;
#[derive(Clone,Copy)] enum Action { Nearest, Memory(Option<Destination>) }

pub(crate) fn register(registrar: &mut dyn Registrar) {
    discovery::register(registrar);
    let key = registrar.item_key(original::REMOTE);
    registrar.item_part(key, RingRemote);
}

pub(crate) fn index(stack: &ItemStack) -> i32 {
    match stack.components().and_then(|p| p.as_nbt().get(&original::INDEX.into())) {
        Some(Tag::Int(n)) => *n,
        _ => 0,
    }
}

fn label(entry: &mod_api::Compound, selected: bool) -> Text {
    let mut text = if memory::is_ring_target(entry) {
        let name = memory::name(entry);
        let data = memory::display(entry);
        if name.is_empty() { Text::literal(data) }
        else if selected { Text::literal(name) }
        else { Text::literal(format!("[{name}] {data}")) }
    } else {
        Text::translate(if selected {original::INVALID} else {original::INVALID_TOOLTIP},vec![])
    };
    let color = if !memory::is_ring_target(entry) { "dark_red" }
        else if !memory::name(entry).is_empty() { "green" }
        else if matches!(memory::ring_target(entry),memory::RingTarget::Id(_)) { "aqua" }
        else { "yellow" };
    text.style.color = Some(color.to_owned());
    text
}

fn use_remote(host: &mut dyn ServerHost, uuid:u128, hand: Hand) -> Option<()> {
    let player = host.player(uuid)?;
    let entity = player.entity();
    let level = entity.level(host)?;
    let slot = if hand == Hand::Off { -106 } else { i32::try_from(player.selected_slot(host)?).ok()? };
    let place = ItemPlace::PlayerSlot {player:uuid,slot};
    let held = place.resource(host)?;
    let remote = held.as_stack();
    if remote.item().id(host) != original::REMOTE || place.amount(host) != 1 {return None;}
    let current = index(remote);
    let nested = held_data_ref(remote).ok()?.and_then(|nbt| ItemStack::from_nbt(host,nbt));
    let crystal = nested.as_ref().filter(|item| memory::capacity(&item.item().id(host)).is_some());
    let entries = crystal.and_then(|s| s.components()).and_then(|p| p.as_nbt().get(&memory::COMPONENT.into()));
    let list = memory::entry_tags(entries).unwrap_or_default();

    let item_id = nested.as_ref().map(|item| item.item().id(host));
    let mode = original::use_mode(entity.is_shift_key_down(host)?, item_id.as_deref());
    if mode == original::UseMode::Select {
        if let Some(next) = original::next(current,list.len()) {
            let setter = ItemComponentHandler::new(place,ComponentId::new(original::INDEX)?);
            host.transaction(|host,tx| setter.write(host,tx,Some(Tag::Int(next))).then_some(()).ok_or(())).ok()?;
            let mut message = Text::literal(format!("[{next}] "));
            message.style.color = Some("blue".to_owned());
            let selected = usize::try_from(next).ok().and_then(|i| list.get(i));
            message.children.push(match selected {
                Some(Tag::Compound(entry)) => label(entry,true),
                _ => Text::translate(original::INVALID,vec![]),
            });
            let _ = player.action_bar(host,message);
        }
        return Some(());
    }

    let pos = entity.position(host)?.map(|v| v.floor() as i32);
    let action=if mode==original::UseMode::Memory {
        let entry = usize::try_from(current).ok().and_then(|i| list.get(i));
        let target = match entry {
            Some(Tag::Compound(value)) => match memory::ring_target(value) {
                memory::RingTarget::Id(id) => id.try_into().ok().map(Destination::Id),
                memory::RingTarget::Coordinates(pos) => Some(Destination::Coordinates(pos)),
                _ => None,
            },
            _ => None,
        };
        Action::Memory(target)
    }else{Action::Nearest};
    discovery::begin(host,level,pos,uuid,action);
    Some(())
}

fn remote_error(key:&str,color:&str)->Text{
    let mut text=Text::translate(key,vec![]);text.style.color=Some(color.into());text
}
fn dispatch(host:&mut dyn ServerHost,level:mod_api::LevelRef,pos:[i32;3],uuid:u128,action:Action){
    let Some(player)=host.player(uuid)else{return};
    let Some(source) = remote_route::nearest_source(host,level,pos) else {
        let _ = player.action_bar(host,remote_error(original::NO_RINGS,original::NO_RINGS_COLOR)); return;
    };
    if remote_route::busy(host,level,source) {
        let _ = player.action_bar(host,remote_error(original::BUSY,original::BUSY_COLOR)); return;
    }
    let destination=match action{
        Action::Memory(Some(target))=>target,
        Action::Memory(None)=>{
            let _=player.action_bar(host,remote_error(original::INVALID,original::INVALID_COLOR));return;
        }
        Action::Nearest=>{
        let Some(id) = remote_route::nearest_target(host,level,source) else {
            let _ = player.action_bar(host,remote_error(original::NO_RINGS,original::NO_RINGS_COLOR)); return;
        };
        Destination::Id(id)
        }
    };
    let origin=Origin::Platform(source,uuid);
    if let Err(reason)=ring_route::dial_from(host,level,origin,destination,uuid){
        origin.failure(host,level,reason);
    }
}

struct RingRemote;

#[mod_api::horizon_part]
impl ItemPart for RingRemote {
    fn use_item(&self, side: HostSide<'_>, event: &mut UseItemEvent<'_>) -> Option<InteractionResult> {
        if let HostSide::Server(host) = side {
            use_remote(host,event.player,event.hand);
            Some(InteractionResult::SuccessServer)
        } else { Some(InteractionResult::Success) }
    }

    fn tooltip(&self, host: &dyn ClientHost, event: &mut TooltipEvent<'_>) {
        let held = held_data_ref(event.stack).ok().flatten().and_then(|raw| ItemStack::from_nbt(host,raw));
        let mut header = Text::translate(original::HOLDING,vec![]);
        header.children.push(Text::literal(": "));
        header.children.push(held.as_ref().map(|s| Text::translate("chat.square_brackets",vec![Text::literal(host.hover_name(s))]))
            .unwrap_or_else(||Text::literal("[-]")));
        event.lines.push((header,0xffffffff));
        if let Some(item) = held.as_ref().filter(|s|memory::capacity(&s.item().id(host)).is_some()) {
            let entries = item.components().and_then(|p|p.as_nbt().get(&memory::COMPONENT.into()));
            let selected = index(event.stack);
            for (i,tag) in memory::entry_tags(entries).unwrap_or_default().iter().enumerate() {
                let Tag::Compound(entry) = tag else {continue};
                let [selected_prefix,selected_suffix,normal_prefix,normal_suffix] = original::PREFIX;
                let (prefix,suffix) = if i32::try_from(i).ok() == Some(selected) {
                    (selected_prefix,selected_suffix)
                } else { (normal_prefix,normal_suffix) };
                let mut line = Text::literal(format!("{prefix}{i}{suffix}"));
                line.children.push(label(entry,false));
                event.lines.push((line,0x5555ffff));
            }
        }
        for &(key,color,italic) in original::HINTS {
            let mut line = Text::translate(key,vec![]);
            line.style.italic = Some(italic);
            event.lines.push((line,color));
        }
    }
}

