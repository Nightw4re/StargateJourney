//! Native menu transport for the default page of the Goa'uld ring panel.
#[path="ring_panel_physical.rs"] pub(crate) mod physical;
use std::collections::BTreeMap;
use std::sync::{Arc, Mutex, OnceLock};
#[path = "ring_panel_click.rs"]
mod click;
const CLICK_PACKET: &str = "sgjourney:ring_panel_press";
use mod_api::{
    BlockEntityPart, BlockEntityTicksEvent, BlockEntityTickEvent, BlockEntityTickReply, BlockPart, ClientHost, Compound, Host, InteractionResult, LevelRef,
    BlockEntityRef, HostTransaction, ItemStack, IPayloadContext, IPayloadHandler, PayloadBytes, PayloadHandleError, PayloadId, ToClient, MenuContainer, MenuPart, MenuSlotRulesEvent, ModContainer, Registrar, Screen, ScreenClickEvent, ScreenDrawEvent, ScreenEvent,
    ScreenTooltipEvent, ServerHost, SoundSource, Tag, Text, UseItemOnEvent, UseWithoutItemEvent,
};

#[path = "ring_panel_generated.rs"]
mod layout;
use layout as ui;
#[path = "ring_panel_power.rs"]
mod power;
#[path = "ring_network_page.rs"]
mod network;
#[path = "ring_tooltips.rs"]
mod tooltips;
use network::{Action, display};

type Pos = [i32; 3];
const WORDS: usize = 8;
const WINDOW: &str = "sgjourney:goauld_ring_panel";
const PROTECTED_VIEW: &[u8] = b"protected";
struct Session {
    level: LevelRef,
    pos: Pos,
    buttons: [Option<Action>; ui::COUNT],
    sent: Vec<i32>,
    generation: i32,
    revision: i32,
    window: i32,
}
static SESSIONS: Mutex<BTreeMap<u128, Session>> = Mutex::new(BTreeMap::new());

// Custom block menus on the pinned launcher do not expose a MenuRef during
// every guest turn. Track their actual close event and deliver changed view
// data to the viewer who opened this block.
#[derive(mod_api::PayloadCodec)]
struct PanelView {
    revision: i32,
    dimension: String,
    x: i32,
    y: i32,
    z: i32,
    values: Vec<i32>,
}
static CHANNEL: OnceLock<ToClient<PanelView>> = OnceLock::new();
static VIEW: Mutex<Option<PanelView>> = Mutex::new(None);

fn receive_view(view: PanelView, context: &mut dyn IPayloadContext) -> Result<(),String> {
    let host = context.client_host().map_err(|err| format!("{err:?}"))?;
    if host.dimension() == view.dimension
        && view.values.len() >= 2 + ui::COUNT * WORDS {
        *VIEW.lock().unwrap() = Some(view);
    }
    Ok(())
}

pub(crate) fn closed(uuid: u128) {
    SESSIONS.lock().unwrap().remove(&uuid);
}

static TICKS: Mutex<Vec<(LevelRef, Pos)>> = Mutex::new(Vec::new());
struct Press {
    uuid: u128,
    level: LevelRef,
    panel: Pos,
    index: usize,
    generation: i32,
    action: Action,
}
static PRESSES: Mutex<Vec<Press>> = Mutex::new(Vec::new());

struct Rendered {
    dimension: String, pos: Pos, revision: i32, active: [i32;ui::COUNT],
}
static CLIENT_BUTTONS: Mutex<Option<Rendered>> = Mutex::new(None);
static PENDING_CLICK: Mutex<Option<(String,Pos,i32,u8)>> = Mutex::new(None);

pub(crate) fn client_tick(host: &mut dyn ClientHost) {
    let requested = PENDING_CLICK.lock().unwrap().take();
    if let Some((dimension,pos,revision,index)) = requested
        && host.dimension() == dimension && host.screen_pos() == Some(pos)
    {
        let _ = host.send_payload_to_server(&PayloadId(CLICK_PACKET.into()),PayloadBytes(click::encode(revision,index)));
    }
    if host.screen_pos().is_none() {
        *CLIENT_BUTTONS.lock().unwrap() = None;
    }
}

