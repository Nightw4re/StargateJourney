//! Host callbacks for upstream charcoal rubbings and the read-only symbol paper screen.
use mod_api::{ClientHost, Compound, EquipmentSlot, Flow, GameMode, Hand, HostSide, HostTransaction,
    InteractionResult, ItemKey, ItemPart, ItemPlace, ItemResource, ItemStack, MenuReplace, Registrar,
    ScreenRenderPreEvent, ServerHost, SoundSource, StatType, Tag, Text, TooltipEvent, UseItemEvent, UseOnEvent};

#[path = "symbol_paper_generated.rs"]
pub(crate) mod original;
use original as src;
#[path="origin_pack.rs"] pub(crate) mod origin_pack;
#[path="symbols_pack.rs"] pub(crate) mod symbols_pack;
const MARK: &str = "sgjourney_open_symbol_paper";

fn string(data:&Compound, key:&str)->Option<String> {
    match data.get(&key.into()) { Some(Tag::String(s)) => Some(s.to_string_lossy()), _ => None }
}

fn hands(host:&dyn ServerHost, uuid:u128, hand:Hand)->Option<(ItemPlace,ItemPlace)> {
    let selected = i32::try_from(host.player(uuid)?.selected_slot(host)?).ok()?;
    let slot = |slot| ItemPlace::PlayerSlot {player:uuid,slot};
    Some(if hand == Hand::Off {(slot(-106),slot(selected))} else {(slot(selected),slot(-106))})
}

pub(crate) fn ring_owner(host:&dyn ServerHost,level:mod_api::LevelRef,pos:[i32;3],state:&str)->Option<[i32;3]> {
    let id=state.split('[').next()?;
    if id==crate::milky_way::RING {return crate::milky_way::rubbing_base(host,level,pos,state)}
    let owner=src::ring_base(id)?;
    let property=|name:&str|state.split(['[',',',']']).find_map(|p|{
        let (key,v)=p.split_once('=')?;(key==name).then_some(v)
    });
    let (width,height)=src::part(property("stargate_part")?)?;
    let (x,z)=match property("facing")?{"north"=>(0,-1),"east"=>(1,0),"south"=>(0,1),"west"=>(-1,0),_=>return None};
    let (forward,vertical)=match property("orientation").unwrap_or("regular"){
        "regular"=>(0,-height),"upward"=>(height,0),"downward"=>(-height,0),_=>return None
    };
    let base=[pos[0].checked_add(width*z+forward*x)?,pos[1].checked_add(vertical)?,pos[2].checked_add(-width*x+forward*z)?];
    (host.block_state_string(level.block_state(host,base)?)?.split('[').next()==Some(owner)).then_some(base)
}

fn engraving(kind:&str, data:&Compound)->Compound {
    let number = match data.get(&src::NUMBER_TAG.into()) {Some(Tag::Int(n)) => *n, _=>0};
    let has_address = matches!(data.get(&src::ADDRESS_TAG.into()), Some(Tag::IntArray(a)) if !a.is_empty());
    let (origin, symbols) = src::readable(kind,number,has_address);
    let mut printed = Compound::new();
    if origin {
        let key = if kind == "symbol" {src::GLYPH_TAG} else {src::ORIGIN_TAG};
        if let Some(id) = string(data,key) {printed.insert(src::ORIGIN.into(), Tag::String(id.as_str().into()));}
    }
    if symbols {
        if let Some(id) = string(data,src::SYMBOLS_TAG) {printed.insert(src::SYMBOLS.into(), Tag::String(id.as_str().into()));}
    }
    printed
}

struct Charcoal(ItemKey);
struct Paper;

#[mod_api::horizon_part]
impl ItemPart for Charcoal {
    fn use_on(&self, side:HostSide<'_>, ev:&mut UseOnEvent<'_>)->Option<InteractionResult> {
        let HostSide::Server(host) = side else {return None};
        let player = host.player(ev.player)?;
        let level = player.level(host)?;
        let state = host.block_state_string(level.block_state(host,ev.pos)?)?;
        let id = state.split('[').next()?;
        let (kind,pos) = if src::ring_base(id).is_some() {
            (src::source(id)?,ring_owner(host,level,ev.pos,&state)?)
        } else {(src::source(id)?,ev.pos)};
        let (held, other) = hands(host,ev.player,ev.hand)?;
        if held.resource(host)?.as_stack().item().id(host) != src::STICK {return None}
        let Some(input) = other.resource(host).filter(|r| r.as_stack().item().id(host)==src::PAPER) else {
            let mut msg = Text::translate(src::NO_PAPER,vec![]);
            msg.style.color = Some("red".into());
            let _ = player.action_bar(host,msg);
            return Some(InteractionResult::Fail)
        };
        let data = host.block_entity(level,pos).and_then(|be| be.data(host)).unwrap_or_default();
        let ink = engraving(kind,&data);
        if ink.is_empty() {return Some(InteractionResult::Fail)}
        let mut sheet = ItemStack::new(self.0,1)?;
        sheet.set_components(ink).ok()?;
        let creative = player.game_mode(host)? == GameMode::Creative;
        let living = host.living(player.entity())?;
        let at = player.entity().position(host)?;
        let result = host.transaction(|host,tx| {
            if !creative && other.extract(host,tx,&input,1) != 1 {return Err(())}
            if !creative && other.amount(host) == 0 {
                if other.insert(host,tx,&ItemResource::of(&sheet),1) != 1 {return Err(())}
            } else {player.give_stack(host,sheet).map_err(|_|())?;}
            Ok(())
        });
        if result.is_err() {return Some(InteractionResult::Fail)}
        if !creative {
            let slot = if ev.hand == Hand::Off {EquipmentSlot::OffHand} else {EquipmentSlot::MainHand};
            let _ = living.hurt_and_break(host,slot,src::WEAR);
        }
        let _ = player.award_stat(host, StatType::Used, src::STICK, 1);
        let _ = level.play_sound(host,src::SOUND,at,SoundSource::Players,1.,1.);
        Some(InteractionResult::SuccessServer)
    }
}

