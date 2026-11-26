use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex, atomic::{AtomicI32, Ordering}};

use mod_api::{
    Compound, Flow, Hand, Host, HostSide, HostTransaction, InteractionResult, ItemStack, LevelRef,
    MenuClickedEvent, MenuClosedEvent, MenuReplace, RightClickBlockEvent, ServerHost, SoundSource,
    Tag, Text,
};

use crate::address::{Address, AddressKind, POINT_OF_ORIGIN};
use crate::connection_rules::ConnectionRules;
use crate::crystal_effect_rules::CrystalEffectRules;
use crate::dhd_crystals;
#[path = "dhd_memory.rs"]
mod history;
#[path="dial_search.rs"] mod discovery;
#[path="incoming_gate_reset.rs"] mod incoming_reset;
#[path="gate_address_filters.rs"] mod address_filters;
#[path="connection_recovery.rs"] mod recovery;
#[path="gate_connection_identity.rs"] mod connection_identity;
#[path="java_import_progress.rs"] mod java_progress;
#[path="forwarding_candidates.rs"] mod forwarding_candidates;
pub(crate) use history::policy as gate_policy;
pub(crate) use gate_policy::load as load_config;
#[path="universe_keypad.rs"] pub(crate) mod universe_keypad;
#[path = "dhd_power.rs"]
mod power;
use crate::dhd_rules::DhdRules;
use crate::dhd_ui_generated::{
    DHD_ENTER_PITCH, DHD_ENTER_VOLUME, DHD_PRESS_PITCH, DHD_PRESS_VOLUME, DHD_THEMES,
    MAX_SYMBOL_BUTTONS, Theme,
};
use crate::dial_animation::{self, DialAnimation};
use crate::gate_loading;
use crate::gate_registry::{self, GateLocation, GateRegistry};
use crate::generated_gate_links;
use crate::milky_way::{self, Pos};
use crate::milky_way_generated::{DHD_LINK_DISTANCE, DHD_SYMBOL_COUNT, GATE_TIMES_OPENED_TAG, KAWOOSH_DURATION};
use crate::universe;
use crate::wormhole::{self, Route, Travel};
use crate::wormhole_rules::WormholeRules;

const ROWS: u8 = 6;
const PREPARATION_TIMEOUT: i64 = 400;
pub(super) const CLEAR_SLOT: usize = 45;
pub(super) const STATUS_SLOT: usize = 49;
pub(super) const CENTER_SLOT: usize = 53;
const _: () = {
    assert!(MAX_SYMBOL_BUTTONS <= CLEAR_SLOT);
    assert!(POINT_OF_ORIGIN == 0);
};

#[derive(Clone)]
struct Connection {
    uuid: Option<String>,
    // The listening gates follow the sender in the original receiver order.
    endpoints: Vec<GateLocation>,
    symbols: [Vec<i32>; 2],
    // Regional dialing animates the entered code but still targets the gate's unique address.
    receiver_addresses: Vec<Address>,
    java_received: BTreeMap<usize, Vec<i32>>,
    java_preparing: Option<java_progress::Preparation>,
    started_at: i64,
    ready_at: i64,
    handheld: Option<bool>,
    pending_receivers: BTreeSet<usize>,
    held_by: Option<gate_loading::LeaseId>,
    controller: Option<Pos>,
    originator: Option<u128>,
    last_traveler: Option<i64>,
    price: power::Price,
    remote_draw: Option<power::RemoteDraw>,
}

impl Connection {
    fn animation_symbols(&self, endpoint: usize) -> &[i32] {
        // Older saves used the outbound code for the animation on both ends.
        self.java_received.get(&endpoint).map_or(self.symbols[0].as_slice(), Vec::as_slice)
    }

    fn encoded(&self, endpoint:usize)->&[i32]{
        if let Some(saved) = self.java_received.get(&endpoint) { return saved; }
        &self.symbols[usize::from(endpoint != 0)]
    }
    fn endpoint(&self, dimension: &str, pos: Pos) -> Option<usize> {
        self.endpoints.iter().position(|end| end.dimension == dimension && end.pos == pos)
    }

    fn same_ends(&self, other: &Self) -> bool {
        self.endpoints == other.endpoints && self.started_at == other.started_at
    }

    fn local_kawoosh_endpoints(&self, dimension: &str, now: i64) -> impl Iterator<Item = Pos> {
        let forming = !ConnectionRules::is_established(now, self.ready_at);
        self.endpoints.iter().enumerate().filter_map(move |(index, end)| {
            (forming && end.dimension == dimension && !self.pending_receivers.contains(&index))
                .then_some(end.pos)
        })
    }
}

#[derive(Default)]
struct ConnectionState {
    recovery: recovery::Recovery,
    active: Vec<Connection>,
    closing: BTreeMap<(String, Pos), bool>,
    releases: BTreeMap<gate_loading::LeaseId, (Vec<(String, Pos)>, i64)>,
}

#[derive(Clone, Default)]
pub(crate) struct Connections(Arc<Mutex<ConnectionState>>);

impl Connections {
    pub(crate) fn debug_rows(&self) -> Vec<String> {
        let Ok(state) = self.0.lock() else { return vec!["Native connection index unavailable".into()] };
        state.active.iter().map(|link| {
            let ends: Vec<_> = link.endpoints.iter().map(|end|format!("{} {:?}",end.dimension,end.pos)).collect();
            let targets: Vec<_> = link.receiver_addresses.iter().map(ToString::to_string).collect();
            let uuid = link.uuid.as_deref().unwrap_or("legacy connection without archived UUID");
            format!("-[{uuid}] {} receivers={} started_tick={} ready_tick={}", ends.join(" -> "), targets.join(", "), link.started_at,link.ready_at)
        }).collect()
    }

    pub(crate) fn interface_times(&self, dimension:&str, pos:Pos, now:i64)->[i32;2]{
        let Ok(state)=self.0.lock() else{return [-1,-1]};
        let Some(link)=state.active.iter().find(|link|link.endpoint(dimension,pos).is_some()) else{return [0,0]};
        let elapsed=|started:i64|now.saturating_sub(started).clamp(0,i64::from(i32::MAX)) as i32;
        [elapsed(link.ready_at),link.last_traveler.map_or(0,elapsed)]
    }

    fn at(&self, dimension: &str, pos: Pos) -> Option<Connection> {
        self.0.lock().ok()?.active.iter()
            .find(|link| link.endpoint(dimension, pos).is_some())
            .cloned()
    }

    pub(crate) fn transmission_target(&self, dimension: &str, pos: Pos) -> Option<(String, Pos)> {
        let link = self.at(dimension, pos)?;
        let index = link.endpoint(dimension, pos)?;
        if link.pending_receivers.contains(&index) { return None; }
        let target = crate::transceiver::shield_target(index, link.endpoints.len())?;
        let end = &link.endpoints[target];
        Some((end.dimension.clone(), end.pos))
    }

    pub(crate) fn transmission_targets(&self, dimension: &str, pos: Pos) -> Vec<(String, Pos)> {
        let Some(link) = self.at(dimension, pos) else { return Vec::new() };
        let Some(index) = link.endpoint(dimension, pos) else { return Vec::new() };
        if link.pending_receivers.contains(&index) { return Vec::new(); }
        crate::transceiver::radio_targets(index, link.endpoints.len())
            .filter(|i| !link.pending_receivers.contains(i))
            .map(|i| (link.endpoints[i].dimension.clone(), link.endpoints[i].pos))
            .collect()
    }

    pub(crate) fn contains(&self, dimension: &str, pos: Pos) -> bool {
        self.0.lock().is_ok_and(|state| {
            state.recovery.reserves(dimension,pos) || state.active.iter().any(|link| link.endpoint(dimension, pos).is_some())
                || state.closing.contains_key(&(dimension.to_owned(), pos))
        })
    }

    fn close(&self, host: &mut dyn ServerHost, level: LevelRef, link: &Connection) {
        self.close_with_feedback(host,level,link,None)
    }
    fn close_with_feedback(&self,host:&mut dyn ServerHost,level:LevelRef,link:&Connection,reason:Option<i32>){
        let started = level.game_time(host);
        let show_horizon = started.is_some_and(|tick| ConnectionRules::is_established(tick, link.ready_at));
        if let Ok(mut state) = self.0.lock() {
            let Some(index) = state.active.iter().position(|current| current.same_ends(link)) else { return };
            let current = state.active.remove(index);
            for (index, end) in current.endpoints.into_iter().enumerate() {
                if !current.pending_receivers.contains(&index) {
                    state.closing.insert((end.dimension, end.pos), show_horizon);
                }
            }
            if let Some(player) = current.held_by {
                let ends = link.endpoints.iter().map(|end| (end.dimension.clone(), end.pos)).collect();
                state.releases.insert(player, (ends, started.unwrap_or(0).saturating_add(PREPARATION_TIMEOUT)));
            }
        }
        if let Some(code)=reason {
            for GateLocation { dimension, pos } in &link.endpoints {
                if host.level(dimension).and_then(|world|host.block_entity(world,*pos)).is_some(){
                    crate::pda::feedback::remember(dimension,*pos,code,vec![]);
                }
            }
        }
        self.finish_closing(host, level, started);
    }

    fn detach_receiver(&self, host: &mut dyn ServerHost, level: LevelRef, link: &Connection, index: usize) {
        let Some(endpoint) = link.endpoints.get(index).cloned() else { return };
        let Ok(mut state) = self.0.lock() else { return };
        let Some(current) = state.active.iter_mut().find(|current| current.same_ends(link)) else { return };
        match wormhole::call_forwarding::detach(&mut current.endpoints, index) {
            wormhole::call_forwarding::Detach::Missing => return,
            wormhole::call_forwarding::Detach::Terminate => {
                drop(state);
                self.close(host, level, link);
            }
            wormhole::call_forwarding::Detach::Remaining => {
                current.receiver_addresses.remove(index - 1);
                current.java_received = std::mem::take(&mut current.java_received).into_iter()
                    .filter(|(endpoint, _)| *endpoint != index)
                    .map(|(endpoint, symbols)| (endpoint - usize::from(endpoint > index), symbols))
                    .collect();
                let was_pending = current.pending_receivers.contains(&index);
                current.pending_receivers = current.pending_receivers.iter()
                    .filter(|&&pending| pending != index)
                    .map(|&pending| pending - usize::from(pending > index)).collect();
                current.remote_draw = current.remote_draw.and_then(|draw| draw.after_receiver_detaches(index));
                let lease = if current.pending_receivers.is_empty() && !crate::milky_way_generated::FORCE_CONNECTED_CHUNKS {
                    current.held_by.take()
                } else { None };
                let remaining_lease = current.held_by;
                drop(state);

                // Only clear the known local receiver; a replacement gate cannot have
                // the original address and activation token at the same position.
                let now = level.game_time(host);
                if !was_pending && level.dimension_id() == endpoint.dimension
                    && gate_registry::has_address(host, level, endpoint.pos, &link.receiver_addresses[index - 1])
                    && host.block_entity(level, endpoint.pos).and_then(|entity| entity.data(host))
                        .and_then(|data| DialAnimation::from_nbt(&data))
                        .is_some_and(|animation| animation.started_at() == link.started_at && !animation.outgoing())
                {
                    close_endpoint(host, level, endpoint.pos, now, now.is_some_and(|tick|
                        ConnectionRules::is_established(tick, link.ready_at)));
                }
                if let Some(lease) = lease {
                    gate_loading::release(host, lease);
                } else if let Some(lease) = remaining_lease {
                    gate_loading::release_receiver(host, lease, level, &endpoint.dimension, endpoint.pos);
                }
            }
        }
    }

    fn set_remote_draw(&self, link: &Connection, value: Option<power::RemoteDraw>) -> bool {
        let Ok(mut state) = self.0.lock() else { return false };
        let Some(current) = state.active.iter_mut().find(|current| current.same_ends(link)) else { return false };
        if current.remote_draw != link.remote_draw { return false }
        current.remote_draw = value;
        true
    }