pub(crate) fn clear() {
    physical::clear();
    network::clear();
    *VIEW.lock().unwrap() = None;
    *CLIENT_BUTTONS.lock().unwrap() = None;
    *PENDING_CLICK.lock().unwrap() = None;
    TICKS.lock().unwrap().clear();
    PRESSES.lock().unwrap().clear();
    SESSIONS.lock().unwrap().clear();
}

pub(crate) fn changed(host: &dyn mod_api::LevelHost, event: &mod_api::BlockChangedEvent) {
    let Some(old) = host.state_block(event.old) else {return};
    if host.state_block(event.new) != Some(old)
        && crate::transport_rings_generated::CONTROLLERS.iter().any(|&(block,_)| block == old)
    {
        crate::ring_route::panel_removed(event.dimension.key().id(), [event.pos.x,event.pos.y,event.pos.z]);
    }
}

pub(crate) fn tick_post(host: &mut dyn ServerHost, level: LevelRef) {
    physical::clear();
    let panels = {
        let mut tasks = TICKS.lock().unwrap();
        let (ready, waiting) = std::mem::take(&mut *tasks).into_iter().partition::<Vec<_>,_>(|(world,_)| *world==level);
        *tasks = waiting;
        ready
    };
    for (_, pos) in panels {
        let Some(data) = panel_data(host, level, pos) else {continue};
        crate::ring_route::load_structure_slots(host, level, pos, ui::COUNT as u32);
        if level.game_time(host).is_some_and(|tick| (tick + i64::from(pos[0]) + i64::from(pos[2])).rem_euclid(20) == 0) {
            let _ = crate::ring_route::linked_platform(host,level,pos);
        }
        if panel_energy(&data) < ui::CAPACITY * ui::RESERVE[0] / ui::RESERVE[1] {
            crate::ring_route::charge_cell_at(host, level, pos, ui::CAPACITY, ui::RECEIVE, ui::COUNT as u32);
        } else {
            power::output(host, level, pos, &data);
        }
        refresh_open(host, level, pos);
    }
    let presses = {
        let mut tasks = PRESSES.lock().unwrap();
        let (ready, waiting) = std::mem::take(&mut *tasks).into_iter().partition::<Vec<_>,_>(|p| p.level==level);
        *tasks = waiting;
        ready
    };
    for press in presses {
        let Some(player) = host.player(press.uuid) else {continue};
        if player.level(host) != Some(level) {continue}
        let Some(data) = panel_data(host, level, press.panel) else {continue};
        let Some(entity) = host.block_entity(level, press.panel) else {continue};
        if panel_energy(&data) < ui::COST {
            announce(host,level,press.panel,ui::POWER_RADIUS,Text::translate(ui::POWER_MESSAGE,vec![]));
            continue
        }
        let (_, buttons) = display(host, level, press.panel, &data, entity);
        if buttons.get(press.index).copied().flatten() != Some(press.action) { continue }
        if !SESSIONS.lock().unwrap().get(&press.uuid)
            .is_some_and(|s| s.level == level && s.pos == press.panel && s.generation == press.generation) { continue }
        if press.action.closes() { host.close_menu(press.uuid); }
        let at = press.panel.map(|n| f64::from(n) + 0.5);
        let _ = level.play_sound(host, ui::SOUND, at, SoundSource::Blocks, ui::VOLUME, ui::PITCH);
        if let Err(message) = press.action.run(host, level, press.panel, press.uuid) {
            failure(host,level,press.panel,message);
        }

    }
}

#[derive(Clone, Copy)]
pub(super) struct Panel;
struct OpenPanel;

