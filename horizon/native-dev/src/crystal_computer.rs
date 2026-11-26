//! Inventory and packet adapters for CrystalComputerItem, HolderItem and IHolderItem.
use std::collections::HashMap;
use std::sync::{Arc, LazyLock, Mutex, RwLock};
use std::sync::atomic::{AtomicI32, Ordering};
use mod_api::{
    ClientHost, ComponentId, Compound, Flow, Hand, HostSide, HostTransaction, InteractionResult,
    IPayloadContext, IPayloadHandler, ItemComponentHandler, ItemKey, ItemPart, ItemPlace, ItemStack,
    ItemStackedOnOtherEvent, MenuClosedEvent, MenuRef, MenuReplace, PayloadBytes, PayloadHandleError,
    PayloadId, Registrar, ServerHost, Tag, Text, UseItemEvent,
};
use crate::crystal_programming_generated::{
    COMPUTER, HOLDER_CRYSTALS, HOLDER_EXTRACT, MAX_INPUT_LENGTH, UPDATE_PACKET, holder_limit, parse_frequency, writable_crystal,
};
use crate::dhd_crystals_generated::FREQUENCY_COMPONENT;
use crate::ring_remote::original as remote;

#[path = "crystal_tooltip.rs"]
mod crystal_tooltip;
#[path = "memory_presentation.rs"]
mod memory_presentation;
#[path = "crystal_computer_memory.rs"]
mod memory_server;
pub(super) use memory_server::{client_memory, submit_memory, MemoryAction, MemorySnapshot};

const CONTENTS: &str = "minecraft:container";
const MARKER: &str = "sgjourney_crystal_computer";
type Keys = HashMap<ItemKey, &'static str>;
static KEYS: LazyLock<RwLock<Keys>> = LazyLock::new(Default::default);
static SESSIONS: LazyLock<Mutex<HashMap<u128, Session>>> = LazyLock::new(Default::default);
static NEXT_TOKEN: AtomicI32 = AtomicI32::new(1);

pub(crate) fn register(registrar: &mut dyn Registrar) {
    crystal_tooltip::register(registrar);
    memory_presentation::register(registrar);
    let key = registrar.item_key(COMPUTER);
    if let Ok(mut keys) = KEYS.write() {
        keys.clear();
        keys.insert(key, COMPUTER);
        keys.insert(registrar.item_key(remote::REMOTE), remote::REMOTE);
        for &id in crate::vial_display::original::HOLDERS.iter().chain([&crate::energy::VIAL_ITEM]) {
            keys.insert(registrar.item_key(id), id);
        }
        for &id in HOLDER_CRYSTALS.iter().chain(remote::ACCEPTED) {
            keys.insert(registrar.item_key(id), id);
        }
    }
    registrar.item_part(key, ComputerUse);
    registrar.item_capability(&mod_api::ITEM_ITEMS, COMPUTER, |_, place| {
        Some(Box::new(HolderSlot(place.clone(), COMPUTER)))
    });
    registrar.item_capability(&mod_api::ITEM_ITEMS, remote::REMOTE, |_, place| {
        Some(Box::new(HolderSlot(place.clone(), remote::REMOTE)))
    });
    registrar.payload_handlers().registrar("1").play_to_server(
        PayloadId(UPDATE_PACKET.to_owned()), Arc::new(Update),
    );
}

fn patch(stack: &ItemStack) -> Compound {
    stack.components().map_or_else(Compound::new, |p| p.as_nbt().clone())
}

pub(crate) fn held_data_ref(stack: &ItemStack) -> Result<Option<&Compound>, ()> {
    let Some(tag) = stack.components().and_then(|c| c.as_nbt().get(&CONTENTS.into())) else { return Ok(None) };
    let Tag::List(entries) = tag else { return Err(()) };
    if entries.is_empty() { return Ok(None); }
    let [Tag::Compound(slot)] = entries.as_slice() else { return Err(()) };
    if !matches!(slot.get(&"slot".into()), Some(Tag::Int(0))) { return Err(()); }
    let Some(Tag::Compound(item)) = slot.get(&"item".into()) else { return Err(()) };
    Ok(Some(item))
}

fn held_data(stack: &ItemStack) -> Result<Option<Compound>, ()> {
    held_data_ref(stack).map(|entry| entry.cloned())
}

fn container(item: Compound) -> Tag {
    Tag::List(vec![Tag::Compound(Compound::from([
        ("slot".into(), Tag::Int(0)), ("item".into(), Tag::Compound(item)),
    ]))])
}