    fn finish_closing(&self, host: &mut dyn ServerHost, level: LevelRef, started: Option<i64>) {
        let Ok(mut state) = self.0.lock() else { return };
        let mut closing = Vec::new();
        state.closing.retain(|(dimension, pos), show_horizon| {
            if dimension != level.dimension_id() || !level.is_loaded(host, *pos) {
                return true;
            }
            closing.push((*pos, *show_horizon));
            false
        });
        drop(state);
        for (pos, show_horizon) in closing {
            if !close_endpoint(host, level, pos, started, show_horizon)
                && let Ok(mut state) = self.0.lock()
            {
                state.closing.insert((level.dimension_id().to_owned(), pos), show_horizon);
            }
        }
        if let Ok(mut state) = self.0.lock() {
            let done: Vec<_> = state.releases.iter().filter(|(_, (ends, deadline))|
                ends.iter().all(|end| !state.closing.contains_key(end)) || started.is_some_and(|n| n >= *deadline)
            ).map(|(&player, _)| player).collect();
            for player in &done { state.releases.remove(player); }
            drop(state);
            for player in done { gate_loading::release(host, player); }
        }
    }
}

fn close_endpoint(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, started: Option<i64>, show_horizon: bool) -> bool {
    if !milky_way::connected(host, level, pos) {
        return true;
    }
    let closed: Result<(), ()> = host.transaction(|host, _| {
        let entity = host.block_entity(level, pos).ok_or(())?;
        entity.merge_data(host, dial_animation::disconnect_tag(started, show_horizon)).map_err(|_| ())?;
        milky_way::set_connected(host, level, pos, false).ok_or(())
    });
    // Disconnect even if the animation cannot be written.
    closed.is_ok() || milky_way::set_connected(host, level, pos, false).is_some()
}

fn set_animation(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, animation: DialAnimation) -> Result<(), ()> {
    let entity = host.block_entity(level, pos).ok_or(())?;
    let data = entity.data(host).ok_or(())?;
    let times_opened = match data.get(&GATE_TIMES_OPENED_TAG.into()) {
        Some(Tag::Int(count)) => *count,
        Some(Tag::Short(count)) => i32::from(*count),
        Some(Tag::Byte(count)) => i32::from(*count),
        _ => 0,
    };
    let mut update = animation.to_nbt();
    update.insert(GATE_TIMES_OPENED_TAG.into(), Tag::Int(ConnectionRules::count_gate_opening(times_opened)));
    if !matches!(entity.merge_data(host, update), Ok(true)) {
        return Err(());
    }
    Ok(())
}

enum OpenFailure {
    Message(&'static str),
    Power(i64),
}

impl From<&'static str> for OpenFailure {
    fn from(message: &'static str) -> Self { Self::Message(message) }
}

#[derive(Debug)]
struct DialFailure {
    message: &'static str,
    feedback: Option<i32>,
    search: Option<String>,
}

impl From<&'static str> for DialFailure {
    fn from(message: &'static str) -> Self { Self { message, feedback: None, search: None } }
}

impl DialFailure {
    fn recorded(message: &'static str, feedback: i32) -> Self { Self { message, feedback: Some(feedback), search: None } }
}

fn restriction(endpoint: gate_registry::RestrictedEndpoint) -> DialFailure {
    match endpoint {
        gate_registry::RestrictedEndpoint::Source => DialFailure::recorded("DHD: the sending gate restricts this connection.", history::SELF_RESTRICTED),
        gate_registry::RestrictedEndpoint::Target => DialFailure::recorded("DHD: the destination gate restricts this connection.", history::TARGET_RESTRICTED),
    }
}

fn gate_pair_failure(same_gate: bool, target_connected: bool) -> Option<DialFailure> {
    match ConnectionRules::gate_pair_status(same_gate, target_connected) {
        ConnectionRules::CAN_CONNECT => None,
        ConnectionRules::SELF_DIAL => Some(DialFailure::recorded(
            "DHD: enter the other gate's address.", history::SELF_DIAL)),
        ConnectionRules::TARGET_BUSY => Some(DialFailure::recorded(
            "DHD: the destination gate is busy.", history::ALREADY_CONNECTED)),
        _ => unreachable!("unknown generated gate pair status"),
    }
}

type GateTarget = (GateLocation, Address);

fn regional_destinations(
    source_dimension: &str,
    address: &Address,
    dimensions: impl IntoIterator<Item = String>,
    mut gates_in_dimension: impl FnMut(&str) -> Option<Vec<(Pos, Address)>>,
    primary_address: impl FnOnce(&str) -> Option<Address>,
    preference: impl Fn(&Address) -> gate_registry::Preference,
    mut check: impl FnMut(&GateLocation, &Address) -> Result<(), DialFailure>,
) -> Result<(GateTarget, Vec<GateTarget>), DialFailure> {
    let source = universe::route_dimension(source_dimension)
        .ok_or("DHD: the sending dimension has no built-in address region.")?;
    let kind = address.kind();
    let target = match universe::address_route(kind) {
        Some(universe::AddressRoute::Galactic) => universe::find_route(&source, address.symbols(), false),
        Some(universe::AddressRoute::Extragalactic) => universe::find_route(&source, address.symbols(), true),
        _ => None,
    }.ok_or_else(||DialFailure::recorded("DHD: no saved address region matches the entered address.", history::INVALID_ADDRESS))?;
    if source.id == target.id {
        return Err(DialFailure::recorded("DHD: this address dials your own region. Enter the destination gate's 9-chevron address.", history::SAME_REGION));
    }

    let mut candidates = Vec::new();
    let primary = primary_address(&target.id);
    for dimension in dimensions {
        if universe::route_dimension(&dimension).is_none_or(|region| region.id != target.id) {
            continue;
        }
        let gates = gates_in_dimension(&dimension)
            .ok_or("DHD: the saved gate registry is unavailable.")?;
        for (pos, gate_address) in gates {
            let location = GateLocation { dimension: dimension.clone(), pos };
            let rank = preference(&gate_address);
            candidates.push((primary.as_ref() == Some(&gate_address), rank, location, gate_address));
        }
    }
    let settings = universe::settings();
    candidates.sort_by(|(a_primary, a, _, a_address), (b_primary, b, _, b_address)| {
        b_primary.cmp(a_primary).then_with(|| a.compare(b, settings))
            .then_with(|| b_address.symbols().cmp(a_address.symbols()))
    });
    if ConnectionRules::searches_regional_structures(false, !candidates.is_empty()) {
        return Err(DialFailure { search: Some(target.id), ..DialFailure::from("DHD: no registered gate is known in the destination region.") });
    }
    let interstellar = source.shares_galaxy(&target);
    if !ConnectionRules::allows_eight_chevron_dial(
        settings.allow_interstellar_8_chevron_addresses,
        kind == AddressKind::EightChevron,
        interstellar,
    ) {
        return Err(DialFailure::recorded("DHD: eight-chevron addresses are disabled between regions of the same galaxy.", history::INVALID_EIGHT));
    }
    // The saved index may omit an ungenerated gate. Java reports NO_STARGATES only after a structure search.
    let mut last_feedback = DialFailure::from("DHD: no registered gate is known in the destination region.");
    let mut ordered = candidates.into_iter().map(|(_, _, location, address)| (location, address));
    // Try later gates against their live state only after the chosen destination rejects the dial.
    while let Some((location, address)) = ordered.next() {
        match check(&location, &address) {
            Ok(()) => return Ok(((location, address), ordered.collect())),
            Err(reason) if reason.feedback.is_none_or(|code| history::SKIPPABLE_FEEDBACK.contains(&code)) => {
                last_feedback = reason;
            }
            Err(reason) => return Err(reason),
        }
    }
    Err(last_feedback)
}

#[derive(Clone)]
struct Session {
    engraving:[Option<String>;2],
    window: i32,
    dimension: String,
    dhd: Pos,
    source: Option<Pos>,
    link_range: i32,
    theme: &'static Theme,
    connected: bool,
    symbols: Vec<i32>,
}

struct KeypadClick {
    player: u128,
    window: i32,
    slot: usize,
}

#[derive(Clone,PartialEq,Eq,PartialOrd,Ord)]
enum PendingKey { Player(u128), Gate(String,Pos) }
impl PendingKey {
    fn new(player:Option<u128>,dimension:&str,gate:Pos)->Self{
        player.map_or_else(||Self::Gate(dimension.to_owned(),gate),Self::Player)
    }
    fn player(&self)->Option<u128>{match self{Self::Player(uuid)=>Some(*uuid),Self::Gate(..)=>None}}
}

struct DialRequest {
    handheld: Option<bool>,
    source_dimension: String,
    source: Pos,
    source_address: Address,
    dhd: Option<Pos>,
    dialed: Address,
    destination: GateLocation,
    destination_address: Address,
    fallbacks: Vec<GateTarget>,
    forwarding: Option<forwarding_candidates::Search>,
}

impl DialRequest {
    fn advance_regional_candidate(&mut self) -> bool {
        if !matches!(self.dialed.kind(), AddressKind::SevenChevron | AddressKind::EightChevron) {return false}
        let Some(i) = self.fallbacks.iter().position(|(_, id)| id != &self.destination_address) else {return false};
        let (next, id) = self.fallbacks.remove(i);
        self.fallbacks.retain(|(_, candidate)| candidate != &self.destination_address && candidate != &id);
        self.destination = next;
        self.destination_address = id;
        self.forwarding = None;
        true
    }
}

struct PendingDial {
    lease: gate_loading::LeaseId,
    request: DialRequest,
    expires_at: i64,
}

#[derive(Default)]
pub(crate) struct Dialling {
    pub(crate) crystal_viewers:dhd_crystals::timers::Viewers,
    server_tick: AtomicI32,
    searches: discovery::Coordinator,
    pending_open: Mutex<BTreeMap<u128, (String, Pos, bool)>>,
    pending_clicks: Mutex<BTreeMap<String, Vec<KeypadClick>>>,
    pending_dials: Mutex<BTreeMap<PendingKey, PendingDial>>,
    sessions: Mutex<BTreeMap<u128, Session>>,
    entries: Mutex<BTreeMap<(String, Pos), Vec<i32>>>,
    pub(crate) connections: Connections,
    pub(crate) registry: GateRegistry,
    pub(crate) travel: Travel,
}

impl Dialling {
    pub(crate) fn observe_server_tick(&self, tick: mod_api::TickId) {
        // Java's MinecraftServer.getTickCount wraps as a signed int.
        self.server_tick.store(tick.get() as i32, Ordering::Relaxed);
    }