pub(super) fn register(r: &mut dyn Registrar, block: &str, entity: &str) {
    let channel = r.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:ring_panel_view".into()), receive_view,
    );
    let _ = CHANNEL.set(channel);
    r.payload_handlers().registrar("1").play_to_server(PayloadId(CLICK_PACKET.into()),Arc::new(PanelClick));
    let key = r.block_key(block);
    let kind = r.block_entity_type(entity).blocks(&[block]).build();
    r.block_entity_capability(&mod_api::ENERGY, &kind, |_, side| {
        Some(Box::new(power::PanelEnergy { side }))
    });
    r.block_entity_capability(&crate::pda::READING, &kind, |_, side| {
        Some(Box::new(power::PanelEnergy { side }))
    });
    r.block_entity_capability(&crate::milky_way::power::LONG_ENERGY, &kind, |_, side| {
        Some(Box::new(power::PanelEnergy { side }))
    });
    crate::protected_explosions::inventory::register(r,&kind,block,ui::COUNT as u32);
    r.block_container(&key, ModContainer {
        slots: ui::SLOTS.len(), menu: Some(block.to_owned()), ..Default::default()
    });
    r.menu_part(block, SlotRules);
    physical::register(r, block);
    r.block_part(key, OpenPanel);
    if let Err(err) = r.block_entity_part(&kind, Panel) {
        eprintln!("[StargateJourney] ring panel registration failed: {err:?}");
    }
}

fn panel_energy(data: &Compound) -> i64 {
    match data.get(&"energy".into()) {
        Some(Tag::Long(n)) => *n,
        Some(Tag::Int(n)) => i64::from(*n),
        _ => 0,
    }
}

struct SlotRules;

#[mod_api::horizon_part]
impl MenuPart for SlotRules {
    fn menu_slot_rules(&self, host: &dyn Host, event: &mut MenuSlotRulesEvent<'_>) {
        if event.container != MenuContainer::Main || event.slot >= ui::SLOTS.len() { return }
        let id = event.stack.item().id(host);
        event.max_stack = event.max_stack.min(1);
        event.may_place &= if event.slot == ui::COUNT {
            id == crate::energy::POWER_CELL_ITEM
        } else {
            crate::ring_route::CRYSTALS.contains(&id.as_str())
        };
    }
}

fn crystal_modes(host: &dyn Host, entity: BlockEntityRef, data: &Compound) -> [i32; ui::COUNT] {
    power::crystals(host, entity, data).map(|item| {
        ui::MODES.iter().find(|(key, _)| Some(*key) == item.as_deref()).map_or(ui::DEFAULT, |&(_,v)| v)
    })
}

pub(crate) fn frequencies(host: &dyn Host, level: LevelRef, pos: Pos) -> std::collections::BTreeSet<i32> {
    let Some(entity) = host.block_entity_identity(level,pos) else { return Default::default() };
    let Some(data) = entity.data(host) else { return Default::default() };
    power::crystal_stacks(host,entity,&data).iter().flatten().filter_map(power::frequency).collect()
}

fn panel_data(host: &dyn Host, level: LevelRef, pos: Pos) -> Option<Compound> {
    host.block_entity_identity(level, pos)?.data(host)
}

fn words(value: i32) -> [i32; 2] {
    [i32::from(value as i16), value >> 16]
}
fn number(pair: &[i32]) -> i32 {
    i32::from(pair[0] as u16) | (pair[1] << 16)
}

// The pinned launcher builds a container packet by appending the player inventory
// after the mod holder's *stored* slots, not after its declared capacity. Reloading
// Java NBT can discard trailing empty slots and all menu data on the native holder.
fn normalize_storage(host: &mut dyn ServerHost, entity: BlockEntityRef) -> Result<(),()> {
    let last = ui::COUNT as u32;
    if entity.item_slot(host,last).map_err(|_| ())?.is_some() { return Ok(()) }
    let seed = ItemStack::from_nbt(host, &Compound::from([("id".into(),Tag::String("minecraft:paper".into()))])).ok_or(())?;
    host.transaction(|host, tx| {
        if !matches!(entity.set_item_slot(host,tx,last,Some(seed)), Ok(true)) ||
           !matches!(entity.set_item_slot(host,tx,last,None), Ok(true)) { return Err(()) }
        Ok(())
    })
}

fn near_panel(host:&dyn ServerHost,player:mod_api::PlayerRef,pos:Pos) -> bool {
    player.entity().eye_position(host).is_some_and(|at| {
        at.into_iter().zip(pos).map(|(n,b)|(n-f64::from(b)-0.5).powi(2)).sum::<f64>() <= 64.
    })
}