#[mod_api::horizon_part]
impl ItemPart for Paper {
    fn use_item(&self,side:HostSide<'_>,ev:&mut UseItemEvent<'_>)->Option<InteractionResult> {
        let HostSide::Server(host) = side else {return Some(InteractionResult::Success)};
        let item = hands(host,ev.player,ev.hand)?.0.resource(host)?;
        let mut marker = item.as_stack().clone();
        let mut tags = marker.components().map(|p| p.as_nbt().clone()).unwrap_or_default();
        tags.insert("minecraft:custom_data".into(),Tag::Compound(Compound::from([(MARK.into(),Tag::Byte(1))])));
        marker.set_components(tags).ok()?;
        host.open_menu(ev.player,1,Text::literal(""),vec![Some(marker)],MenuReplace::CloseFirst).ok()??;
        Some(InteractionResult::SuccessServer)
    }
    fn tooltip(&self,_:&dyn ClientHost,ev:&mut TooltipEvent<'_>) {
        let Some(patch) = ev.stack.components() else {return};
        let data = patch.as_nbt();
        for (id, label, color) in [(string(data,src::ORIGIN).as_deref().and_then(origin_pack::name),"info.sgjourney.point_of_origin",0xffaa00aa),
            (string(data,src::SYMBOLS).as_deref().and_then(|id|symbols_pack::names(id).map(|entry|entry.0).or_else(||src::symbols(id).map(|(_,n)|n.to_owned()))),"info.sgjourney.symbols",0xffff55ff)] {
            if let Some(name) = id {
                let mut line = Text::translate(label,vec![]);
                line.children.extend([Text::literal(": "), Text::translate(name,vec![])]);
                if label == "info.sgjourney.symbols" {
                    if let Some(set)=string(data,src::SYMBOLS).as_deref().and_then(|id|symbols_pack::names(id).map_or_else(||src::set_name(id).map(str::to_owned),|entry|entry.1)) {
                        line.children.extend([Text::literal(" ("),Text::translate(set,vec![]),Text::literal(")")]);
                    }
                }
                ev.lines.push((line,color));
            }
        }
    }
}

fn marker(host:&dyn ClientHost)->Option<ItemStack> {
    let menu = host.local_player()?.container_menu(host)?;
    let item = menu.slot(host,0)??;
    if item.item().id(host) != src::OUTPUT {return None}
    let Tag::Compound(data) = item.components()?.as_nbt().get(&"minecraft:custom_data".into())? else {return None};
    matches!(data.get(&MARK.into()),Some(Tag::Byte(1))).then_some(item)
}

pub(crate) fn active(host:&dyn ClientHost,screen:&str)->bool {
    screen=="inventory" && marker(host).is_some()
}

pub(crate) fn render(host:&dyn ClientHost,e:&mut ScreenRenderPreEvent<'_>)->Flow {
    if e.screen.id!="inventory" {return Flow::Continue}
    let Some(item) = marker(host) else {return Flow::Continue};
    let data = item.components().unwrap().as_nbt();
    let [sw,sh] = e.draw.size();
    let [w,h] = src::SIZE;
    let bounds=[((sw-w)/2.).floor(),((sh-h)/2.).floor(),w,h];
    e.draw.sprite("sgjourney:gui/symbol_paper/background",[0.,0.,w,h],bounds,None);
    if let Some((image,_)) = string(data,src::ORIGIN).as_deref().and_then(origin_pack::donor).and_then(src::point_of_origin) {
        let s = src::CENTER;
        e.draw.sprite(image,[0.,0.,s,s],[(sw-s)/2.,(sh-s)/2.,s,s],None);
    }
    let unique=crate::milky_way::client_views::unique_symbols(host);
    if let Some((image,_))=string(data,src::SYMBOLS).as_deref().and_then(|id|symbols_pack::paper(id,unique).and_then(|(id,unique)|src::symbols_image(id,unique))) {
        e.draw.sprite(image,[0.,0.,w,h],bounds,None);
    }
    Flow::Cancel
}

#[path="dhd_item_hints.rs"] mod dhd_item_hints;
pub(crate) fn register(registrar:&mut dyn Registrar) {
    dhd_item_hints::register(registrar);
    let paper=registrar.item_key(src::OUTPUT);
    let stick=registrar.item_key(src::STICK);
    registrar.item_part(paper,Paper);
    registrar.item_part(stick,Charcoal(paper));
}