    pub(crate) fn pda_address(&self,dimension:&str,pos:Pos,fallback:&[i32])->Option<Address>{
        if let Some(link)=self.connections.at(dimension,pos) && let Some(index)=link.endpoint(dimension,pos){
            return Address::from_symbols(link.encoded(index)).ok()
        }
        if !fallback.is_empty(){return Address::from_symbols(fallback).ok()}
        let entries=self.entries.lock().ok()?;
        Address::from_symbols(entries.get(&(dimension.into(),pos)).map(Vec::as_slice).unwrap_or(fallback)).ok()
    }
    pub(crate) fn interface_address(&self, level:&str, pos:Pos, encoded:Option<&[i32]>)->(Option<bool>,usize,i32){
        if let Some(link)=self.connections.at(level,pos) && let Some(i)=link.endpoint(level,pos){
            let address = link.encoded(i);
            return (Some(i==0),address.len(),if i==0{address.last().copied().unwrap_or(0)}else{0});
        }
        let entries=self.entries.lock().ok();
        let entered=encoded.or_else(||entries.as_ref().and_then(|e|e.get(&(level.to_owned(),pos))).map(Vec::as_slice)).unwrap_or(&[]);
        (None,entered.len(),entered.last().copied().unwrap_or(0))
    }
    pub(super) fn list_gates(&self, host: &mut dyn ServerHost, dimension: &str) {
        let Some(gates) = self.registry.list(dimension) else {
            let _ = host.commands().feedback(Text::literal("Stargate Journey: the saved gate registry is unavailable."));
            return;
        };
        let _ = host.commands().feedback(Text::literal(format!(
            "Stargate Journey: {} registered gate(s) in {dimension}.",
            gates.len(),
        )));
        let level = host.level(dimension);
        let now = level.and_then(|level| level.game_time(host));
        for (position, address) in &gates {
            let [x, y, z] = *position;
            let family = self.registry.preference(address).family;
            let state = match self.connections.at(dimension, *position) {
                Some(link) if now.is_some_and(|tick| ConnectionRules::is_established(tick, link.ready_at)) => "connected",
                Some(_) => "opening",
                None if !milky_way::supports_portal(&family) => "registered; wormhole unavailable for this family",
                None if !level.is_some_and(|level| milky_way::complete(host, level, *position)) => "unavailable",
                None => "idle",
            };
            use crate::commands_generated::{GATE_ADDRESS_COLOR, GATE_ADDRESS_HOVER, GATE_COPY};
            use mod_api::text::{TextClick, TextHover};
            let digits = address.to_string();
            let mut entry = Text::literal(digits.clone());
            entry.style.color = Some(GATE_ADDRESS_COLOR.to_owned());
            if GATE_COPY {
                entry.style.click = Some(TextClick::CopyToClipboard(digits));
                entry.style.hover = Some(TextHover::Text(Box::new(Text::translate(GATE_ADDRESS_HOVER, vec![]))));
            }
            let mut row = Text::literal("");
            row.children.push(entry);
            row.children.push(Text::literal(format!("  {family} at {x}, {y}, {z}  [{state}]")));
            let _ = host.commands().feedback(row);
        }
    }

    pub(crate) fn right_click(
        &self,
        host: HostSide<'_>,
        event: &mut RightClickBlockEvent<'_>,
    ) -> Flow {
        let HostSide::Server(host) = host else { return Flow::Continue };
        let click = &event.click;
        if click.hand != Hand::Main || click.stack.is_some() {
            return Flow::Continue;
        }
        let Some(level) = host.level(host.dimension()) else { return Flow::Continue };
        let Some(block) = block_at(host, level, click.pos) else { return Flow::Continue };
        if milky_way::supports_portal(&block) {
            if milky_way::complete(host, level, click.pos) {
                let message = self.registry.address(level.dimension_id(), click.pos).map_or_else(
                    || "Stargate Journey: this gate does not have a registered address yet.".to_owned(),
                    |address| format!("{block}: {address}"),
                );
                tell(host, click.player, message);
                *event.cancellation_result = InteractionResult::Consume;
                return Flow::Cancel;
            }
            return Flow::Continue;
        }
        if let Some(profile) = universe::gate_profile(&block) {
            if milky_way::families::integrity(host,level,click.pos,&block) != Some(true) { return Flow::Continue; }
            self.registry.observe_family(host,level,click.pos);
            if let Some(address) = self.registry.address(level.dimension_id(),click.pos) {
                tell(host,click.player,format!("{}: {address} (default network {}). Wormhole unavailable for this family.",profile.block,profile.network));
                *event.cancellation_result=InteractionResult::Consume;
                return Flow::Cancel;
            }
            return Flow::Continue;
        }
        if !DHD_THEMES.iter().any(|theme| theme.block == block) {
            return Flow::Continue;
        }
        let sneaking = host.player(click.player)
            .and_then(|player| player.entity().is_shift_key_down(host))
            .unwrap_or(false);
        let crystals = DhdRules::requests_crystal_menu(click.hit.face == [0, 1, 0], sneaking);
        if let Ok(mut pending) = self.pending_open.lock() {
            // The click temporarily swaps in the player. Open the menu after
            // Horizon restores them to the online guest list.
            pending.insert(click.player, (host.dimension().to_owned(), click.pos, crystals));
        }
        *event.cancellation_result = InteractionResult::Consume;
        Flow::Cancel
    }

    fn open_pending(&self, host: &mut dyn ServerHost, level: LevelRef) {
        let Ok(mut pending) = self.pending_open.lock() else { return };
        let requests: Vec<_> = pending
            .extract_if(.., |_, (dimension, _, _)| dimension == level.dimension_id())
            .collect();
        drop(pending);
        for (player, (dimension, pos, crystals)) in requests {
            self.open_panel(host, level, player, dimension, pos, crystals);
        }
    }

    fn open_panel(
        &self, host: &mut dyn ServerHost, level: LevelRef, player: u128, dimension: String, pos: Pos,
        crystals: bool,
    ) {
        let Some(block) = block_at(host, level, pos) else { return };
        let Some(theme) = DHD_THEMES.iter().find(|theme| theme.block == block) else { return };
        let mut session = Session {
            engraving:[None,None],
            window: 0,
            dimension,
            dhd: pos,
            source: None,
            link_range: DHD_LINK_DISTANCE,
            theme,
            connected: false,
            symbols: Vec::new(),
        };
        if valid_session(host, player, &session).is_none() {
            return;
        }
        if crystals {
            if host.block_entity(level, pos).is_none() {
                tell(host, player, "DHD: re-place this DHD to initialize its crystal drawer.");
            } else {
                dhd_crystals::open(host, level, player, pos, self);
            }
            return;
        }
        session.link_range = dhd_crystals::effects(host, level, pos, DHD_LINK_DISTANCE).range;
        session.source = self.registry.dhd_energy_link(host,level,pos,session.link_range);
        self.read_entry(host,&mut session);
        let items = menu_items(host, &session, &self.registry);
        match host.open_menu(player, ROWS, Text::literal(theme.title), items, MenuReplace::CloseFirst) {
            Ok(Some(window)) => {
                session.window = window;
                if let Ok(mut sessions) = self.sessions.lock() {
                    sessions.insert(player, session);
                }
            }
            _ => tell(host, player, "DHD: Horizon could not open the keypad."),
        }
    }

    fn read_entry(&self, host:&dyn ServerHost, session: &mut Session) {
        session.engraving=host.level(&session.dimension)
            .and_then(|level|host.block_entity(level,session.dhd))
            .and_then(|be|be.data(host))
            .map_or([None,None],|data|saved_glyphs(&data));
        if let Some(pos) = session.source
            && let Some(link) = self.connections.at(&session.dimension, pos)
            && let Some(index) = link.endpoint(&session.dimension, pos)
        {
            session.connected = true;
            session.symbols = link.encoded(index).to_vec();
            return;
        }
        if let Some(symbols)=universe_keypad::read(host,session){session.symbols=symbols;session.connected=false;return}
        if let Some(symbols)=milky_way::manual::read_entry(host,session.dimension.as_str(),session.source){
            session.symbols=symbols;session.connected=false;return;
        }
        session.symbols = session.source.and_then(|pos| {
            self.entries.lock().ok()?.get(&(session.dimension.clone(), pos)).cloned()
        }).unwrap_or_default();
        session.connected = false;
    }

    fn store_entry(&self, host:&mut dyn ServerHost,level:LevelRef,session: &Session) {
        milky_way::manual::store_entry(host,level,session.source,&session.symbols);
        let Some(pos) = session.source else { return };
        if let Ok(mut entries) = self.entries.lock() {
            let key = (session.dimension.clone(), pos);
            if session.symbols.is_empty() {
                entries.remove(&key);
            } else {
                entries.insert(key, session.symbols.clone());
            }
        }
    }

    pub(crate) fn refresh_keypads(&self, host: &mut dyn ServerHost, dimension: &str) {
        let sessions: Vec<_> = self.sessions.lock().map(|sessions| {
            sessions.iter().filter(|(_, session)| session.dimension == dimension)
                .map(|(&player, session)| (player, session.clone())).collect()
        }).unwrap_or_default();
        for (player, mut updated) in sessions {
            let original = updated.clone();
            self.read_entry(host,&mut updated);
            if original.connected == updated.connected && original.symbols == updated.symbols && original.engraving == updated.engraving {
                continue;
            }
            let items = menu_items(host, &updated, &self.registry);
            if host.menu_set_items(player, updated.window, items).is_ok()
                && let Ok(mut sessions) = self.sessions.lock()
                && let Some(session) = sessions.get_mut(&player)
                && session.window == updated.window
            {
                *session = updated;
            }
        }
    }

    pub(crate) fn clicked(&self, event: &MenuClickedEvent) {
        if event.mode != 0 || event.button != 0 {
            return;
        }
        let Ok(slot) = usize::try_from(event.slot) else { return };
        let Some(session) = self.sessions.lock().ok()
            .and_then(|sessions| sessions.get(&event.uuid).cloned()) else { return };
        if session.window != event.window || slot > CENTER_SLOT {
            return;
        }
        // Native menu events can arrive while the player's level is parked.
        if let Ok(mut pending) = self.pending_clicks.lock() {
            pending.entry(session.dimension).or_default().push(KeypadClick {
                player: event.uuid,
                window: event.window,
                slot,
            });
        }
    }

    fn take_clicks(&self, dimension: &str) -> Vec<KeypadClick> {
        self.pending_clicks.lock().ok().and_then(|mut pending| pending.remove(dimension)).unwrap_or_default()
    }

    fn apply_click(&self, host: &mut dyn ServerHost, level: LevelRef, click: KeypadClick) {
        let KeypadClick { player, window, slot } = click;
        let Some(mut session) = self.sessions.lock().ok()
            .and_then(|sessions| sessions.get(&player).cloned()) else { return };
        if session.window != window || session.dimension != level.dimension_id() || host.menu(player, window).is_none() {
            return;
        }
        if valid_session(host, player, &session).is_none() {
            self.remove_session(player, window);
            host.close_menu(player);
            return;
        }
        let button = match slot {
            CENTER_SLOT => -1,
            CLEAR_SLOT => {
                universe_keypad::erase(host,level,&session);
                session.symbols.clear();
                self.store_entry(host,level,&session);
                self.refresh_keypads(host, &session.dimension);
                return;
            }
            symbol if symbol < session.theme.regions.len() => symbol as i32,
            _ => return,
        };
        self.read_entry(host,&mut session);
        let center = DhdRules::is_center_button(button);
        let theme = session.theme;
        let Some(cost) = crate::naquadah_generators::dhd_button_cost(theme.block) else { return };
        match power::charge_button(host, level, session.dhd, crate::naquadah_generators::DHD_ENERGY_KEY, cost) {
            Ok(true) => {}
            Ok(false) => {
                let mut message = Text::translate(power::DHD_NO_ENERGY, vec![]);
                message.style.color = Some("dark_red".into());
                tell_text(host, player, message);
                return;
            }
            Err(()) => {
                tell(host, player, "DHD: the power buffer is unavailable.");
                return;
            }
        }
        let (sound, volume, pitch) = if center {
            (theme.enter_sound, DHD_ENTER_VOLUME, DHD_ENTER_PITCH)
        } else {
            (theme.press_sound, DHD_PRESS_VOLUME, DHD_PRESS_PITCH)
        };
        let at = session.dhd.map(|coordinate| f64::from(coordinate) + 0.5);
        let _ = level.play_sound(host, sound, at, SoundSource::Blocks, volume, pitch);
        if universe_keypad::click(self,host,level,player,&session,button){return}
        if center {
            self.engage(host, level, player, &session);
            session.symbols.clear();
            self.store_entry(host,level,&session);
            self.remove_session(player, window);
            host.close_menu(player);
            self.refresh_keypads(host, &session.dimension);
            return;
        }
        let Some(source) = session.source.filter(|&pos| dhd_source_ready(host, level, pos)) else {
            tell(host, player, "DHD: no assembled gate is linked.");
            return;
        };
        let can_grow = Address::from_symbols(&session.symbols).is_ok_and(|address| address.can_grow());
        if let Some(link) = self.connections.at(&session.dimension, source) {
            if DhdRules::disconnects_on_symbol(button, i32::from(POINT_OF_ORIGIN)) {
                self.connections.close_with_feedback(host,level,&link,Some(crate::pda::CONNECTION_ENDED_BY_DISCONNECT));
                session.symbols.clear();
                tell(host, player, "DHD: wormhole closed.");
            } else {
                crate::pda::feedback::remember(level.dimension_id(),source,crate::pda::ENCODE_WHEN_CONNECTED,vec![]);
                tell(host, player, "DHD: the gate is already connected.");
            }
        } else if session.symbols.contains(&button) {
            crate::pda::feedback::remember(level.dimension_id(),source,crate::pda::SYMBOL_IN_ADDRESS,vec![Text::literal(button.to_string())]);
            tell(host, player, format!("DHD: duplicate symbol: {button}."));
        } else if !can_grow {
            let reason=crate::pda::feedback::overflow(session.symbols.last()==Some(&i32::from(POINT_OF_ORIGIN)));
            crate::pda::feedback::remember(level.dimension_id(),source,crate::pda::INVALID_ADDRESS,vec![reason]);
            session.symbols.clear();
            tell(host, player, "DHD: the address is complete and has been reset.");
        } else {
            let mut next = session.symbols.clone();
            next.push(button);
            match Address::from_symbols(&next) {
                Ok(_) => {session.symbols = next;crate::pda::feedback::remember(level.dimension_id(),source,crate::pda::SYMBOL_ENCODED,vec![Text::literal(button.to_string())]);},
                Err(error) => tell(host, player, format!("DHD: {error}.")),
            }
        }
        if !session.connected || !self.connections.contains(&session.dimension, source) {
            self.store_entry(host,level,&session);
        }
        if !can_grow {
            self.remove_session(player, window);
            host.close_menu(player);
        }
        self.refresh_keypads(host, &session.dimension);
    }