fn refresh_open(host: &mut dyn ServerHost, level: LevelRef, pos: Pos) {
    let mut sessions = SESSIONS.lock().unwrap();
    sessions.retain(|uuid,_| host.player(*uuid).is_some());
    if !sessions.values().any(|s| s.level == level && s.pos == pos) { return }
    let Some(entity) = host.block_entity(level,pos) else { return };
    let Some(data) = entity.data(host) else { return };
    let (sync, buttons) = display(host,level,pos,&data,entity);
    if entity.data_slots(host).as_ref() != Some(&sync) {
        if normalize_storage(host,entity).is_err() { return }
        let _ = entity.set_data_slots(host,sync.clone());
    }
    let mut sync = sync;
    tooltips::append(host, level, pos, entity, &data, &mut sync);
    for (uuid, session) in sessions.iter_mut().filter(|(_,s)| s.level == level && s.pos == pos) {
        if session.buttons != buttons {
            session.buttons = buttons;
            session.revision = click::revision();
            session.sent.clear();
        }
        if sync != session.sent {
            let Some(player) = host.player(*uuid) else {continue};
            let [x,y,z] = pos;
            let view = PanelView { revision: session.revision, dimension: level.dimension_id().to_owned(), x,y,z, values: sync.clone() };
            if CHANNEL.get().is_some_and(|channel| channel.send(host,player,&view).is_ok()) {
                session.sent.clone_from(&sync);
            }
        }
    }
}

pub(crate) fn announce(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,radius:f64,text:Text) {
    let min = pos.map(|n|f64::from(n)-radius);
    let max = pos.map(|n|f64::from(n)+1.+radius);
    for entity in level.entities_in(host,min,max).unwrap_or_default() {
        if let Some(player) = entity.uuid(host).and_then(|id|host.player(id)) {
            let _ = player.action_bar(host,text.clone());
        }
    }
}

pub(crate) const DELIVERED: &str = "Transporter feedback was delivered";

pub(crate) fn announce_route(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,text:Text) {
    announce(host,level,pos,ui::FEEDBACK_RADIUS,text)
}

pub(crate) fn failure(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,reason:&str) {
    if reason == DELIVERED {return}
    let key = if reason == "Transport rings are busy" { Some(ui::BUSY_MESSAGE) }
        else {reason.starts_with("message.sgjourney.").then_some(reason)};
    let text = key.map_or_else(||Text::literal(reason), |id|Text::translate(id,vec![]));
    announce(host,level,pos,ui::FEEDBACK_RADIUS,text);
}

fn open(host: &mut dyn ServerHost, uuid: u128, pos: Pos) -> Option<InteractionResult> {
    let player = host.player(uuid)?;
    let level = player.level(host)?;
    let entity = host.block_entity(level, pos)?;
    let data = panel_data(host, level, pos)?;
    let protected = matches!(data.get(&ui::PROTECTED_TAG.into()), Some(Tag::Byte(n)) if *n != 0)
        && player.permission_level(host).is_none_or(|n| n < crate::protected_explosions::required_at(host,level,pos,ui::PERMISSION));
    crate::ring_route::migrate_slots(host, entity, &data, ui::COUNT as u32).ok()?;
    let entity = host.block_entity(level,pos)?;
    normalize_storage(host,entity).ok()?;
    let data = entity.data(host)?;
    let (sync,buttons) = display(host,level,pos,&data,entity);
    entity.set_data_slots(host, sync).ok()?;
    let window = if protected {
        // Blockless slots are never backed by the actual equipment handler.
        let key = host.menu_keys().into_iter().find(|key| key.id(host) == WINDOW)?;
        player.open_mod_menu(host,key,Text::translate(ui::TITLE,vec![]),PROTECTED_VIEW.to_vec(),Some(pos),mod_api::MenuReplace::CloseFirst).ok()??
    } else {
        if !player.open_menu(host,entity).ok()? {return None}
        player.container_menu(host)?.container_id(host)?
    };
    let mut sessions = SESSIONS.lock().unwrap_or_else(|e| e.into_inner());
    sessions.retain(|player, _| host.player(*player).is_some());
    let revision = click::revision();
    sessions.insert(uuid, Session { level, pos, buttons, sent: Vec::new(), revision, generation: revision, window });
    Some(InteractionResult::SuccessServer)
}