// Inventory pickup events have registry keys but no world/Host. Preserve the
// complete component patch when encoding the nested stack in Minecraft's container format.
fn encode(stack: &ItemStack, keys: &Keys) -> Option<Compound> {
    let id = *keys.get(&stack.item())?;
    let mut nbt = Compound::from([
        ("id".into(), Tag::String(id.into())), ("count".into(), Tag::Int(stack.count() as i32)),
    ]);
    if let Some(p) = stack.components() {
        nbt.insert("components".into(), Tag::Compound(p.as_nbt().clone()));
    }
    Some(nbt)
}

fn decode(nbt: &Compound, keys: &Keys) -> Option<ItemStack> {
    let Tag::String(id) = nbt.get(&"id".into())? else { return None };
    let id = id.to_string_lossy();
    let key = keys.iter().find(|(_, name)| **name == id.as_str())?.0;
    let count = match nbt.get(&"count".into()) {
        None => 1,
        Some(Tag::Int(n)) => u32::try_from(*n).ok()?,
        _ => return None,
    };
    let mut stack = ItemStack::new(*key, count)?;
    if let Some(tag) = nbt.get(&"components".into()) {
        let Tag::Compound(p) = tag else { return None };
        stack.set_components(p.clone()).ok()?;
    }
    Some(stack)
}

fn slot_limit(holder: &str, id: &str) -> u32 {
    if crate::vial_display::original::HOLDERS.contains(&holder) {
        return if id == crate::energy::VIAL_ITEM { crate::vial_display::original::LIMIT } else { 0 };
    }
    if holder == remote::REMOTE { remote::limit(id) } else { holder_limit(id) }
}

fn exchange(
    keys: &Keys, mut computer: ItemStack, other: Option<ItemStack>,
) -> Option<(ItemStack, Option<ItemStack>)> {
    let holder = *keys.get(&computer.item())?;
    let previous = held_data(&computer).ok()?.map(|nbt| decode(&nbt, keys).ok_or(())).transpose().ok()?;
    let (contents, remainder) = match other {
        Some(stack) => {
            let limit = slot_limit(holder, keys.get(&stack.item())?);
            if limit == 0 { return None; }
            let existing = previous.as_ref().map_or(0, ItemStack::count);
            let accepted = limit.saturating_sub(existing).min(stack.count());
            if accepted == 0 || previous.as_ref().is_some_and(|p| !p.is_stackable_with(&stack)) {
                // IHolderItem invokes onSwapped even when a valid insertion fits no items.
                if holder != remote::REMOTE { return None; }
                (previous, Some(stack))
            } else {
                let mut inserted = stack.clone();
                inserted.set_count(existing + accepted).ok()?;
                (Some(inserted), stack.shrink(accepted))
            }
        }
        None => {
            let mut extracted = previous?;
            let take = HOLDER_EXTRACT.min(extracted.count());
            let rest = extracted.clone().shrink(take);
            extracted.set_count(take).ok()?;
            (rest, Some(extracted))
        }
    };
    let mut p = patch(&computer);
    if holder == remote::REMOTE {
        let count = contents.as_ref().and_then(|stack| stack.components())
            .map_or(0, |p| crate::crystal_memory::count(p.as_nbt().get(&crate::crystal_memory::COMPONENT.into())));
        if remote::reset(count, crate::ring_remote::index(&computer)) {
            p.insert(remote::INDEX.into(), Tag::Int(0));
        }
    }
    if let Some(stack) = contents {
        p.insert(CONTENTS.into(), container(encode(&stack, keys)?));
    } else {
        p.remove(&CONTENTS.into());
    }
    computer.set_components(p).ok()?;
    Some((computer, remainder))
}