    fn engage(&self, host: &mut dyn ServerHost, level: LevelRef, player: u128, session: &Session) {
        if self.searches.cancel(host,player,&session.dimension,session.dhd){return}
        let pending = self.pending_dials.lock().ok().and_then(|mut dials| {
            let request = &dials.get(&PendingKey::Player(player))?.request;
            let cancel = request.source_dimension == session.dimension && request.dhd == Some(session.dhd);
            Some(if cancel { dials.remove(&PendingKey::Player(player)).map(|dial| dial.lease) } else { None })
        });
        if let Some(cancel) = pending {
            if let Some(lease) = cancel {
                gate_loading::release(host, lease);
                tell(host, player, "DHD: destination loading canceled.");
            } else {
                tell(host, player, "DHD: your previous destination is still loading.");
            }
            return;
        }
        let range = dhd_crystals::effects(host, level, session.dhd, DHD_LINK_DISTANCE).range;
        let Some(source) = session.source.filter(|&pos| {
            dhd_source_ready(host, level, pos) && within_link_range(pos, session.dhd, range)
        }) else {
            tell(host, player, format!("DHD: place an assembled gate within {range} blocks."));
            return;
        };
        if let Some(link) = self.connections.at(&session.dimension, source) {
            self.request_disconnect(host,level,source,&link,crate::pda::CONNECTION_ENDED_BY_DISCONNECT);
            return;
        }
        self.dial_from(host,level,Some(player),Some(session.dhd),source,&session.symbols);
    }

    /// Direct redstone operation shares target resolution, power, tickets and portal opening with a DHD.
    pub(crate) fn manual_engage(&self,host:&mut dyn ServerHost,level:LevelRef,source:Pos,symbols:&[i32]){
        if !milky_way::complete(host,level,source){return}
        if self.pending_dials.lock().is_ok_and(|q|q.contains_key(&PendingKey::new(None,level.dimension_id(),source))){return}
        let panel=self.registry.linked_panel(host,level,source);
        self.dial_from(host,level,None,panel,source,symbols);
    }
    fn request_disconnect(&self,host:&mut dyn ServerHost,level:LevelRef,source:Pos,link:&Connection,reason:i32)->Option<i32>{
        let index=link.endpoint(level.dimension_id(),source)?;
        if link.pending_receivers.contains(&index) {return None}
        let open_ticks=level.game_time(host)?.saturating_sub(link.ready_at);
        if let Some(code)=history::disconnect_denial(index==0,history::policy::both_ends(),open_ticks){
            crate::pda::feedback::remember(level.dimension_id(),source,code,Vec::new());
            milky_way::manual::feedback(host,level,source,code);
            if let Some(panel)=self.registry.linked_panel(host,level,source){
                crate::transporter::panel::announce(host, level, panel, history::DISCONNECT_MESSAGE_RADIUS, crate::pda::feedback::plain_message(code));
            }
            return Some(code)
        }
        self.connections.close_with_feedback(host,level,link,Some(reason));
        Some(reason)
    }

    pub(crate) fn manual_disconnect(&self,host:&mut dyn ServerHost,level:LevelRef,source:Pos,reason:i32){
        if let Some(link)=self.connections.at(level.dimension_id(),source){
            self.request_disconnect(host,level,source,&link,reason);
        }
    }

    fn dial_from(&self,host:&mut dyn ServerHost,level:LevelRef,player:Option<u128>,dhd:Option<Pos>,source:Pos,symbols:&[i32]){
        self.route(host,level,player,dhd,source,symbols,None);
    }
    pub(crate) fn auto_dial(&self,host:&mut dyn ServerHost,level:LevelRef,player:u128,source:Pos,symbols:&[i32],kawoosh:bool){
        self.route(host,level,Some(player),None,source,symbols,Some(kawoosh));
    }
    fn route(&self,host:&mut dyn ServerHost,level:LevelRef,player:Option<u128>,dhd:Option<Pos>,source:Pos,symbols:&[i32],handheld:Option<bool>){
        if self.searching(player,level,source) {tell(host,player,"DHD: destination search in progress.");return}
        self.route_after_search(host,level,player,dhd,source,symbols,handheld,None);
    }
    fn route_after_search(&self,host:&mut dyn ServerHost,level:LevelRef,player:Option<u128>,dhd:Option<Pos>,source:Pos,symbols:&[i32],handheld:Option<bool>, completed:Option<bool>){
        let Ok(address) = Address::from_symbols(symbols) else { return };
        if !address.can_be_dialed() {
            record_route(host,level,source,dhd,address.symbols(),history::INCOMPLETE_ADDRESS);
            tell(host, player, "DHD: enter a complete destination address.");
            return;
        }
        match milky_way::is_gate_obstructed(host, level, source) {
            Some(false) => {}
            Some(true) => {
                record_route(host,level,source,dhd, address.symbols(), history::SELF_OBSTRUCTED);
                tell(host, player, "DHD: the sending gate is obstructed.");
                return;
            }
            None => {
                tell(host, player, "DHD: the sending gate opening could not be checked.");
                return;
            }
        }
        if !crate::unity_growth::in_stargate_network(host, level.dimension_id()) {
            record_route(host,level,source,dhd,symbols,history::SELF_OUTSIDE_STARGATE_NETWORK);
            tell(host, player, "DHD: the sending gate is outside the Stargate network.");
            return;
        }
        let Some(source_address) = self.registry.address(level.dimension_id(), source)
            .filter(|address| gate_registry::has_address(host, level, source, address)) else {
            tell(host, player, "DHD: the sending gate has no registered address yet.");
            return;
        };
        if let Err(reason) = address_filters::outgoing(host, level, source, &address) {
            address_filters::report(host, level, source, dhd, player, &address, reason);
            return;
        }
        let ((GateLocation { dimension: target_dimension, pos: target }, target_address), fallbacks) =
            if universe::address_route(address.kind()) == Some(universe::AddressRoute::Direct) {
                let Some(target) = self.registry.by_address(&address) else {
                    record_route(host,level,source,dhd,address.symbols(),history::INVALID_ADDRESS);
                    tell(host, player, format!("DHD: no registered gate matches {address}."));
                    return;
                };
                ((target, address.clone()), Vec::new())
            } else {
                match regional_destinations(
                    level.dimension_id(), &address, self.registry.listed_dimensions(), |dimension| self.registry.list(dimension),
                    |region| universe::settings().primary_stargate.then(|| self.registry.primary_address(region)).flatten(),
                    |address| self.registry.preference(address),
                    |_, target_address| {
                        if !self.registry.preference(target_address).can_open_wormhole() {
                            return Err("DHD: this destination gate family does not support wormholes yet.".into());
                        }
                        if let Some(endpoint) = self.registry.restricted_endpoint(&source_address, target_address) {
                            return Err(restriction(endpoint));
                        }
                        Ok(())
                    },
                ) {
                    Ok(target) => target,
                    Err(failure) => {
                        if let Some(region)=failure.search {
                            match discovery::outcome(completed) {
                                discovery::Outcome::Start => self.begin_search(host,level,player,dhd,source,source_address,address,handheld,&region),
                                discovery::Outcome::NoGates => discovery::report(host,level,player,dhd,source,&address,crate::gate_preload::no_stargates()),
                                discovery::Outcome::Incomplete => tell(host,player,"DHD: Horizon could not complete the destination structure search."),
                            }
                            return
                        }
                        if let Some(code) = failure.feedback {
                            record_route(host,level,source,dhd, address.symbols(), code);
                        }
                        tell(host, player, failure.message);
                        return;
                    }
                }
            };
        if !crate::unity_growth::in_stargate_network(host, &target_dimension) {
            record_route(host,level,source,dhd,address.symbols(),history::TARGET_OUTSIDE_STARGATE_NETWORK);
            tell(host, player, "DHD: the destination gate is outside the Stargate network.");
            return;
        }
        let request = DialRequest {
            handheld,
            source_dimension: level.dimension_id().to_owned(), source, source_address,
            dhd, dialed: address,
            destination: GateLocation { dimension: target_dimension, pos: target },
            destination_address: target_address, fallbacks, forwarding: None,
        };
        let Some(now) = level.game_time(host) else { return };
        self.prepare(host, level, player, request, None, now, now.saturating_add(PREPARATION_TIMEOUT));
    }

    fn ready_destination(host: &dyn ServerHost, request: &DialRequest) -> Result<Option<LevelRef>, &'static str> {
        let GateLocation { dimension, pos } = &request.destination;
        let Some(level) = host.level(dimension) else { return Ok(None) };
        match milky_way::integrity(host, level, *pos) {
            Some(false) => Err("DHD: the registered destination gate is incomplete or missing."),
            Some(true) if gate_registry::has_address(host, level, *pos, &request.destination_address) => Ok(Some(level)),
            _ => Ok(None),
        }
    }

