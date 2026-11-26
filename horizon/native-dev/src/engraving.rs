//! Server-owned engraving preview. The temporary slot references a real inventory sheet.
//! The paper is never consumed, including if a player closes or disconnects.
use std::collections::HashMap;
use std::sync::{Arc,LazyLock,Mutex,atomic::{AtomicI32,Ordering}};
use mod_api::{BlockEntityPart,BlockPart,ClientHost,Compound,EquipmentSlot,GameMode,Hand,HostTransaction,
    IPayloadContext,IPayloadHandler,InteractionResult,ItemPlace,ItemStack,LevelRef,MenuClosedEvent,
    MenuRef,MenuReplace,PayloadBytes,PayloadHandleError,PayloadId,RandomSource,Registrar,ServerHost,SoundSource,Tag,Text};
use crate::symbol_paper::original as paper;
use super::original as graver;

#[derive(Clone,Copy,Debug,PartialEq)]
pub(crate) enum Kind { Gate,Dhd,Symbol,Cartouche }
pub(crate) struct Layout {
    id:&'static str,kind:Kind,sprite:&'static str,limit:usize,size:[f32;2],button:[f32;4],
    cycle:[f32;4],field:[f32;4],paper:[f32;2],inventory:[f32;2],hotbar:[f32;2]
}
include!("engraving_generated.rs");
#[path="engraving_ui.rs"] pub(crate) mod ui;
#[path="engraved_glyphs.rs"] mod glyphs;
pub(crate) use glyphs::{button_glyph,gate_glyph,switchable};
#[path="engraving_blocks.rs"] pub(crate) mod blocks;
#[path="symbol_generation.rs"] pub(crate) mod generation;

const MARK:&str="sgjourney_engraving";
#[derive(Clone)]
struct Session {token:i32,window:i32,dimension:String,pos:[i32;3],clicked:[i32;3],clicked_id:String,id:String,
    original:Compound,papers:[Option<ItemStack>;36],selected:i32,tool:ItemStack,hand:Hand}
static SESSIONS:LazyLock<Mutex<HashMap<u128,Session>>>=LazyLock::new(Default::default);
static TOKEN:AtomicI32=AtomicI32::new(1);

struct EngravingStorage { kind: Kind, registry: crate::gate_registry::GateRegistry }