#[mod_api::horizon_part]
impl BlockPart for OpenPanel {
    fn state_for_placement(&self,host:&dyn mod_api::LevelHost,e:&mut mod_api::StateForPlacementEvent<'_>)->Option<Option<mod_api::BlockState>> {
        physical::placement(host,e)
    }
    fn on_destroyed_by_player(&self,host:&mut dyn ServerHost,e:&mut mod_api::OnDestroyedByPlayerEvent<'_>)->Option<bool> {
        physical::harvest(host,e)
    }
    fn use_item_on(&self, host: &mut dyn ServerHost, e: &mut UseItemOnEvent<'_>) -> Option<InteractionResult> {
        Some(open(host, e.click.player, e.click.pos).unwrap_or(InteractionResult::Fail))
    }
    fn use_without_item(&self, host: &mut dyn ServerHost, e: &mut UseWithoutItemEvent<'_>) -> Option<InteractionResult> {
        Some(open(host, e.click.player, e.click.pos).unwrap_or(InteractionResult::Fail))
    }
}

fn hit([x, y, w, h]: [f32; 4], [mx, my]: [f32; 2]) -> bool {
    mx >= x && mx < x + w && my >= y && my < y + h
}
fn button_words(data: &[i32], i: usize) -> Option<&[i32]> {
    let start = 2 + i * WORDS;
    data.get(start..start + WORDS)
}
fn has_power(data: &[i32]) -> bool {
    data.get(0..2).is_some_and(|v| i64::from(number(v)) >= ui::COST)
}