    fn prepare_forwarding(
        &self, host: &mut dyn ServerHost, source: LevelRef, target: LevelRef, player: Option<u128>,
        request: &mut DialRequest, held: &mut Option<gate_loading::LeaseId>, timed_out: bool,
    ) -> Result<Option<GateTarget>, ()> {
        if timed_out || !wormhole::gate_forwards(&self.registry, host, target, request.destination.pos) {
            if let Some(awaiting) = request.forwarding.as_mut().and_then(|search| search.awaiting.take())
                && let Some(lease) = *held
            {
                gate_loading::release_receiver(host, lease, source, &awaiting.dimension, awaiting.pos);
            }
            return Ok(None);
        }
        if request.forwarding.is_none() {
            request.forwarding = Some(forwarding_candidates::search(
                host, &self.registry, &GateLocation { dimension: request.source_dimension.clone(), pos: request.source },
                (target, request.destination.pos),
                history::connection_type(&request.source_dimension, &request.destination.dimension),
                self.server_tick.load(Ordering::Relaxed),
            ));
        }
        let search = request.forwarding.as_mut().ok_or(())?;
        loop {
            use forwarding_candidates::Candidate;
            let candidate = search.next(host, &self.registry, &self.connections);
            let upcoming = match &candidate {
                Candidate::None => None,
                Candidate::Load((gate, _)) | Candidate::Ready((gate, _)) => Some(gate),
            };
            if let Some(awaiting) = search.awaiting.take()
                && upcoming != Some(&awaiting)
                && let Some(lease) = *held
            {
                gate_loading::release_receiver(host, lease, source, &awaiting.dimension, awaiting.pos);
            }
            match candidate {
                Candidate::None => return Ok(None),
                Candidate::Ready(alternate) => return Ok(Some(alternate)),
                Candidate::Load((gate, _)) => {
                    if held.is_none() {
                        *held = gate_loading::hold_route(
                            host, player, source, request.source, &request.destination.dimension, request.destination.pos,
                        ).ok();
                    }
                    let loading = held.is_some_and(|lease| {
                        if let Some(level) = host.level(&gate.dimension) {
                            gate_loading::hold_ready_target(host, lease, level, gate.pos)
                        } else {
                            gate_loading::request_receiver_level(host, lease, source, &gate.dimension, gate.pos)
                        }
                    });
                    if loading {
                        search.awaiting = Some(gate);
                        return Err(());
                    }
                    if let Some(lease) = *held {
                        gate_loading::release_receiver(host, lease, source, &gate.dimension, gate.pos);
                    }
                    search.skip_current();
                }
            }
        }
    }

    fn prepare(&self, host: &mut dyn ServerHost, level: LevelRef, player: Option<u128>, mut request: DialRequest,
               mut held: Option<gate_loading::LeaseId>, now: i64, expires_at: i64) {
        let failure = loop {
            let timed_out = now >= expires_at;
            if timed_out && request.forwarding.is_none() {
                break "DHD: the destination gate did not become ready in time.";
            }
            if !crate::unity_growth::in_stargate_network(host, &request.destination.dimension) {
                break "DHD: the destination gate is outside the Stargate network.";
            }
            if !self.registry.preference(&request.destination_address).can_open_wormhole() {
                if let Some(lease) = held.take() { gate_loading::release(host, lease); }
                if request.advance_regional_candidate() { continue }
                break "DHD: this destination gate family does not support wormholes yet.";
            }
            let ready = match Self::ready_destination(host, &request) {
                Ok(ready) => ready,
                Err(message) => break message,
            };
            let denied = self.registry.restricted_endpoint(&request.source_address, &request.destination_address);
            if let Some(denied) = denied {
                if let Some(lease) = held.take() { gate_loading::release(host, lease); }
                let failure = restriction(denied);
                if let Some(code) = failure.feedback {
                    if history::SKIPPABLE_FEEDBACK.contains(&code) && request.advance_regional_candidate() {
                        continue;
                    }
                    record_route(host,level,request.source,request.dhd,request.dialed.symbols(),code);
                }
                break failure.message;
            }
            if let Some(target) = ready
                && let Err(reason) = address_filters::incoming(host, target, &request) {
                if let Some(lease) = held.take() { gate_loading::release(host, lease); }
                if matches!(reason, address_filters::Failure::Original(code) if history::SKIPPABLE_FEEDBACK.contains(&code))
                    && request.advance_regional_candidate() { continue }
                address_filters::report(host,level,request.source,request.dhd,player,&request.dialed,reason);
                return;
            }
            if ready.is_some() && history::denies_system_wide(history::connection_type(&request.source_dimension, &request.destination.dimension)) {
                if let Some(lease) = held.take() {gate_loading::release(host,lease);}
                record_route(host,level,request.source,request.dhd,request.dialed.symbols(),history::SYSTEM_WIDE_DENIED);
                let (key,color)=history::SYSTEM_WIDE_MESSAGE;
                let mut message=Text::translate(key,vec![]);
                message.style.color=Some(color.to_owned());
                tell_text(host,player,message);
                return;
            }
            if let Some(target_level) = ready {
                let target = &request.destination;
                let connected = self.connections.contains(&target.dimension, target.pos)
                    || milky_way::connected(host, target_level, target.pos);
                if let Some(failure) = gate_pair_failure(level == target_level && request.source == target.pos, connected) {
                    if let Some(code) = failure.feedback {
                        if history::SKIPPABLE_FEEDBACK.contains(&code) && request.advance_regional_candidate() {
                            if let Some(lease) = held.take() { gate_loading::release(host, lease); }
                            continue;
                        }
                        record_route(host,level,request.source,request.dhd,request.dialed.symbols(),code);
                    }
                    break failure.message;
                }
            }
            let obstructed = ready.and_then(|target| milky_way::is_gate_obstructed(host, target, request.destination.pos));
            if obstructed == Some(true) {
                if let Some(lease) = held.take() { gate_loading::release(host, lease); }
                if history::SKIPPABLE_FEEDBACK.contains(&history::TARGET_OBSTRUCTED) && request.advance_regional_candidate() {
                    continue;
                }
                record_route(host,level,request.source,request.dhd,request.dialed.symbols(),history::TARGET_OBSTRUCTED);
                break "DHD: the destination gate is obstructed.";
            }
            let complete = ready.filter(|_| obstructed == Some(false));
            let needs_chunks = crate::milky_way_generated::FORCE_CONNECTED_CHUNKS || complete.is_none() || request.source_dimension != request.destination.dimension;
            if held.is_none() && needs_chunks {
                held = match gate_loading::hold_route(host, player, level, request.source, &request.destination.dimension, request.destination.pos) {
                    Ok(id) => Some(id),
                    Err(message) => break message,
                };
            }
            if let Some(target) = complete {
                if let Some(lease) = held && !gate_loading::hold_ready_target(host, lease, target, request.destination.pos) {
                    break "DHD: Horizon could not hold the receiving gate.";
                }
                if let Ok(alternate) = self.prepare_forwarding(host, level, target, player, &mut request, &mut held, timed_out) {
                    self.open_prepared(host, level, target, player, request, held, alternate);
                    return;
                }
            } else if timed_out {
                break "DHD: the destination gate did not become ready in time.";
            }
            let Some(lease) = held else { break "DHD: destination unavailable." };
            if let Ok(mut pending) = self.pending_dials.lock() {
                pending.insert(PendingKey::new(player,level.dimension_id(),request.source), PendingDial { request, lease, expires_at });
                if now == expires_at.saturating_sub(PREPARATION_TIMEOUT) {
                    tell(host, player, "DHD: loading the destination gate...");
                }
                return;
            }
            break "DHD: destination preparation is unavailable.";
        };
        if let Some(lease) = held { gate_loading::release(host, lease); }
        tell(host, player, failure);
    }

    fn tick_preparation(&self, host: &mut dyn ServerHost, level: LevelRef, now: i64) {
        let Ok(mut pending) = self.pending_dials.lock() else { return };
        let dials: Vec<_> = pending.extract_if(.., |_, dial| dial.request.source_dimension == level.dimension_id()).collect();
        drop(pending);
        for (key, dial) in dials {
            let player=key.player();
            let request = &dial.request;
            if let Some(committed)=self.receiving(&request.source_dimension,request.source){
                // A prior request in this extracted batch may just have made this dial's sender a receiver.
                if committed{gate_loading::release(host,dial.lease);}
                else{self.pending_dials.lock().unwrap().insert(key,dial);}
                continue
            }
            let valid = player.is_none_or(|id|host.player(id).is_some())
                && milky_way::complete(host, level, request.source)
                && gate_registry::has_address(host, level, request.source, &request.source_address)
                && (player.is_none() || request.handheld.is_some() || request.dhd.is_some_and(|panel|block_at(host, level, panel).is_some_and(|block| DHD_THEMES.iter().any(|theme| theme.block == block))));
            let registered = self.registry.by_address(&request.destination_address).is_some_and(|target| {
                target.dimension == request.destination.dimension && target.pos == request.destination.pos
            });
            if valid && registered {
                self.prepare(host, level, player, dial.request, Some(dial.lease), now, dial.expires_at);
            } else {
                gate_loading::release(host, dial.lease);
                tell(host, player, if valid { "DHD: the destination is no longer registered at that gate." }
                     else { "DHD: the sending gate or its keypad is unavailable." });
            }
        }
    }

    fn open_prepared(
        &self, host: &mut dyn ServerHost, level: LevelRef, target_level: LevelRef,
        player: Option<u128>, request: DialRequest, held: Option<gate_loading::LeaseId>, alternate: Option<GateTarget>,
    ) {
        let address = request.dialed.clone();
        let dhd = request.dhd;
        let source=request.source;
        let connection_type = history::connection_type(&request.source_dimension, &request.destination.dimension);
        let price = power::Price::for_connection(connection_type);
        let auto=request.handheld.is_some();
        match self.connect_prepared(host, level, target_level, player, request, held, price, alternate) {
            Ok(()) => {
                record_route(host,level,source,dhd, address.symbols(), history::success(connection_type));
                if auto && let Some(p)=player.and_then(|id|host.player(id)) && let Some(message)=crate::auto_dialer::established(history::success(connection_type)){
                    let _=p.action_bar(host,Text::translate(message,vec![]));
                }else{tell(host, player, format!("DHD: dialling {address}."));}
            }
            Err(error) => {
                if let Some(lease) = held {
                    gate_loading::release(host, lease);
                }
                match error {
                    OpenFailure::Message(message) => tell(host, player, message),
                    OpenFailure::Power(cost) => {
                        let (feedback, translation) = power::NOT_ENOUGH_POWER;
                        record_route(host,level,source,dhd, address.symbols(), feedback);
                        let required = Text::literal(crate::energy::format_energy(cost));
                        crate::pda::feedback::remember(level.dimension_id(),source,feedback,vec![required.clone()]);
                        tell_text(host, player, Text::translate(translation, vec![required]));
                    }
                }
            }
        }
    }