pub(crate) fn stacked(e: &mut ItemStackedOnOtherEvent<'_, '_>) -> Flow {
    let click = &mut *e.event;
    if click.primary || !click.clicked.allow_modification() { return Flow::Continue; }
    let Ok(keys) = KEYS.read() else { return Flow::Continue };
    let cursor = click.carried.get().cloned();
    let slot = click.clicked.item();
    let is_holder = |s: &ItemStack| s.count() == 1 &&
        keys.get(&s.item()).is_some_and(|id| *id == COMPUTER || *id == remote::REMOTE || crate::vial_display::original::HOLDERS.contains(id));
    let result = if let Some(holder) = cursor.as_ref().filter(|s| is_holder(s)) {
        exchange(&keys, holder.clone(), slot.clone()).map(|(holder, other)| (other, Some(holder)))
    } else if let Some(holder) = slot.as_ref().filter(|s| is_holder(s)) {
        exchange(&keys, holder.clone(), cursor).map(|(holder, other)| (Some(holder), other))
    } else { return Flow::Continue };
    if let Some((next_slot, next_cursor)) = result {
        if next_slot.as_ref().is_some_and(|s| !click.clicked.may_place(s)) {
            return Flow::Continue;
        }
        if let Some(old) = slot.as_ref() {
            if !click.clicked.may_pickup() { return Flow::Continue; }
            let taken = click.clicked.safe_take(old.count(), old.count());
            if taken.as_ref().map(ItemStack::count) != Some(old.count()) {
                let _ = click.clicked.safe_insert(taken, old.count());
                return Flow::Continue;
            }
        }
        let amount = next_slot.as_ref().map_or(0, ItemStack::count);
        if let Some(left) = click.clicked.safe_insert(next_slot, amount) {
            let inserted = amount - left.count();
            if inserted != 0 { let _ = click.clicked.safe_take(inserted, inserted); }
            if let Some(old) = slot { let n = old.count(); let _ = click.clicked.safe_insert(Some(old), n); }
            return Flow::Continue;
        }
        click.carried.set(next_cursor);
    }
    click.cancellation_result = true;
    Flow::Cancel
}

#[derive(Clone)]
struct Session {
    token: i32, window: i32, computer_slot: i32, other_slot: i32,
    main_slot: i32, computer: ItemStack, other: Option<ItemStack>,
    target: Option<memory_server::Target>, revision: i32,
    clipboard: Option<(bool, usize, Compound)>,
}

fn at(host: &mut dyn ServerHost, uuid: u128, slot: i32) -> Option<ItemStack> {
    let place = ItemPlace::PlayerSlot { player: uuid, slot };
    let count = place.amount(host);
    place.resource(host)?.to_stack(count)
}