#[mod_api::horizon_part]
impl BlockPart for EngravingStorage {
    fn use_without_item(&self, host: &mut dyn ServerHost, event: &mut mod_api::UseWithoutItemEvent<'_>)
        -> Option<InteractionResult>
    {
        (self.kind == Kind::Symbol).then(|| read_symbol(host, event.click.player, event.click.pos)).flatten()
    }

    fn use_item_on(&self, host: &mut dyn ServerHost, event: &mut mod_api::UseItemOnEvent<'_>)
        -> Option<InteractionResult>
    {
        (self.kind == Kind::Symbol).then(|| read_symbol(host, event.click.player, event.click.pos)).flatten()
    }

    fn state_for_placement(&self, level: &dyn mod_api::LevelHost, e: &mut mod_api::StateForPlacementEvent<'_>)
        -> Option<Option<mod_api::BlockState>>
    {
        match self.kind {
            Kind::Symbol | Kind::Cartouche => Some(blocks::placement_state(level, e, self.kind)),
            _ => None,
        }
    }

    fn on_destroyed_by_player(&self, host: &mut dyn ServerHost, event: &mut mod_api::OnDestroyedByPlayerEvent<'_>)
        -> Option<bool>
    {
        match self.kind {
            Kind::Symbol | Kind::Cartouche => blocks::harvest(host, event, self.kind),
            _ => None,
        }
    }
}
#[mod_api::horizon_part] impl BlockEntityPart for EngravingStorage {
    fn block_entity_update_tag(&self, event: &mut mod_api::BlockEntityUpdateTagEvent<'_>) -> Option<Compound> {
        glyph_update(&event.entity.nbt, self.kind)
    }

    fn block_entity_submit(&self, host: &dyn ClientHost, event: &mut mod_api::BlockEntitySubmitEvent<'_>) {
        let Some(state) = host.block_state_string(event.state) else { return };
        let Some(id) = state.split('[').next() else { return };
        let Some(layout) = layout(id) else { return };
        let unique=crate::milky_way::client_views::unique_symbols(host);
        if glyphs::render(event.draw,&state,&event.entity.nbt,layout.kind,unique).is_some()
            && !matches!(event.entity.nbt.get(&paper::SYMBOLS_TAG.into()),Some(Tag::String(s)) if glyphs::switchable(&s.to_string_lossy())) {
            event.draw.keep();
        }
    }

    fn block_entity_on_load(&self, side: mod_api::HostSide<'_>, event: &mut mod_api::BlockEntityOnLoadEvent) {
        let mod_api::HostSide::Server(host) = side else { return };
        match self.kind {
            Kind::Cartouche => crate::cartouche_addresses::load(host, event.entity, &self.registry),
            Kind::Symbol => generation::on_load(host, event.entity),
            _ => {}
        }
    }
}

pub(super) fn register(r:&mut dyn Registrar, registry: crate::gate_registry::GateRegistry) {
    for &id in STORES.iter().chain(LAYOUTS.iter().filter(|l|l.kind==Kind::Gate && !crate::milky_way::supports_portal(l.id)).map(|l|&l.id)) {
        let Some(layout) = layout(id) else { continue };
        if matches!(layout.kind, Kind::Symbol | Kind::Cartouche) {
            blocks::register(r, id, layout.kind);
        }
        if layout.kind == Kind::Cartouche {
            let block = r.block_key(id);
            r.block_part(block, crate::cartouche_addresses::Reader(registry.clone()));
        }
        let kind = r.block_entity_type(id).blocks(&[id]).build();
        if let Err(error) = r.block_entity_part(&kind, EngravingStorage {kind: layout.kind, registry: registry.clone()}) {
            eprintln!("Engraving storage {id}: {error:?}");
        }
    }
    r.payload_handlers().registrar("1").play_to_server(PayloadId(CHANNEL.into()),Arc::new(Update));
}

fn slot(host:&mut dyn ServerHost,uuid:u128,slot:i32)->Option<ItemStack>{
    let p=ItemPlace::PlayerSlot{player:uuid,slot};
    p.resource(host)?.to_stack(p.amount(host))
}

fn fields(data:&Compound,kind:Kind)->Compound{
    let keys:&[&str]=match kind {
        Kind::Gate|Kind::Dhd=>&[paper::ORIGIN_TAG,paper::SYMBOLS_TAG],
        Kind::Symbol=>&[paper::GLYPH_TAG,paper::SYMBOLS_TAG,paper::NUMBER_TAG],
        Kind::Cartouche=>&[paper::ADDRESS_TAG,paper::SYMBOLS_TAG,"dimension","address_type","galaxy"],
    };
    let mut saved=Compound::new();
    for &key in keys {
        if let Some(value)=data.get(&key.into()) {saved.insert(key.into(),value.clone());}
    }
    saved
}

fn resolve(host:&dyn ServerHost,level:LevelRef,pos:[i32;3],state:&str)->Option<(&'static Layout,[i32;3])>{
    let id=state.split('[').next()?;
    if let Some(owner)=paper::ring_base(id) {
        let base=crate::symbol_paper::ring_owner(host,level,pos,state)?;
        return Some((layout(owner)?,base))
    }
    let l=layout(id)?;
    let mut at=pos;
    if l.kind==Kind::Cartouche && state.split(['[',',',']']).any(|p|p=="half=upper"){
        at = blocks::other_half(state, pos)?;
        if host.block_state_string(level.block_state(host,at)?)?.split('[').next()!=Some(id){return None}
    }
    Some((l,at))
}
fn layout(id:&str)->Option<&'static Layout>{LAYOUTS.iter().find(|l|l.id==id)}

pub(super) fn open(host:&mut dyn ServerHost,uuid:u128,hand:Hand,pos:[i32;3],state:&str)->Option<InteractionResult>{
    let player=host.player(uuid)?;
    let level=player.level(host)?;
    let (l,at)=resolve(host,level,pos,state)?;
    let data=host.block_entity(level,at)?.data(host)?;
    let selected=i32::try_from(player.selected_slot(host)?).ok()?;
    let tool=slot(host,uuid,if hand==Hand::Off{-106}else{selected})?;
    let inventory:[Option<ItemStack>;36]=std::array::from_fn(|i|slot(host,uuid,i as i32));
    let papers=std::array::from_fn(|i|inventory[i].clone().filter(|s|s.item().id(host)==paper::OUTPUT));
    let original=fields(&data,l.kind);
    let token=TOKEN.fetch_add(1,Ordering::Relaxed);
    let mut meta=original.clone();
    meta.insert(MARK.into(),Tag::Int(token)); meta.insert("target".into(),Tag::String(l.id.into()));
    let mut marker=ItemStack::new(tool.item(),1)?;
    marker.set_components(Compound::from([("minecraft:custom_data".into(),Tag::Compound(meta))])).ok()?;
    let mut items=vec![Some(marker)];
    items.extend(inventory);
    let window=host.open_menu(uuid,5,Text::translate(format!("block.{}",l.id.replace(':',".")),vec![]),items,MenuReplace::CloseFirst).ok()??;
    SESSIONS.lock().ok()?.insert(uuid,Session{token,window,dimension:level.dimension_id().to_string(),pos:at,
        clicked:pos,clicked_id:state.split('[').next()?.into(),id:l.id.into(),original,papers,selected,tool,hand});
    Some(InteractionResult::SuccessServer)
}

fn selected_number(data:&Compound)->i32 {
    match data.get(&paper::NUMBER_TAG.into()) {Some(Tag::Int(n))=>*n,_=>-1}
}
fn address(data:&Compound)->&[i32]{
    match data.get(&paper::ADDRESS_TAG.into()) {
        Some(Tag::IntArray(a))=>a,
        Some(Tag::Compound(dim))=>match dim.get(&paper::ADDRESS_TAG.into()){Some(Tag::IntArray(a))=>a,_=>&[]},
        _=>&[]
    }
}
fn glyph_update(data: &Compound, kind: Kind) -> Option<Compound> {
    let symbol_table = |key: &str| match data.get(&key.into()) {
        Some(Tag::String(value)) => Tag::String(value.clone()),
        _ => Tag::String("".into()),
    };
    let mut update = Compound::from([(paper::SYMBOLS_TAG.into(), symbol_table(paper::SYMBOLS_TAG))]);
    match kind {
        Kind::Symbol => {
            update.insert(paper::NUMBER_TAG.into(), Tag::Int(selected_number(data)));
            update.insert(paper::GLYPH_TAG.into(), symbol_table(paper::GLYPH_TAG));
        }
        Kind::Cartouche => {
            update.insert(paper::ADDRESS_TAG.into(), Tag::IntArray(address(data).to_vec()));
        }
        _ => return None,
    }
    Some(update)
}

#[cfg(test)]
#[test]
fn clearing_a_glyph_overwrites_the_clients_previous_value() {
    let record = Compound::from([("address_table".into(), Tag::String("sgjourney:table".into()))]);
    let cartouche = glyph_update(&record, Kind::Cartouche).unwrap();
    assert_eq!(cartouche.get(&paper::SYMBOLS_TAG.into()), Some(&Tag::String("".into())));
    assert_eq!(cartouche.get(&paper::ADDRESS_TAG.into()), Some(&Tag::IntArray(vec![])));
    assert!(!cartouche.contains_key(&"address_table".into()));
    let symbol = glyph_update(&record, Kind::Symbol).unwrap();
    assert_eq!(symbol.get(&paper::NUMBER_TAG.into()), Some(&Tag::Int(-1)));
    assert_eq!(symbol.get(&paper::GLYPH_TAG.into()), Some(&Tag::String("".into())));
}

fn read_symbol(host: &mut dyn ServerHost, uuid: u128, pos: [i32; 3]) -> Option<InteractionResult> {
    let player = host.player(uuid)?;
    if host.living(player.entity())?.hand_item(host, Hand::Main).is_some() {
        return Some(InteractionResult::Fail);
    }
    let level = player.level(host)?;
    let Some(data) = host.block_entity(level, pos).and_then(|entity| entity.data(host)) else {
        return Some(InteractionResult::SuccessServer);
    };
    let number = selected_number(&data);
    let as_string = |key: &str| match data.get(&key.into()) {
        Some(Tag::String(value)) => Some(value.to_string_lossy()),
        _ => None,
    };
    let mut say = |(translation, color): (&str, &str), value: String| {
        let mut text = Text::translate(translation, vec![]);
        text.style.color = Some(color.into());
        text.children.push(Text::literal(format!(": {value}")));
        let _ = player.tell(host, text);
    };
    say(CHAT_NUMBER, number.to_string());
    if let Some(table) = as_string(CHAT_TABLE_FIELD) {
        say(CHAT_TABLE, table.clone());
        say(CHAT_ORIGIN_TABLE, table);
    }
    let (label, field) = if number == POINT_OF_ORIGIN {
        (CHAT_ORIGIN, paper::GLYPH_TAG)
    } else {
        (CHAT_SYMBOLS, paper::SYMBOLS_TAG)
    };
    say(label, as_string(field).unwrap_or_else(|| "-".into()));
    Some(InteractionResult::SuccessServer)
}

fn has_dimension(data:&Compound)->bool{
    matches!(data.get(&paper::ADDRESS_TAG.into()),Some(Tag::Compound(_))) || data.contains_key(&"dimension".into())
}
fn delta(l:&Layout,current:&Compound,sheet:Option<&ItemStack>,mode:usize,text:&str,confirmed:bool)->Option<Compound>{
    let &(_,mut origin,mut symbols)=MODES.get(mode)?;
    let mut patch=Compound::new();
    match l.kind{
        Kind::Dhd|Kind::Gate=>if !text.is_empty(){return None},
        Kind::Symbol=>{
            if text.len()>l.limit || !text.bytes().all(|v|v.is_ascii_digit()){return None}
            let number=if text.is_empty(){-1}else{text.parse::<i32>().ok()?};
            if number>=TOTAL_SYMBOLS {return None}
            if number!=selected_number(current){patch.insert(paper::NUMBER_TAG.into(),Tag::Int(number));}
            origin=number==POINT_OF_ORIGIN; symbols=!origin;
        },
        Kind::Cartouche=>{
            if text.len()>l.limit || !text.bytes().all(|v|v.is_ascii_digit()||v==b'-'){return None}
            let numbers=text.split('-').filter(|v|!v.is_empty()).map(str::parse::<i32>).collect::<Result<Vec<_>,_>>().ok()?;
            if numbers.len()>MAX_ADDRESS_LENGTH as usize || numbers.iter().enumerate().any(|(i,&n)|n<=POINT_OF_ORIGIN || n>=TOTAL_SYMBOLS || numbers[..i].contains(&n)){return None}
            if numbers!=address(current){
                if has_dimension(current)&&!confirmed{return None}
                patch.insert(paper::ADDRESS_TAG.into(),Tag::IntArray(numbers));
            }
            origin=false; symbols=true;
        }
    }
    let tags=sheet.and_then(ItemStack::components).map(|p|p.as_nbt());
    let origin_tag=if l.kind==Kind::Symbol{paper::GLYPH_TAG}else{paper::ORIGIN_TAG};
    for (enabled,input,output) in [(origin,paper::ORIGIN,origin_tag),(symbols,paper::SYMBOLS,paper::SYMBOLS_TAG)] {
        if enabled {
            if let Some(tag@Tag::String(_))=tags.and_then(|t|t.get(&input.into())) {
                if current.get(&output.into())!=Some(tag){patch.insert(output.into(),tag.clone());}
            }
        }
    }
    (!patch.is_empty()).then_some(patch)
}

struct Update;
impl IPayloadHandler for Update {
    fn handle(&self,body:PayloadBytes,ctx:&mut dyn IPayloadContext)->Result<(),PayloadHandleError>{
        let b=&body.0;
        if b.len()>=7 && b.len()<=40 {
            if let (Ok(player),Ok(text))=(ctx.player(),std::str::from_utf8(&b[7..])){
                if let Ok(host)=ctx.server_host(){let _=apply(host,player.uuid(),i32::from_be_bytes(b[..4].try_into().unwrap()),b[4],b[5],b[6]==1,text);}
            }
        }
        Ok(())
    }
}
fn apply(host:&mut dyn ServerHost,uuid:u128,token:i32,slot_id:u8,mode:u8,confirm:bool,text:&str)->Option<()>{
    let s=SESSIONS.lock().ok()?.get(&uuid)?.clone();
    if token!=s.token || host.menu(uuid,s.window).is_none(){return None}
    let player=host.player(uuid)?; let level=player.level(host)?;
    if level.dimension_id()!=s.dimension || player.selected_slot(host)? as i32!=s.selected{return None}
    let tool=slot(host,uuid,if s.hand==Hand::Off{-106}else{s.selected})?;
    if !s.tool.is_stackable_with(&tool){return None}
    let state=host.block_state_string(level.block_state(host,s.clicked)?)?;
    if state.split('[').next()!=Some(&s.clicked_id){return None}
    let (l,at)=resolve(host,level,s.clicked,&state)?;
    if at!=s.pos||l.id!=s.id{return None}
    let p=player.entity().position(host)?;
    let distance=(0..3).map(|i|(p[i]-f64::from(s.clicked[i])-0.5).powi(2)).sum::<f64>();
    if distance > if l.kind==Kind::Gate {256.}else{64.}{return None}
    let (_,tier,custom)=graver::GRAVERS.iter().find(|(id,_,_)|*id==tool.item().id(host))?;
    let key=host.block_key(&s.clicked_id)?;
    if !graver::allowed(tier,*custom,|t|host.block_in_tag(key,t)==Some(true)){return None}
    let sheet=if slot_id==255 {None}else{
        let held=slot(host,uuid,i32::from(slot_id))?;
        let original=s.papers.get(slot_id as usize)?.as_ref()?;
        if !original.is_stackable_with(&held){return None}
        Some(held)
    };
    let be=host.block_entity(level,at)?;
    let current=fields(&be.data(host)?,l.kind);
    if current!=s.original{return None}
    let patch=delta(l,&current,sheet.as_ref(),mode as usize,text,confirm)?;
    let living=host.living(player.entity())?;
    let creative=player.game_mode(host)?==GameMode::Creative;
    let _:()=host.transaction(|host,_|{
        if !matches!(be.merge_data(host,patch),Ok(true)){return Err(())}
        if l.kind == Kind::Cartouche {
            crate::cartouche_addresses::sync_display(host, level, at);
        }
        Ok(())
    }).ok()?;
    let _=living.swing(host,s.hand,true);
    if !creative{
        let slot=if s.hand==Hand::Off{EquipmentSlot::OffHand}else{EquipmentSlot::MainHand};
        let _=living.hurt_and_break(host,slot,graver::WEAR);
    }
    let [volume,spread,base]=graver::SOUND_PARAMS;
    if let Some(pitch)=level.with_random(host,|r|r.next_float()*spread+base){
        let _=level.play_sound(host,graver::SOUND,at.map(|v|f64::from(v)+0.5),SoundSource::Blocks,volume,pitch);
    }
    host.close_menu(uuid); Some(())
}

pub(crate) fn closed(e:&MenuClosedEvent){
    if let Ok(mut table)=SESSIONS.lock(){if table.get(&e.uuid).is_some_and(|s|s.window==e.window){table.remove(&e.uuid);}}
}
pub(crate) fn clear(){SESSIONS.lock().unwrap().clear();}
fn snapshot(host:&dyn ClientHost)->Option<(MenuRef,i32,&'static Layout,Compound)>{
    let menu=host.local_player()?.container_menu(host)?;
    let marker=menu.slot(host,0)??;
    let Tag::Compound(data)=marker.components()?.as_nbt().get(&"minecraft:custom_data".into())? else{return None};
    let Tag::Int(token)=data.get(&MARK.into())? else{return None};
    let Tag::String(id)=data.get(&"target".into())? else{return None};
    Some((menu,*token,layout(&id.to_string_lossy())?,data.clone()))
}