    fn connect_prepared(
        &self, host: &mut dyn ServerHost, level: LevelRef, target_level: LevelRef,
        player: Option<u128>, request: DialRequest, held_by: Option<gate_loading::LeaseId>, price: power::Price,
        alternate: Option<GateTarget>,
    ) -> Result<(), OpenFailure> {
        let DialRequest { source_dimension, source, source_address, dhd, dialed, handheld,
            destination: GateLocation { dimension: target_dimension, pos: target },
            destination_address: target_address, ..
        } = request;
        if let Some(endpoint) = self.registry.restricted_endpoint(&source_address, &target_address) {
            let failure = restriction(endpoint);
            if let Some(code) = failure.feedback { record_route(host,level,source,dhd, dialed.symbols(), code); }
            return Err(failure.message.into());
        }
        if self.connections.contains(&source_dimension, source) {
            return Err("DHD: the sending gate is busy.".into());
        }
        let target_connected = self.connections.contains(&target_dimension, target)
            || milky_way::connected(host, target_level, target);
        let same_level = level == target_level;
        if let Some(failure) = gate_pair_failure(same_level && source == target, target_connected) {
            if let Some(code) = failure.feedback { record_route(host,level,source,dhd,dialed.symbols(),code); }
            return Err(failure.message.into());
        }
        match milky_way::is_gate_obstructed(host, target_level, target) {
            Some(false) => {}
            Some(true) => return Err("DHD: the destination gate is obstructed.".into()),
            None => return Err("DHD: the destination opening could not be checked.".into()),
        }
        let now = level.game_time(host).ok_or("DHD: the sending level is unavailable.")?;
        let sending = block_at(host,level,source).ok_or("DHD: the sending gate is unavailable.")?;
        let receiving = block_at(host,target_level,target).ok_or("DHD: the receiving gate is unavailable.")?;
        let delay=if handheld.is_some(){Some(milky_way::family_portal::delay(&receiving))}else{receiver_delay(&sending,&receiving)};
        let outgoing = DialAnimation::new(now, dialed.symbols(), true).with_receiver_delay(delay).with_handheld(handheld).with_locked_sender(milky_way::family_portal::stop_buffer(&sending));
        let ready_at = outgoing.ready_at();
        let close_cue=if same_level{milky_way::manual::incoming_close_sound(host,level,target)}else{None};
        let failure = "DHD: the gates could not be connected.";
        let mut endpoints = vec![
            GateLocation { dimension: source_dimension, pos: source },
            GateLocation { dimension: target_dimension, pos: target },
        ];
        let received = recovery::received_address(&endpoints[0], &endpoints[1], &dialed, &source_address)
            .unwrap_or_else(|| source_address.clone());
        let sender_wait = outgoing.kawoosh_at().saturating_sub(now);
        let incoming_delay = delay.or((sender_wait > 0).then_some(sender_wait));
        let incoming = DialAnimation::new(now, received.symbols(), false)
            .with_receiver_delay(incoming_delay).with_handheld(handheld);
        let mut receiver_addresses = vec![target_address];
        let mut pending_receivers: BTreeSet<_> = (!same_level).then_some(1).into_iter().collect();
        let mut prepared_lease = held_by;
        if let Some((other, address)) = alternate
            && let Some(world) = host.level(&other.dimension)
        {
            let reserved = if let Some(lease) = prepared_lease {
                gate_loading::hold_ready_target(host, lease, world, other.pos)
            } else {
                prepared_lease = gate_loading::hold_route(
                    host, player, level, source, &other.dimension, other.pos,
                ).ok();
                prepared_lease.is_some()
            };
            if reserved {
                pending_receivers.insert(endpoints.len());
                endpoints.push(other);
                receiver_addresses.push(address);
            }
        }
        let opened: Result<(), OpenFailure> = host.transaction(|host, _| {
            if handheld.is_some(){
                let budget=crate::auto_dialer::reserve(price.opening(),price.draw(false));
                let stored=milky_way::power::stored_at(host,level,source).ok_or(failure)?;
                let needed=budget.saturating_sub(stored).max(0);
                if needed>0{milky_way::power::receive_gate(host,level,source,needed,false).map_err(|_|failure)?;}
            }
            if power::REQUIRE_ENERGY && !power::charge_gate(host, level, source, price.opening()) {
                return Err(OpenFailure::Power(price.opening()));
            }
            set_animation(host, level, source, outgoing).map_err(|_| failure)?;
            if same_level {
                incoming_reset::set_animation(host, level, target,&receiving,incoming).map_err(|_| failure)?;
            }
            milky_way::set_connected(host, level, source, true).ok_or(failure)?;
            if same_level {
                milky_way::set_connected(host, level, target, true).ok_or(failure)?;
            }
            Ok(())
        });
        if let Err(error) = opened {
            if let Some(lease) = prepared_lease.filter(|lease| Some(*lease) != held_by) {
                gate_loading::release(host, lease);
            }
            // Block states are not in the SDK's transaction journal.
            close_endpoint(host, level, source, Some(now), false);
            if same_level { close_endpoint(host, level, target, Some(now), false); }
            return Err(error);
        }
        let waiting = !pending_receivers.is_empty();
        if let Ok(mut state) = self.connections.0.lock() {
            let received: Vec<_> = received.symbols().iter().copied().map(i32::from).collect();
            let java_received = (1..endpoints.len()).map(|index| (index, received.clone())).collect();
            state.active.push(Connection {
                uuid: Some(connection_identity::new_id()),
                endpoints,
                symbols: [
                    dialed.symbols().iter().copied().map(i32::from).collect(),
                    source_address.symbols().iter().copied().map(i32::from).collect(),
                ],
                receiver_addresses,
                java_received,
                java_preparing: None,
                started_at: now,
                ready_at, handheld,
                pending_receivers,
                held_by: prepared_lease.filter(|_| crate::milky_way_generated::FORCE_CONNECTED_CHUNKS || waiting),
                controller: dhd,
                originator: player,
                last_traveler: None,
                price,
                remote_draw: None,
            });
            drop(state);
            if same_level {self.received_at(host,level,target,close_cue);}
            if !waiting && !crate::milky_way_generated::FORCE_CONNECTED_CHUNKS && let Some(player) = prepared_lease {
                gate_loading::release(host, player);
            }
            Ok(())
        } else {
            close_endpoint(host, level, source, Some(now), false);
            if same_level {
                close_endpoint(host, level, target, Some(now), false);
            }
            if let Some(lease) = prepared_lease.filter(|lease| Some(*lease) != held_by) {
                gate_loading::release(host, lease);
            }
            Err("DHD: the connection state is unavailable.".into())
        }
    }

    fn remove_session(&self, player: u128, window: i32) {
        if let Ok(mut sessions) = self.sessions.lock() {
            if sessions.get(&player).is_some_and(|session| session.window == window) {
                sessions.remove(&player);
            }
        }
    }

    pub(crate) fn closed(&self, event: &MenuClosedEvent) {
        self.crystal_viewers.closed(event.uuid,event.window);
        self.remove_session(event.uuid, event.window);
        if let Ok(mut pending) = self.pending_clicks.lock() {
            pending.retain(|_, clicks| {
                clicks.retain(|click| click.player != event.uuid || click.window != event.window);
                !clicks.is_empty()
            });
        }
    }

    pub(crate) fn tick(&self, host: &mut dyn ServerHost, level: LevelRef) {
        if !level.in_place(host) {
            return;
        }
        let Some(now) = level.game_time(host) else { return };
        self.revive(host,level,now);
        self.connections.finish_closing(host, level, Some(now));
        milky_way::manual::inputs(self,host,level);
        self.open_pending(host, level);
        self.crystal_viewers.sync(host,level,&self.registry,&self.connections);
        for click in self.take_clicks(level.dimension_id()) {
            self.apply_click(host, level, click);
        }
        universe_keypad::tick(self,host,level);
        self.tick_searches(host,level);
        self.tick_preparation(host, level, now);
        let Ok(state) = self.connections.0.lock() else { return };
        let links = state.active.clone();
        drop(state);
        let dimension = level.dimension_id();
        let mut routes = Vec::new();
        for link in links {
            if !link.endpoints.iter().any(|end| end.dimension == dimension) {
                continue;
            }
            let Some(source) = host.level(&link.endpoints[0].dimension) else {
                self.connections.close(host, level, &link);
                continue;
            };
            let idle_close = source == level && link.last_traveler.zip(link.controller).is_some_and(|(last,panel)| {
                let effects = dhd_crystals::effects(host, source, panel, DHD_LINK_DISTANCE);
                CrystalEffectRules::should_autoclose(true, now.saturating_sub(last), effects.autoclose_ticks)
            });
            if !link.pending_receivers.is_empty() {
                let deadline = if link.handheld == Some(false) {
                    link.ready_at.saturating_add(crate::milky_way_generated::KAWOOSH_DURATION)
                } else { link.ready_at };
                if !milky_way::connected(host, source, link.endpoints[0].pos) {
                    self.connections.close(host, level, &link);
                    continue;
                }
                if let Some(index) = link.pending_receivers.iter().copied().find(|&index|
                    now > deadline || link.endpoints[index].dimension == dimension
                ) {
                    let receiver = &link.endpoints[index];
                    if now > deadline || !milky_way::complete(host, level, receiver.pos)
                        || !self.activate_receiver(host, level, &link, index)
                    {
                        self.connections.detach_receiver(host, level, &link, index);
                    }
                }
                continue;
            }
            if let Some(index) = link.endpoints.iter().enumerate().skip(1).find_map(|(index, end)| {
                let removed = end.dimension == dimension
                    && (milky_way::integrity(host, level, end.pos) == Some(false)
                        || (level.is_loaded(host, end.pos) && !milky_way::connected(host, level, end.pos)));
                removed.then_some(index)
            }) {
                self.connections.detach_receiver(host, level, &link, index);
                continue;
            }
            let mut end_reason=idle_close.then_some(crate::pda::CONNECTION_ENDED_BY_AUTOCLOSE);
            let endpoints: Option<Vec<_>> = link.endpoints.iter().map(|end| {
                let world = host.level(&end.dimension)?;
                Some((world, end.pos, wormhole::gate_forwards(&self.registry, host, world, end.pos)))
            }).collect();
            if !idle_close && let Some(endpoints) = endpoints
                && let Some(route) = Route::open_with_receivers(host, endpoints, link.ready_at)
            {
                if !ConnectionRules::is_established(now, link.ready_at) {
                    continue;
                }
                match self.connections.maintain_power(host, level, source, &link) {
                    power::Maintenance::Powered => {
                        routes.push(route);
                        continue;
                    }
                    power::Maintenance::Waiting => continue,
                    power::Maintenance::End((feedback, translation)) => {
                        end_reason=Some(feedback);
                        if level == source {
                            history::record(host, source, link.controller, &link.symbols[0], feedback);
                        }
                        tell_text(host, link.originator, Text::translate(translation, vec![]));
                    }
                }
            }
            self.connections.close_with_feedback(host,level,&link,end_reason);
        }
        let activity = self.travel.tick(host, level, now, &routes);
        if (!activity.crossed.is_empty() || !activity.nearby.is_empty())
            && let Ok(mut state) = self.connections.0.lock()
        {
            for link in &mut state.active {
                let local = || link.endpoints.iter().filter(|end| end.dimension == dimension);
                let crossed = local().any(|end| activity.crossed.contains(&end.pos));
                let nearby = local().any(|end| activity.nearby.contains(&end.pos));
                if crossed || WormholeRules::resets_activity_timer(link.last_traveler.is_some(), nearby) {
                    link.last_traveler = Some(now);
                }
            }
        }
        // A local sender may already be animating while a receiver in another dimension loads.
        let blasts = self.connections.0.lock().map(|state| {
            state.active.iter().flat_map(|link| link.local_kawoosh_endpoints(dimension, now)).collect::<Vec<_>>()
        }).unwrap_or_default();
        for pos in blasts {
            wormhole::kawoosh_blocks(host, level, pos, now);
        }
        self.refresh_keypads(host, level.dimension_id());
    }

    fn activate_receiver(&self, host: &mut dyn ServerHost, level: LevelRef, link: &Connection, index: usize) -> bool {
        let Ok(address) = Address::from_symbols(link.animation_symbols(index)) else { return false };
        let receiver = link.endpoints[index].pos;
        if milky_way::is_gate_obstructed(host, level, receiver) != Some(false)
            || !gate_registry::has_address(host, level, receiver, &link.receiver_addresses[index - 1]) {
            return false;
        }
        let Some(sending)=host.level(&link.endpoints[0].dimension).and_then(|l| block_at(host,l,link.endpoints[0].pos)) else{return false};
        let Some(receiving)=block_at(host,level,receiver)else{return false};
        let delay = if link.handheld.is_some() { Some(milky_way::family_portal::delay(&receiving)) }
            else { receiver_delay(&sending, &receiving) };
        let sender_wait = link.ready_at.saturating_sub(link.started_at).saturating_sub(KAWOOSH_DURATION);
        let delay = delay.or((sender_wait > 0 && link.java_received.contains_key(&index)).then_some(sender_wait));
        let incoming = DialAnimation::new(link.started_at, address.symbols(), false)
            .with_receiver_delay(delay).with_handheld(link.handheld);
        let close_cue=milky_way::manual::incoming_close_sound(host,level,receiver);
        let opened: Result<(), ()> = host.transaction(|host, _| {
            incoming_reset::set_animation(host,level,receiver,&receiving,incoming)?;
            milky_way::set_connected(host, level, receiver, true).ok_or(())
        });
        if opened.is_err() {
            close_endpoint(host, level, receiver, Some(link.started_at), false);
            return false;
        }
        if let Ok(mut state) = self.connections.0.lock()
            && let Some(current) = state.active.iter_mut().find(|current| current.same_ends(link))
        {
            current.pending_receivers.remove(&index);
            let owner = if crate::milky_way_generated::FORCE_CONNECTED_CHUNKS || !current.pending_receivers.is_empty() {
                None
            } else { current.held_by.take() };
            drop(state);
            if let Some(player) = owner { gate_loading::release(host, player); }
            self.received_at(host,level,receiver,close_cue);
            return true;
        }
        close_endpoint(host, level, receiver, Some(link.started_at), false);
        false
    }