// The same persistent vanilla container is exposed to Horizon's transaction API.
struct HolderSlot(ItemPlace, &'static str);

impl HolderSlot {
    fn contents(&self, host: &mut dyn ServerHost) -> Result<Option<ItemStack>, ()> {
        if self.0.amount(host) != 1 { return Err(()); }
        let parent = self.0.resource(host).ok_or(())?;
        if parent.item().id(host) != self.1 { return Err(()); }
        held_data(parent.as_stack())?.map(|n| ItemStack::from_nbt(host, &n).ok_or(())).transpose()
    }

    fn write(&self, host: &mut dyn ServerHost, tx: &mod_api::Transaction, stack: Option<ItemStack>) -> bool {
        let value = match stack {
            Some(stack) => {
                let Some(nbt) = stack.to_nbt(host) else { return false };
                Some(container(nbt))
            }
            None => None,
        };
        ItemComponentHandler::new(self.0.clone(), ComponentId::new(CONTENTS).unwrap()).write(host, tx, value)
    }
}

impl mod_api::ResourceHandler<mod_api::ItemResource> for HolderSlot {
    fn size(&self, _: &mut dyn ServerHost) -> usize { 1 }

    fn resource(&self, host: &mut dyn ServerHost, index: usize) -> Option<mod_api::ItemResource> {
        if index != 0 { return None; }
        self.contents(host).ok()?.as_ref().map(mod_api::ItemResource::of)
    }

    fn amount(&self, host: &mut dyn ServerHost, index: usize) -> u32 {
        if index != 0 { return 0; }
        self.contents(host).ok().flatten().as_ref().map_or(0, ItemStack::count)
    }

    fn capacity(&self, host: &mut dyn ServerHost, index: usize, item: &mod_api::ItemResource) -> u32 {
        if index != 0 { return 0; }
        slot_limit(self.1, &item.item().id(host))
    }

    fn insert(&self, host: &mut dyn ServerHost, tx: &mod_api::Transaction, index: usize, item: &mod_api::ItemResource, amount: u32) -> u32 {
        let Ok(old) = self.contents(host) else { return 0 };
        if old.as_ref().is_some_and(|s| !item.matches(s)) { return 0; }
        let n = old.as_ref().map_or(0, ItemStack::count);
        let take = self.capacity(host, index, item).saturating_sub(n).min(amount);
        if take > 0 && self.write(host, tx, item.to_stack(n + take)) { take } else { 0 }
    }

    fn extract(&self, host: &mut dyn ServerHost, tx: &mod_api::Transaction, index: usize, item: &mod_api::ItemResource, amount: u32) -> u32 {
        if index != 0 || amount == 0 { return 0; }
        let Ok(Some(old)) = self.contents(host) else { return 0 };
        if !item.matches(&old) { return 0; }
        let take = old.count().min(amount);
        if self.write(host, tx, old.shrink(take)) { take } else { 0 }
    }
}

struct ComputerUse;

#[mod_api::horizon_part]
impl ItemPart for ComputerUse {
    fn tooltip(&self, host: &dyn mod_api::ClientHost, event: &mut mod_api::TooltipEvent<'_>) {
        memory_presentation::computer_tooltip(host, event);
    }
    fn use_item(&self, side: HostSide<'_>, event: &mut UseItemEvent<'_>) -> Option<InteractionResult> {
        let HostSide::Server(host) = side else { return Some(InteractionResult::Success) };
        open(host, event.player, event.hand, None)
    }

    fn use_on(&self, side: HostSide<'_>, event: &mut mod_api::UseOnEvent<'_>) -> Option<InteractionResult> {
        let HostSide::Server(host) = side else { return Some(InteractionResult::Success) };
        let level = host.player(event.player)?.entity().level(host)?;
        let target = memory_server::Target::read(host, level, event.pos)?;
        open(host, event.player, event.hand, Some(target))
    }

    fn item_bar(&self, host: &dyn ClientHost, event: &mut mod_api::ItemBarEvent<'_>) {
        memory_presentation::computer_bar(host, event);
    }
}

fn open(host: &mut dyn ServerHost, uuid: u128, hand: Hand, target: Option<memory_server::Target>) -> Option<InteractionResult> {
    let main_slot = i32::try_from(host.player(uuid)?.selected_slot(host)?).ok()?;
    let (computer_slot, other_slot) = if hand == Hand::Off { (-106, main_slot) } else { (main_slot, -106) };
    let computer = at(host, uuid, computer_slot)?;
    if computer.item().id(host) != COMPUTER || computer.count() != 1 { return None; }
    let other = at(host, uuid, other_slot);
    let mut session = Session { token: NEXT_TOKEN.fetch_add(1, Ordering::Relaxed), window: 0,
        computer_slot, other_slot, main_slot, computer, other, target, revision: 0, clipboard: None };
    let items = session.items(host)?;
    let title = Text::translate(format!("item.{}", COMPUTER.replace(':', ".")), vec![]);
    session.window = host.open_menu(uuid, 1, title, items, MenuReplace::CloseFirst).ok()??;
    SESSIONS.lock().ok()?.insert(uuid, session);
    Some(InteractionResult::SuccessServer)
}

impl Session {
    fn items(&self, host: &dyn ServerHost) -> Option<Vec<Option<ItemStack>>> {
        let installed = held_data(&self.computer).ok()?.and_then(|n| ItemStack::from_nbt(host, &n));
        let mut marker = ItemStack::new(self.computer.item(), 1)?;
        let mut data = Compound::from([(MARKER.into(), Tag::Int(self.token)), ("revision".into(), Tag::Int(self.revision))]);
        if let Some(target) = &self.target { target.marker(&mut data); }
        marker.set_components(Compound::from([("minecraft:custom_data".into(), Tag::Compound(data))])).ok()?;
        Some(vec![Some(marker), installed, self.other.clone()])
    }

    fn validated(host: &mut dyn ServerHost, uuid: u128, token: i32) -> Option<Self> {
        let s = SESSIONS.lock().ok()?.get(&uuid)?.clone();
        if token != s.token || host.menu(uuid, s.window).is_none() ||
            i32::try_from(host.player(uuid)?.selected_slot(host)?).ok()? != s.main_slot { return None; }
        let computer = at(host, uuid, s.computer_slot)?;
        (computer.count() == 1 && computer.is_stackable_with(&s.computer)).then_some(s)
    }

    fn crystal(&self, host: &mut dyn ServerHost, uuid: u128, other_hand: bool) -> Option<ItemStack> {
        let stack = if other_hand {
            let current = at(host, uuid, self.other_slot)?;
            if !current.is_stackable_with(self.other.as_ref()?) { return None; }
            current
        } else {
            ItemStack::from_nbt(host, held_data_ref(&self.computer).ok()??)?
        };
        (stack.count() == 1).then_some(stack)
    }

    fn write_component(&self, host: &mut dyn ServerHost, uuid: u128, in_hand: bool,
                       key: &str, value: Option<Tag>) -> Option<()> {
        let (slot, key, value) = if in_hand {
            (self.other_slot, key, value)
        } else {
            let mut item = held_data(&self.computer).ok()??;
            let mut components = patch(&ItemStack::from_nbt(host, &item)?);
            if let Some(tag) = value { components.insert(key.into(), tag); }
            else { components.remove(&key.into()); }
            if components.is_empty() { item.remove(&"components".into()); }
            else { item.insert("components".into(), Tag::Compound(components)); }
            (self.computer_slot, CONTENTS, Some(container(item)))
        };
        let place = ItemPlace::PlayerSlot {player: uuid, slot};
        let update = ItemComponentHandler::new(place, ComponentId::new(key)?);
        let saved: Result<(), ()> = host.transaction(|host, tx| {
            update.write(host, tx, value).then_some(()).ok_or(())
        });
        saved.ok()
    }
}

pub(super) fn client_snapshot(host: &dyn ClientHost) -> Option<(MenuRef, i32, [Option<(String, Option<i32>)>; 2])> {
    let menu = host.local_player()?.container_menu(host)?;
    let marker = menu.slot(host, 0)??;
    if marker.item().id(host) != COMPUTER { return None; }
    let Tag::Compound(data) = marker.components()?.as_nbt().get(&"minecraft:custom_data".into())? else { return None };
    let Tag::Int(token) = data.get(&MARKER.into())? else { return None };
    let crystal = |slot| {
        let stack = menu.slot(host, slot)??;
        let id = stack.item().id(host);
        if stack.count() != 1 || !crate::crystal_programming_generated::holder_crystal(&id) { return None; }
        let freq = match stack.components().and_then(|p| p.as_nbt().get(&FREQUENCY_COMPONENT.into())) {
            Some(Tag::Int(n)) => Some(*n), _ => None,
        };
        Some((id, freq))
    };
    Some((menu, *token, [crystal(1), crystal(2)]))
}

pub(super) fn submit(host: &mut dyn ClientHost, token: i32, in_hand: bool, text: &str) {
    if parse_frequency(text).is_err() { return; }
    let mut bytes = token.to_be_bytes().to_vec();
    bytes.push(u8::from(in_hand));
    bytes.extend_from_slice(text.as_bytes());
    let _ = host.send_payload_to_server(&PayloadId(UPDATE_PACKET.into()), PayloadBytes(bytes));
}

struct Update;
impl IPayloadHandler for Update {
    fn handle(&self, body: PayloadBytes, ctx: &mut dyn IPayloadContext) -> Result<(), PayloadHandleError> {
        let bytes = &body.0;
        if bytes.get(4) == Some(&2) {
            if let Some(request) = memory_server::decode(bytes) {
                if let Ok(player) = ctx.player() {
                    if let Ok(host) = ctx.server_host() { memory_server::save(host, player.uuid(), request); }
                }
            }
            return Ok(());
        }
        if bytes.len() < 5 || bytes.len() > 5 + MAX_INPUT_LENGTH * 4 || bytes[4] > 1 { return Ok(()); }
        let Ok(text) = std::str::from_utf8(&bytes[5..]) else { return Ok(()) };
        let Ok(value) = parse_frequency(text) else { return Ok(()) };
        let token = i32::from_be_bytes(bytes[..4].try_into().expect("four token bytes"));
        if let Ok(player) = ctx.player() {
            if let Ok(host) = ctx.server_host() { save(host, player.uuid(), token, bytes[4] == 1, value); }
        }
        Ok(())
    }
}

fn save(host: &mut dyn ServerHost, uuid: u128, token: i32, in_hand: bool, value: Option<i32>) -> Option<()> {
    let s = Session::validated(host, uuid, token)?;
    let current = s.crystal(host, uuid, in_hand)?;
    if !writable_crystal(&current.item().id(host)) { return None; }
    s.write_component(host, uuid, in_hand, FREQUENCY_COMPONENT, value.map(Tag::Int))?;
    host.close_menu(uuid);
    Some(())
}

pub(crate) fn closed(event: &MenuClosedEvent) {
    if let Ok(mut sessions) = SESSIONS.lock() {
        if sessions.get(&event.uuid).is_some_and(|s| s.window == event.window) { sessions.remove(&event.uuid); }
    }
}

pub(crate) fn clear() {
    if let Ok(mut sessions) = SESSIONS.lock() { sessions.clear(); }
}