#[mod_api::horizon_part]
impl BlockPart for Panel {}
#[mod_api::horizon_part]
impl BlockEntityPart for Panel {
    fn block_entity_ticks(&self, _: &dyn Host, event: &mut BlockEntityTicksEvent<'_>) {
        event.ticks = true;
    }
    fn block_entity_tick(&self, host: &mut dyn ServerHost, event: &mut BlockEntityTickEvent<'_>) {
        *event.reply = BlockEntityTickReply::Unchanged;
        if let Some(level) = host.level(host.dimension()) {
            TICKS.lock().unwrap().push((level, event.pos));
        }
    }
    fn screen(&self, _: &dyn Host, _: &mut ScreenEvent<'_>) -> Option<Screen> {
        Some(Screen {
            width: ui::SIZE[0], height: ui::SIZE[1],
            inventory_x: ui::INVENTORY[0], inventory_y: ui::INVENTORY[1],
            slots: ui::SLOTS.into_iter().map(Some).collect(), own_background: true, ..Default::default()
        })
    }
    fn screen_draw(&self, host: &dyn ClientHost, event: &mut ScreenDrawEvent<'_>) {
        let view = VIEW.lock().unwrap();
        let matching = view.as_ref().filter(|v| host.dimension() == v.dimension && host.screen_pos() == Some([v.x,v.y,v.z]));
        let data = matching.map_or(event.data, |v| v.values.as_slice());
        let [left, top] = event.origin;
        let [w, h] = ui::SIZE;
        event.draw.sprite(ui::GUI, [0., 0., w, h], [left, top, w, h], None);
        let [mx, my] = host.cursor();
        let cursor = [mx - left, my - top];
        let mut active = [0; ui::COUNT];
        for (i, &rect) in ui::BUTTONS.iter().enumerate() {
            let [x, y, w, h] = rect;
            let button = button_words(data, i);
            let mode = button.map_or(ui::DEFAULT, |v| v[1]);
            let action = button.map_or(0, |v| v[0]);
            let enabled = matching.is_some() && has_power(data) && action > 0;
            active[i] = if enabled { action } else { 0 };
            let frame = if !enabled { ui::FRAMES[0] } else if hit(rect, cursor) { ui::FRAMES[1] } else { ui::FRAMES[2] };
            event.draw.sprite(ui::WIDGETS, [w * mode as f32, h * frame, w, h], [left+x,top+y,w,h], None);
        }
        *CLIENT_BUTTONS.lock().unwrap() = matching.map(|v| Rendered {dimension:v.dimension.clone(),pos:[v.x,v.y,v.z],revision:v.revision,active});
        if host.screen_extra_data().as_deref() == Some(PROTECTED_VIEW) {
            for &[x,y] in ui::HINTS {
                event.draw.sprite(ui::GUI,[ui::CROSS[0],ui::CROSS[1],16.,16.],[left+x,top+y,16.,16.],None);
            }
        } else if let Some(menu) = host.local_player().and_then(|p| p.container_menu(host)) {
            for (slot, &[x,y,u,v]) in ui::SLOT_HINTS.iter().enumerate() {
                if matches!(menu.slot(host,slot),Some(None)) {
                    event.draw.sprite(ui::GUI,[u,v,16.,16.],[left+x,top+y,16.,16.],None);
                }
            }
        }
        let [x, y, w, h, u, v] = ui::GAUGE;
        if let Some(value) = data.get(..2) {
            let fill = (h * number(value) as f32 / ui::CAPACITY.max(1) as f32).clamp(0., h).floor();
            if fill > 0. {
                event.draw.sprite(ui::GUI,[u,v+h-fill,w,fill],[left+x,top+y+h-fill,w,fill],None);
            }
        }
    }
    fn screen_tooltip(&self, host: &dyn ClientHost, e: &mut ScreenTooltipEvent<'_>) {

        let view = VIEW.lock().unwrap();
        let words = view.as_ref().filter(|v| host.dimension() == v.dimension && host.screen_pos() == Some([v.x,v.y,v.z]))
            .map_or(e.data, |v| v.values.as_slice());
        if tooltips::show(host, e.at, words, &mut e.lines) { return }
        let Some(i) = ui::BUTTONS.iter().position(|r| hit(*r, e.at)) else {return};
        let Some(data) = button_words(words, i) else {return};
        if let Some(line) = network::tooltip(host, data, has_power(words)) {
            e.lines.push(line);
        } else if data[0] == network::DESTINATION && has_power(words) {
            e.lines.push(format!("[{} {} {}]", number(&data[2..4]), number(&data[4..6]), number(&data[6..8])));
        } else if data[1] == ui::DEFAULT {
            let key = if !has_power(words) {ui::NO_POWER} else {ui::EMPTY};
            if let Ok(message) = host.text_string(&Text::translate(key, vec![])) {e.lines.push(message)}
        }
    }
    fn screen_click(&self, host: &dyn ClientHost, e: &mut ScreenClickEvent<'_>) -> Option<i32> {
        if e.right {return None}
        let index = ui::BUTTONS.iter().position(|r| hit(*r, e.at))?;
        let pos = host.screen_pos()?;
        let state = CLIENT_BUTTONS.lock().unwrap();
        let view = state.as_ref().filter(|v| v.pos == pos && v.dimension == host.dimension())?;
        if view.active[index] > 0 {
            *PENDING_CLICK.lock().unwrap() = Some((view.dimension.clone(),pos,view.revision,index as u8));
        }
        None
    }
}

struct PanelClick;
impl IPayloadHandler for PanelClick {
    fn handle(&self, body: PayloadBytes, ctx: &mut dyn IPayloadContext) -> Result<(),PayloadHandleError> {
        let Ok(player) = ctx.player() else {return Ok(())};
        let uuid = player.uuid();
        let Ok(host) = ctx.server_host() else {return Ok(())};
        let Some(level) = host.player(uuid).and_then(|p| p.level(host)) else {return Ok(())};
        let mut sessions = SESSIONS.lock().unwrap();
        let Some(s) = sessions.get_mut(&uuid).filter(|s|s.level == level) else {return Ok(())};
        let Some(player) = host.player(uuid) else {return Ok(())};
        if player.container_menu(host).and_then(|m|m.container_id(host)) != Some(s.window) {return Ok(())}
        if !near_panel(host,player,s.pos) {return Ok(())}
        if let Some((index,action)) = click::consume(&mut s.revision,&body.0,&s.buttons) {
            s.sent.clear();
            PRESSES.lock().unwrap().push(Press { uuid,level,panel:s.pos,index,generation:s.generation,action });
        }
        Ok(())
    }
}