    pub(crate) fn clear(&self) {
        self.crystal_viewers.clear();
        self.discard_searches();
        universe_keypad::clear_queue();
        self.server_tick.store(0, Ordering::Relaxed);
        if let Ok(mut pending) = self.pending_open.lock() {
            pending.clear();
        }
        if let Ok(mut pending) = self.pending_clicks.lock() {
            pending.clear();
        }
        if let Ok(mut pending) = self.pending_dials.lock() {
            pending.clear();
        }
        if let Ok(mut sessions) = self.sessions.lock() {
            sessions.clear();
        }
        if let Ok(mut entries) = self.entries.lock() {
            entries.clear();
        }
        if let Ok(mut state) = self.connections.0.lock() {
            *state = ConnectionState::default();
        }
        self.travel.clear();
    }
}

fn receiver_delay(source:&str,target:&str)->Option<i64> {
    (source!=milky_way::BASE || target!=milky_way::BASE).then(||milky_way::family_portal::delay(target))
}
pub(crate) fn dhd_source_ready(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> bool {
    block_at(host,level,pos).and_then(|id|universe::gate_profile(&id)).is_some_and(|family|family.dhd && milky_way::supports_portal(family.block))
        && milky_way::complete(host,level,pos)
}

fn block_at(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<String> {
    host.block_state_string(level.block_state(host, pos)?)
        .map(|state| state.split('[').next().unwrap_or(&state).to_owned())
}

pub(crate) fn distance_squared(a: Pos, b: Pos) -> i64 {
    a.into_iter().zip(b).map(|(a, b)| (i64::from(a) - i64::from(b)).pow(2)).sum()
}

pub(crate) fn within_link_range(gate: Pos, dhd: Pos, range: i32) -> bool {
    DhdRules::within_connection_range(distance_squared(gate, dhd) as f64, f64::from(range).powi(2))
}

fn nearby_gates(host: &dyn ServerHost, level: LevelRef, center: Pos, range: i32) -> Vec<Pos> {
    let [min_x, min_y, min_z] = center.map(|coordinate| coordinate - range);
    let [max_x, max_y, max_z] = center.map(|coordinate| coordinate + range + 1);
    let mut gates = Vec::new();
    let mut x = min_x;
    while x < max_x {
        // Horizon limits a query to 64 chunks. Align partitions to stay within 8 × 8.
        let next_x = max_x.min((x.div_euclid(16) + 8) * 16);
        let mut z = min_z;
        while z < max_z {
            let next_z = max_z.min((z.div_euclid(16) + 8) * 16);
            if let Some(entities) = level.block_entities(host, [x, min_y, z], [next_x, max_y, next_z]) {
                gates.extend(entities.into_iter().map(|entity| entity.pos)
                    .filter(|&pos| dhd_source_ready(host, level, pos)));
            }
            z = next_z;
        }
        x = next_x;
    }
    gates
}

fn valid_session(host: &dyn ServerHost, uuid: u128, session: &Session) -> Option<LevelRef> {
    let player = host.player(uuid)?;
    let level = player.level(host)?;
    if level.dimension_id() != session.dimension || !level.in_place(host) {
        return None;
    }
    let eye = player.entity().eye_position(host)?;
    let distance: f64 = eye.into_iter().zip(session.dhd)
        .map(|(a, b)| (a - f64::from(b) - 0.5).powi(2)).sum();
    let dhd_is_present = block_at(host, level, session.dhd).as_deref() == Some(session.theme.block);
    (distance <= 64.0 && dhd_is_present).then_some(level)
}

fn saved_glyphs(data:&Compound)->[Option<String>;2]{
    crate::dhd_ui_generated::SYMBOL_FIELDS.map(|key|match data.get(&key.into()){
        Some(Tag::String(value))=>Some(value.to_string_lossy()).filter(|s|!s.is_empty()),_=>None
    })
}
fn menu_items(host: &dyn Host, session: &Session, registry: &GateRegistry) -> Vec<Option<ItemStack>> {
    let mut items = vec![None; usize::from(ROWS) * 9];
    for (symbol, item) in items.iter_mut().enumerate().take(session.theme.regions.len()) {
        let name = if symbol == usize::from(POINT_OF_ORIGIN) {
            "0 · Point of origin".to_owned()
        } else {
            format!("Symbol {symbol}")
        };
        let model = format!("sgjourney:dhd/glyph_{symbol}");
        let component = (symbol < DHD_SYMBOL_COUNT)
            .then(|| ("minecraft:item_model", Tag::String(model.as_str().into())));
        *item = menu_item(host, "minecraft:paper", &name, &[], component);
    }
    let entered = Address::from_symbols(&session.symbols).ok()
        .filter(|address| !address.is_empty())
        .map_or_else(|| "Enter destination symbols".to_owned(), |address| format!("Entered: {address}"));
    let source = session.source.map_or_else(
        || format!("No assembled gate within {} blocks", session.link_range),
        |pos| registry.address(&session.dimension, pos).map_or_else(
            || "Local gate has no registered address yet".to_owned(),
            |address| format!("Local gate: {address}"),
        ),
    );
    let mut screen_state = Compound::from([
        ("theme".into(), Tag::String(session.theme.key.into())),
        ("dimension".into(), Tag::String(session.dimension.as_str().into())),
        ("symbols".into(), Tag::IntArray(session.symbols.clone())),
        ("connected".into(), Tag::Byte(i8::from(session.connected))),
    ]);
    for (key,id) in ["panel_origin","panel_symbols"].iter().zip(&session.engraving){
        if let Some(id)=id{screen_state.insert((*key).into(),Tag::String(id.as_str().into()));}
    }
    let custom_data = Tag::Compound(Compound::from([("sgjourney_dhd".into(), Tag::Compound(screen_state))]));
    items[STATUS_SLOT] = menu_item(host, "minecraft:paper", &entered, &[Text::literal(source)],
        Some(("minecraft:custom_data", custom_data)));
    items[CLEAR_SLOT] = menu_item(host, "minecraft:barrier", "Clear address", &[], None);
    let (item, action) = if session.connected {
        ("minecraft:redstone", "Close wormhole")
    } else {
        ("minecraft:ender_eye", "Dial destination")
    };
    items[CENTER_SLOT] = menu_item(host, item, action, &[], None);
    items
}

fn menu_item(
    host: &dyn Host, item: &str, name: &str, lore: &[Text], component: Option<(&str, Tag)>,
) -> Option<ItemStack> {
    let mut nbt = Compound::from([("id".into(), Tag::String(item.into()))]);
    if let Some((key, value)) = component {
        nbt.insert("components".into(), Tag::Compound(Compound::from([(key.into(), value)])));
    }
    let mut stack = ItemStack::from_nbt(host, &nbt)?;
    stack.set_display(host, Some(&Text::literal(name)), lore).ok()?;
    Some(stack)
}

fn record_route<T:Copy+Into<i32>>(host:&mut dyn ServerHost,level:LevelRef,source:Pos,dhd:Option<Pos>,symbols:&[T],code:i32){
    let args=if code==crate::pda::INCOMPLETE_ADDRESS{
        vec![crate::pda::feedback::incomplete(symbols.len())]
    }else if code==crate::pda::INVALID_ADDRESS{
        let dial:Vec<i32>=symbols.iter().copied().map(Into::into).collect();
        let direct=Address::from_symbols(&dial).is_ok_and(|a|a.kind()==AddressKind::NineChevron);
        vec![Text::translate(if direct{crate::pda::NO_GATE}else{crate::pda::NO_REGION},vec![])]
    }else{vec![]};
    crate::pda::feedback::remember(level.dimension_id(),source,code,args);
    milky_way::manual::feedback(host,level,source,code);
    history::record(host,level,dhd,symbols,code);
}
fn tell(host: &mut dyn ServerHost, uuid: impl Into<Option<u128>>, message: impl Into<String>) {
    tell_text(host, uuid, Text::literal(message.into()));
}

fn tell_text(host: &mut dyn ServerHost, uuid: impl Into<Option<u128>>, message: Text) {
    if let Some(player) = uuid.into().and_then(|id|host.player(id)) {
        let _ = player.tell(host, message);
    }
}

#[cfg(test)]
mod tests {
    use super::{Address, CENTER_SLOT, Connection, Dialling, KeypadClick, GateLocation, Pos};

    fn single_regional_destination(
        dimension: &str, address: &Address, gates: impl FnMut(&str) -> Option<Vec<(Pos, Address)>>,
        primary: impl FnOnce(&str) -> Option<Address>,
    ) -> Result<(GateLocation, Address), &'static str> {
        super::universe::init_test_regions();
        super::regional_destinations(dimension, address,
            super::universe::SPACE_LOCATIONS.iter().map(|location| location.id.to_owned()), gates, primary, |_| Default::default(), |_,_| Ok(())).map(|(first, _)| first).map_err(|e| e.message)
    }

    #[test]
    fn incoming_codes_use_the_senders_region_or_unique_gate_address() {
        super::universe::init_test_regions();
        let gate = |dimension: &str| GateLocation { dimension: dimension.to_owned(), pos: [0, 64, 0] };
        let source = gate("minecraft:overworld");
        let target = gate("sgjourney:abydos");
        let unique = Address::parse("8-7-6-5-4-3-2-1-0").unwrap();
        let outgoing = ["1-2-3-4-5-6-0", "1-2-3-4-5-6-7-0", "1-2-3-4-5-6-7-8-0"];
        let region = super::universe::route_dimension(&source.dimension).unwrap();
        let source_code = |galaxy| {
            let mut symbols = region.address(galaxy).unwrap();
            symbols.push(0);
            symbols
        };
        let expected = [source_code(Some("sgjourney:milky_way")), source_code(None), unique.symbols().to_vec()];
        for (entered, expected) in outgoing.into_iter().zip(expected) {
            let received = super::recovery::received_address(&source, &target, &Address::parse(entered).unwrap(), &unique).unwrap();
            assert_eq!(received.symbols(), expected.as_slice());
        }
    }

    #[test]
    fn regional_fallbacks_cannot_repeat_a_rejected_id_or_redirect_a_unique_address() {
        let id = |a: &str| Address::parse(a).unwrap();
        let location = |n| super::GateLocation {dimension: "sgjourney:abydos".to_owned(), pos: [n,64,0]};
        let first = id("1-2-3-4-5-6-7-8-0");
        let second = id("8-7-6-5-4-3-2-1-0");
        for (dialed, regional) in [(id("1-2-3-4-5-6-0"), true),
                                    (id("1-2-3-4-5-6-7-0"), true), (first.clone(), false)] {
            let mut request = super::DialRequest {
                handheld:None,
                source_dimension: "minecraft:overworld".to_owned(), source: [0,64,0],
                source_address: first.clone(), dhd: Some([1,64,0]), dialed, destination: location(1),
                destination_address: first.clone(),
                forwarding: None,
                fallbacks: vec![(location(1),first.clone()),(location(2),second.clone()),(location(2),second.clone())],
            };
            assert_eq!(request.advance_regional_candidate(), regional);
            assert_eq!(request.destination_address, if regional {second.clone()} else {first.clone()});
            assert!(!request.advance_regional_candidate());
        }
    }

    #[test]
    fn parked_keypad_clicks_wait_for_their_level_and_keep_packet_order() {
        let dialing = Dialling::default();
        let click = |slot| KeypadClick { player: 7, window: 3, slot };
        dialing.pending_clicks.lock().unwrap().insert(
            "minecraft:the_nether".to_owned(), vec![click(2), click(6), click(CENTER_SLOT)],
        );
        assert!(dialing.take_clicks("minecraft:overworld").is_empty());
        let slots: Vec<_> = dialing.take_clicks("minecraft:the_nether").into_iter()
            .map(|click| click.slot).collect();
        assert_eq!(slots, [2, 6, CENTER_SLOT]);
        assert!(dialing.take_clicks("minecraft:the_nether").is_empty());
    }

    #[test]
    fn same_coordinates_in_different_dimensions_are_separate_endpoints() {
        let pos = [12, 70, 15];
        let link = Connection {
            uuid: None,
            endpoints: vec![GateLocation { dimension: "minecraft:overworld".to_owned(), pos },
                            GateLocation { dimension: "minecraft:the_nether".to_owned(), pos }],
            symbols: [Vec::new(), Vec::new()],
            receiver_addresses: vec![Address::parse("1-2-3-4-5-6-7-8-0").unwrap()],
            java_received: std::collections::BTreeMap::new(),
            java_preparing: None,
            started_at: 20,
            ready_at: 300, handheld:None,
            pending_receivers: std::collections::BTreeSet::from([1]),
            held_by: None,
            controller: Some(pos),
            originator: Some(0),
            last_traveler: None,
            price: super::power::Price::for_connection(crate::connection_rules::ConnectionRules::INTERGALACTIC),
            remote_draw: None,
        };

        assert_eq!(link.endpoint("minecraft:overworld", pos), Some(0));
        assert_eq!(link.endpoint("minecraft:the_nether", pos), Some(1));
        assert_eq!(link.endpoint("minecraft:the_end", pos), None);
        assert_eq!(link.local_kawoosh_endpoints("minecraft:overworld", 299).collect::<Vec<_>>(), [pos]);
        assert_eq!(link.local_kawoosh_endpoints("minecraft:the_nether", 299).next(), None);
        assert_eq!(link.local_kawoosh_endpoints("minecraft:overworld", 300).next(), None);
        let mut multi = link;
        multi.pending_receivers.clear();
        assert_eq!(multi.local_kawoosh_endpoints("minecraft:the_nether", 299).collect::<Vec<_>>(), [pos]);
        multi.symbols = [vec![1, 2], vec![7, 8]];
        multi.endpoints.push(GateLocation { dimension: "minecraft:the_end".into(), pos });
        let endpoint = multi.endpoint("minecraft:the_end", pos).unwrap();
        assert_eq!(endpoint, 2);
        assert_eq!(multi.encoded(endpoint), [7, 8]);
    }

    #[test]
    fn empty_region_requests_one_search_and_a_newly_registered_gate_routes_on_retry(){
        super::universe::init_test_regions();
        let seven=Address::parse("27-23-4-34-12-28-0").unwrap();
        let nine=Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let select=|loaded:bool|{
            super::regional_destinations("minecraft:overworld",&seven,["minecraft:the_nether".to_owned()],
                |_|Some(loaded.then(||([2,65,3],nine.clone())).into_iter().collect()),|_|None,|_|Default::default(),|_,_|Ok(()))
        };
        assert!(select(false).err().unwrap().search.is_some());
        let ((gate,id),_)=select(true).unwrap();
        assert_eq!(gate.pos,[2,65,3]);
        assert_eq!(id,nine);
        assert!(!super::ConnectionRules::searches_regional_structures(true,false));
        assert!(!super::ConnectionRules::searches_regional_structures(false,true));
    }
    #[test]
    fn nether_dial_targets_the_only_gate_with_its_registered_address() {
        let gate = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let pos = [12, 70, 15];
        let gates = |dimension: &str| {
            Some((dimension == "minecraft:the_nether").then(|| (pos, gate.clone())).into_iter().collect())
        };
        let seven = Address::parse("27-23-4-34-12-28-0").unwrap();
        let (location, actual) = single_regional_destination("minecraft:overworld", &seven, gates, |_| None).unwrap();
        assert_eq!(location.dimension, "minecraft:the_nether");
        assert_eq!(location.pos, pos);
        assert_eq!(actual, gate);

        let eight = Address::parse("1-35-6-31-15-28-32-0").unwrap();
        let result = single_regional_destination("minecraft:overworld", &eight, gates, |_| None);
        assert!(matches!(result, Err(message) if message.contains("same galaxy")));
    }

    #[test]
    fn intergalactic_eight_chevron_dial_uses_the_registered_gate() {
        let athos = super::universe::region_for_dimension_template("sgjourney:athos").unwrap();
        let symbols = athos.extragalactic_address.symbols.map(i32::from);
        let eight = Address::from_symbols(&symbols).unwrap().with_point_of_origin();
        let gate = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let (location, actual) = single_regional_destination("minecraft:overworld", &eight, |dimension| {
            Some((dimension == "sgjourney:athos").then(|| ([12, 70, 15], gate.clone())).into_iter().collect())
        }, |_| None).unwrap();
        assert_eq!(location.dimension, "sgjourney:athos");
        assert_eq!(actual, gate);
    }

    #[test]
    fn dialing_the_same_region_does_not_consult_the_gate_registry() {
        let nether = Address::parse("27-23-4-34-12-28-0").unwrap();
        let result = single_regional_destination(
            "minecraft:the_nether", &nether, |_| panic!("same region"), |_| panic!("same region"),
        );
        assert!(matches!(result, Err(message) if message.contains("your own region")));
    }

    #[test]
    fn equal_priority_gates_use_the_reverse_java_address_order() {
        let nether = Address::parse("27-23-4-34-12-28-0").unwrap();
        let result = single_regional_destination("minecraft:overworld", &nether, |dimension| {
            Some(if dimension == "minecraft:the_nether" {
                vec![
                    ([1, 2, 3], Address::parse("1-2-3-4-5-6-7-8-0").unwrap()),
                    ([4, 5, 6], Address::parse("9-10-11-12-13-14-15-16-0").unwrap()),
                ]
            } else {
                Vec::new()
            })
        }, |_| None);
        assert_eq!(result.unwrap().0.pos, [4, 5, 6]);
    }

    #[test]
    fn skipping_a_restricted_primary_tries_the_next_ordinary_gate() {
        super::universe::init_test_regions();
        let nether = Address::parse("27-23-4-34-12-28-0").unwrap();
        let first = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let second = Address::parse("9-10-11-12-13-14-15-16-0").unwrap();
        let mut attempts = Vec::new();
        let ((dest, _), rest) = super::regional_destinations("minecraft:overworld", &nether, ["minecraft:the_nether".to_owned()],
            |dimension| Some(if dimension == "minecraft:the_nether" {
                vec![([1,2,3], first.clone()), ([4,5,6], second.clone())]
            } else { Vec::new() }),
            |_| Some(first.clone()), |_| Default::default(), |loc, _| {
                attempts.push(loc.pos);
                if loc.pos == [1,2,3] {
                    Err(super::DialFailure::recorded("network restricted", super::history::TARGET_RESTRICTED))
                } else { Ok(()) }
            }).unwrap();
        assert_eq!(attempts, vec![[1,2,3], [4,5,6]]);
        assert_eq!(dest.pos, [4,5,6]);
        assert!(rest.is_empty());
    }

    #[test]
    fn regional_selection_stops_at_a_terminal_result_and_keeps_untried_candidates() {
        super::universe::init_test_regions();
        let nether = Address::parse("27-23-4-34-12-28-0").unwrap();
        let primary = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let fallback = Address::parse("9-10-11-12-13-14-15-16-0").unwrap();
        for terminal in [false, true] {
            let mut attempts = Vec::new();
            let result = super::regional_destinations(
                "minecraft:overworld", &nether, ["minecraft:the_nether".to_owned()],
                |_| Some(vec![([1, 2, 3], primary.clone()), ([4, 5, 6], fallback.clone())]),
                |_| Some(primary.clone()), |_| Default::default(), |location, _| {
                    attempts.push(location.pos);
                    if terminal {
                        Err(super::gate_pair_failure(false, true).unwrap())
                    } else {
                        Ok(())
                    }
                },
            );
            assert_eq!(attempts, [[1, 2, 3]]);
            if terminal {
                assert_eq!(result.err().unwrap().feedback, Some(super::history::ALREADY_CONNECTED));
            } else {
                let (_, remaining) = result.unwrap();
                assert_eq!(remaining.len(), 1);
                assert_eq!(remaining[0].1, fallback);
            }
        }
    }

    #[test]
    fn regional_dial_uses_registered_family_order_and_skips_an_obstructed_gate() {
        super::universe::init_test_regions();
        let nether = Address::parse("27-23-4-34-12-28-0").unwrap();
        let pegasus = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let milky_way = Address::parse("9-10-11-12-13-14-15-16-0").unwrap();
        let classic = Address::parse("17-18-19-20-21-22-23-24-0").unwrap();
        let gates = [([1, 2, 3], pegasus.clone()), ([4, 5, 6], milky_way.clone()), ([7, 8, 9], classic.clone())];
        let mut attempts = Vec::new();
        let ((_, receiver), remaining) = super::regional_destinations(
            "minecraft:overworld", &nether, ["minecraft:the_nether".to_owned()],
            |_| Some(gates.to_vec()), |_| None,
            |address| {
                let mut preference = super::gate_registry::Preference::default();
                preference.family = if address == &pegasus {
                    "sgjourney:pegasus_stargate"
                } else if address == &milky_way {
                    "sgjourney:milky_way_stargate"
                } else {
                    "sgjourney:classic_stargate"
                }.to_owned();
                preference
            },
            |_, address| {
                attempts.push(address.clone());
                if address == &pegasus {
                    Err(super::DialFailure::recorded("obstructed", super::history::TARGET_OBSTRUCTED))
                } else {
                    Ok(())
                }
            },
        ).unwrap();
        assert_eq!(attempts, [pegasus, milky_way.clone()]);
        assert_eq!(receiver, milky_way);
        assert_eq!(remaining.len(), 1);
        assert_eq!(remaining[0].1, classic);
    }

    #[test]
    fn the_saved_primary_is_preferred_to_other_gates_in_its_region() {
        let nether = Address::parse("27-23-4-34-12-28-0").unwrap();
        let ordinary = Address::parse("9-10-11-12-13-14-15-16-0").unwrap();
        let primary = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let (location, address) = single_regional_destination(
            "minecraft:overworld", &nether,
            |dimension| Some(if dimension == "minecraft:the_nether" {
                vec![([1, 2, 3], ordinary.clone()), ([4, 5, 6], primary.clone())]
            } else { Vec::new() }),
            |region| {
                assert_eq!(region, "sgjourney:nether");
                Some(primary.clone())
            },
        ).unwrap();
        assert_eq!(location.pos, [4, 5, 6]);
        assert_eq!(address, primary);
    }
}

#[cfg(test)]
mod panel_engraving_tests{
    use super::*;
    #[test]fn origin_and_symbol_sets_sync_independently_and_are_not_shared_by_dimension(){
        let [origin,symbols]=crate::dhd_ui_generated::SYMBOL_FIELDS;
        let mut data=Compound::from([(symbols.into(),Tag::String("sgjourney:chulak".into()))]);
        assert_eq!(saved_glyphs(&data),[None,Some("sgjourney:chulak".into())]);
        data.insert(origin.into(),Tag::String("sgjourney:abydos".into()));
        assert_eq!(saved_glyphs(&data),[Some("sgjourney:abydos".into()),Some("sgjourney:chulak".into())]);
        let other=Compound::from([(origin.into(),Tag::String("sgjourney:tauri".into())),(symbols.into(),Tag::String("".into()))]);
        assert_eq!(saved_glyphs(&other),[Some("sgjourney:tauri".into()),None]);
    }
}
