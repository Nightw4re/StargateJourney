//! Horizon storage and rendering for Java's zero-point modules and holders.
use mod_api::{
    BlockEntityOnLoadEvent, BlockEntityPart, BlockEntityRef, BlockEntitySubmitEvent,
    BlockEntityTickEvent, BlockEntityTicksEvent, BlockEntityUpdateTagEvent, BlockPart, BlockSide,
    ClientHost, Compound, Direction, ENERGY, EnergyHandler, Hand, Host, HostBlockStates, HostSide,
    HostTransaction, LightLayer,
    ITEM_ENERGY, ITEMS,
    InteractionResult, ItemBarEvent, ItemPart, ItemPlace, ItemResource, ItemStack, LevelRef,
    ModContainer, Registrar, ResourceHandler, ServerHost, Tag, Text, TooltipEvent, Transaction,
    UseItemOnEvent, UseWithoutItemEvent,
};

use crate::energy::{ENERGY_COMPONENT, deplete_zero_point, format_energy, format_metric_energy};
use crate::milky_way::{Pos, power::LONG_ENERGY, property};

#[derive(Clone, Copy)]
enum Role { Holder, Plug, Port, Hub }

#[derive(Clone, Copy)]
struct Device {
    block: &'static str,
    entity: &'static str,
    role: Role,
    reach: i64,
    permission: u8,
    deny: &'static str,
    center: [f32; 3],
    light_sample: Option<Direction>,
}

include!("zpm_generated.rs");
#[path = "zpm_settings.rs"] pub(crate) mod settings;
const DISPLAY: &str = "sgjourney_zpm_display";

pub(crate) fn component_id() -> &'static str { ENTROPY }

fn charge(stack: &ItemStack, fallback: i64) -> (i32, i64) {
    let data = stack.components().map(|value| value.as_nbt());
    let entropy = match data.and_then(|nbt| nbt.get(&ENTROPY.into())) {
        Some(Tag::Int(value)) => *value,
        _ => 0,
    };
    let energy = match data.and_then(|nbt| nbt.get(&ENERGY_COMPONENT.into())) {
        Some(Tag::Long(value)) => *value,
        _ => fallback,
    };
    (entropy, energy)
}

fn debit(mut stack: ItemStack, amount: i64, reach: i64) -> Option<(ItemStack, i64)> {
    let (entropy, energy) = charge(&stack, settings::server());
    if !(0..MAX_ENTROPY).contains(&entropy) || energy < 0 || amount <= 0 || reach <= 0 {
        return None;
    }
    let (moved, left, entropy) = deplete_zero_point(energy, entropy, amount.min(reach),
        settings::server(), MAX_ENTROPY);
    if moved <= 0 || moved > amount { return None }
    stack.apply_components(&Compound::from([
        (ENTROPY.into(), Tag::Int(entropy)),
        (ENERGY_COMPONENT.into(), Tag::Long(left)),
    ])).ok()?;
    Some((stack, moved))
}

pub(crate) fn debit_dhd_zpm(stack: ItemStack, amount: i64) -> Option<(ItemStack, i64)> {
    debit(stack, amount, settings::server())
}

pub(crate) fn is_zpm(host: &dyn ServerHost, stack: &ItemStack) -> bool {
    stack.item().id(host) == ITEM && stack.count() == 1
}

fn debit_regular(stack: ItemStack, amount: u32, reach: i64) -> Option<(ItemStack, u32)> {
    let (stack, moved) = debit(stack, i64::from(amount.min(i32::MAX as u32)), reach)?;
    Some((stack, moved as u32))
}

fn total_label(entropy: i32, energy: i64, per_level: i64) -> String {
    if entropy >= MAX_ENTROPY - 1 {
        return format_energy(energy);
    }
    let total = (f64::from(MAX_ENTROPY) - f64::from(entropy) - 1.0 + energy as f64 / per_level as f64)
        * per_level as f64;
    format_metric_energy(total)
}

struct Appearance;

fn line(event: &mut TooltipEvent<'_>, (key, color): (&str, &str), value: String) {
    let mut text = Text::translate(key, vec![]);
    text.style.color = Some(color.into());
    text.children.push(Text::literal(format!(": {value}")));
    event.lines.push((text, 0xffffffff));
}

#[mod_api::horizon_part]
impl ItemPart for Appearance {
    fn item_bar(&self, _: &dyn ClientHost, event: &mut ItemBarEvent<'_>) {
        let (entropy, _) = charge(event.stack, 0);
        let ratio = (MAX_ENTROPY as f32 - entropy as f32) / MAX_ENTROPY as f32;
        *event.bar = (!ENERGY_DISABLED).then_some(((BAR_WIDTH * ratio).round() as i32, BAR_COLOR));
    }

    fn tooltip(&self, host: &dyn ClientHost, event: &mut TooltipEvent<'_>) {
        let (entropy, energy) = charge(event.stack, settings::client_local(host));
        let percent = entropy as f32 * 100.0 / MAX_ENTROPY as f32;
        line(event, ENTROPY_LINE, format!("{percent:?}%"));
        line(event, ENERGY_LINE, total_label(entropy, energy, settings::client_synced(host)));
        let mut description = Text::translate(DESCRIPTION, vec![]);
        description.style.color = Some("dark_gray".into());
        event.lines.push((description, 0xffffffff));
    }
}

struct StackEnergy(ItemPlace);

impl EnergyHandler for StackEnergy {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 {
        self.0.resource(host).map_or(0, |resource| charge(resource.as_stack(), settings::server()).1.clamp(0, i64::from(i32::MAX)) as u32)
    }

    fn capacity(&self, _: &mut dyn ServerHost) -> u32 { settings::server().min(i64::from(i32::MAX)) as u32 }
    fn insert(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 { 0 }

    fn extract(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        if !EXTERNAL_EXTRACTION || self.0.amount(host) != 1 {
            return 0;
        }
        let Some(resource) = self.0.resource(host) else { return 0 };
        let Some((updated, moved)) = debit_regular(resource.as_stack().clone(), amount, settings::server())
            else { return 0 };
        let result: Result<u32, ()> = host.transaction(|host, inner| {
            if self.0.extract(host, inner, &resource, 1) != 1
                || self.0.insert(host, inner, &ItemResource::of(&updated), 1) != 1
            {
                return Err(());
            }
            Ok(moved)
        });
        result.unwrap_or(0)
    }
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    settings::register(registrar);
    let module = registrar.item_key(ITEM);
    registrar.item_part(module, Appearance);
    if EXTERNAL_ITEM_CAPABILITY {
        registrar.item_capability(&ITEM_ENERGY, ITEM, |_, place| Some(Box::new(StackEnergy(place.clone()))));
    }
    for &device in DEVICES {
        let block = registrar.block_key(device.block);
        let kind = registrar.block_entity_type(device.entity).blocks(&[device.block]).build();
        registrar.block_container(&block, ModContainer { slots: 1, ..Default::default() });
        registrar.block_entity_capability_before_game(&ITEMS, &kind, move |_, side| {
            Some(Box::new(Inventory(side)))
        });
        if device.reach != 0 {
            registrar.block_entity_capability(&ENERGY, &kind, move |host, side| {
                device.outputs(host, side.level, side.pos).contains(&side.side?).then(|| {
                    Box::new(Output { device, side }) as Box<dyn EnergyHandler>
                })
            });
            registrar.block_entity_capability(&crate::pda::READING, &kind, move |host, side| {
                device.outputs(host, side.level, side.pos).contains(&side.side?).then(|| {
                    Box::new(Output { device, side }) as Box<dyn crate::pda::EnergyReading>
                })
            });
        }
        if let Err(error) = registrar.block_entity_part(&kind, device) {
            eprintln!("[StargateJourney] ZPM device {} registration refused: {error:?}", device.block);
        }
    }
}

fn offset(pos: Pos, side: Direction) -> Pos {
    let [x, y, z] = pos;
    match side {
        Direction::Down => [x, y - 1, z],
        Direction::North => [x, y, z - 1],
        Direction::South => [x, y, z + 1],
        Direction::West => [x - 1, y, z],
        Direction::East => [x + 1, y, z],
        Direction::Up => [x, y + 1, z],
    }
}

fn packed_sample(sky: u32, block: u32, emission: u32) -> u32 {
    // BlockEntityDrawContext uses sky in the low byte, block in the next byte.
    (sky << 4) | (block.max(emission) << 12)
}

#[cfg(test)]
#[test]
fn lightmap_channels_keep_sky_and_block_separate_and_include_emission() {
    assert_eq!(packed_sample(15, 0, 0), 0x00f0);
    assert_eq!(packed_sample(0, 15, 0), 0xf000);
    assert_eq!(packed_sample(3, 11, 0), 0xb030);
    assert_eq!(packed_sample(3, 1, 11), 0xb030);
}

fn sample_render_light(host: &dyn ClientHost, pos: Pos) -> Option<u32> {
    let level = host.local_player()?.level(host)?;
    let state = level.block_state(host, pos)?;
    if !VANILLA_EMISSIVE.is_empty() && let Some(name) = host.block_state_string(state)
        && vanilla_emissive(&name) {
        return Some(VANILLA_FULL_LIGHT);
    }
    let sky = level.brightness(host, LightLayer::Sky, pos)? as u32;
    let block = level.brightness(host, LightLayer::Block, pos)? as u32;
    let emission = u32::from(host.block_states().light_emission(state)?);
    Some(packed_sample(sky, block, emission))
}

fn vanilla_emissive(state: &str) -> bool {
    let block = state.split('[').next().unwrap_or(state);
    VANILLA_EMISSIVE.iter().any(|(id, condition)| {
        *id == block && condition.is_none_or(|(name, value)| property(state, name) == Some(value))
    })
}

impl Device {
    fn outputs(&self, host: &dyn Host, level: LevelRef, pos: Pos) -> Vec<Direction> {
        let direction = || {
            let state = host.block_state_string(level.block_state(host, pos)?)?;
            match property(&state, "facing")? {
                "north" => Some(Direction::North), "south" => Some(Direction::South),
                "east" => Some(Direction::East), "west" => Some(Direction::West), _ => None,
            }
        };
        match self.role {
            Role::Holder => Vec::new(),
            Role::Hub => vec![Direction::Down],
            Role::Port => direction().map(Direction::opposite).into_iter().collect(),
            Role::Plug => match direction() {
                Some(Direction::West | Direction::East) => vec![Direction::Down, Direction::West, Direction::East],
                Some(Direction::North | Direction::South) => vec![Direction::Down, Direction::North, Direction::South],
                _ => Vec::new(),
            },
        }
    }

    fn click(&self, host: &mut dyn ServerHost, uuid: u128, pos: Pos, hand: Hand)
        -> Option<InteractionResult>
    {
        let player = host.player(uuid)?;
        let level = player.level(host)?;
        let entity = host.block_entity(level, pos)?;
        let data = entity.data(host)?;
        if matches!(data.get(&PROTECTED.into()), Some(Tag::Byte(n)) if *n != 0)
            && player.permission_level(host).is_none_or(|value| value < crate::protected_explosions::required(self.block,self.permission))
        {
            let mut text = Text::translate(self.deny, vec![]);
            text.style.color = Some("dark_red".into());
            let _ = player.action_bar(host, text);
            return None;
        }
        let slot = if hand == Hand::Off { -106 } else { i32::try_from(player.selected_slot(host)?).ok()? };
        let hand = ItemPlace::PlayerSlot { player: uuid, slot };
        let held = hand.resource(host);
        let installed = entity.item_slot(host, 0).ok()?;
        match (held, installed) {
            (Some(source), None) if source.item().id(host) == ITEM => {
                let module = source.to_stack(1)?;
                host.transaction(|host, tx| {
                    if hand.extract(host, tx, &source, 1) != 1 {
                        return Err(());
                    }
                    put(host, level, pos, entity, Some(module))
                }).ok()?;
            }
            (None, Some(module)) => {
                let resource = ItemResource::of(&module);
                host.transaction(|host, tx| {
                    if hand.insert(host, tx, &resource, 1) != 1 {
                        return Err(());
                    }
                    put(host, level, pos, entity, None)
                }).ok()?;
            }
            _ => return None,
        }
        Some(InteractionResult::SuccessServer)
    }
}

fn put(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, entity: BlockEntityRef,
       stack: Option<ItemStack>) -> Result<(), ()>
{
    host.transaction(|host, tx| {
        let display = stack.as_ref().map_or(-1, |module| {
            let (entropy, energy) = charge(module, settings::server());
            i32::from(entropy < MAX_ENTROPY || energy > 0)
        });
        if !matches!(entity.set_item_slot(host, tx, 0, stack), Ok(true)) {
            return Err(());
        }
        let current = entity.data(host).ok_or(())?;
        if current.get(&DISPLAY.into()) != Some(&Tag::Int(display)) {
            if !matches!(entity.merge_data(host, Compound::from([(DISPLAY.into(), Tag::Int(display))])), Ok(true)) {
                return Err(());
            }
        } else {
            let _ = entity.set_changed(host);
            let _ = level.send_block_updated(host, pos);
        }
        Ok(())
    })
}

struct Inventory(BlockSide);
impl Inventory {
    fn installed(&self, host: &dyn Host) -> Option<(BlockEntityRef, Option<ItemStack>)> {
        let entity = host.block_entity_identity(self.0.level, self.0.pos)?;
        Some((entity, entity.item_slot(host, 0).ok()?))
    }
}

impl ResourceHandler<ItemResource> for Inventory {
    fn size(&self, _: &mut dyn ServerHost) -> usize { 1 }
    fn resource(&self, host: &mut dyn ServerHost, slot: usize) -> Option<ItemResource> {
        if slot != 0 { return None }
        self.installed(host)?.1.as_ref().map(ItemResource::of)
    }
    fn amount(&self, host: &mut dyn ServerHost, slot: usize) -> u32 {
        u32::from(self.resource(host, slot).is_some())
    }
    fn capacity(&self, _: &mut dyn ServerHost, slot: usize, _: &ItemResource) -> u32 {
        u32::from(slot == 0)
    }
    fn is_valid(&self, host: &mut dyn ServerHost, slot: usize, resource: &ItemResource) -> bool {
        slot == 0 && resource.item().id(host) == ITEM
    }
    fn insert(&self, host: &mut dyn ServerHost, _: &Transaction, slot: usize, resource: &ItemResource, amount: u32) -> u32 {
        if amount == 0 || !self.is_valid(host, slot, resource) { return 0 }
        let Some((entity, None)) = self.installed(host) else { return 0 };
        let Some(stack) = resource.to_stack(1) else { return 0 };
        u32::from(put(host, self.0.level, self.0.pos, entity, Some(stack)).is_ok())
    }
    fn extract(&self, host: &mut dyn ServerHost, _: &Transaction, slot: usize, resource: &ItemResource, amount: u32) -> u32 {
        if slot != 0 || amount == 0 { return 0 }
        let Some((entity, Some(stack))) = self.installed(host) else { return 0 };
        if !stack.is_stackable_with(resource.as_stack()) { return 0 }
        u32::from(put(host, self.0.level, self.0.pos, entity, None).is_ok())
    }
}

struct Output {
    device: Device,
    side: BlockSide,
}

impl crate::pda::EnergyReading for Output {
    fn true_amount(&self, host: &mut dyn ServerHost) -> Option<i64> {
        Some(Inventory(self.side).installed(host)?.1.map_or(0,|stack|charge(&stack, settings::server()).1))
    }
}
impl EnergyHandler for Output {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 {
        crate::pda::EnergyReading::true_amount(self,host).unwrap_or(0).clamp(0,i64::from(i32::MAX)) as u32
    }
    fn capacity(&self, _: &mut dyn ServerHost) -> u32 { settings::server().min(i64::from(i32::MAX)) as u32 }
    fn insert(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 { 0 }
    fn extract(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        if !EXTERNAL_EXTRACTION { return 0 }
        let Some((entity, Some(stack))) = Inventory(self.side).installed(host) else { return 0 };
        let Some((stack, moved)) = debit_regular(stack, amount, self.device.reach) else { return 0 };
        if put(host, self.side.level, self.side.pos, entity, Some(stack)).is_ok() { moved } else { 0 }
    }
}

#[mod_api::horizon_part]
impl BlockPart for Device {
    fn use_without_item(&self, host: &mut dyn ServerHost, event: &mut UseWithoutItemEvent<'_>) -> Option<InteractionResult> {
        self.click(host, event.click.player, event.click.pos, Hand::Main)
    }
    fn use_item_on(&self, host: &mut dyn ServerHost, event: &mut UseItemOnEvent<'_>) -> Option<InteractionResult> {
        self.click(host, event.click.player, event.click.pos, event.click.hand)
    }
}

#[mod_api::horizon_part]
impl BlockEntityPart for Device {
    fn block_entity_on_load(&self, side: HostSide<'_>, event: &mut BlockEntityOnLoadEvent) {
        let HostSide::Server(host) = side else { return };
        let entity = event.entity;
        let Some(level) = entity.level(host) else { return };
        let Some(pos) = entity.position(host) else { return };
        let Some(data) = entity.data(host) else { return };
        let Some(Tag::Compound(legacy)) = data.get(&INVENTORY.into()) else { return };
        let Some(Tag::List(items)) = legacy.get(&"Items".into()) else { return };
        let loaded = match items.as_slice() {
            [] => None,
            [Tag::Compound(entry)] if matches!(entry.get(&"Slot".into()), Some(Tag::Int(0) | Tag::Byte(0))) => {
                let Some(module) = ItemStack::from_nbt(host, entry).filter(|stack| stack.item().id(host) == ITEM && stack.count() == 1)
                    else { return };
                Some(module)
            }
            _ => return,
        };
        let _: Result<(), ()> = host.transaction(|host, _| {
            if let Some(module) = loaded {
                match entity.item_slot(host, 0).map_err(|_| ())? {
                    None => put(host, level, pos, entity, Some(module))?,
                    Some(current) if current.is_stackable_with(&module) => {}
                    Some(_) => return Err(()),
                }
            }
            let latest = host.block_entity(level, pos).ok_or(())?;
            let mut stored = latest.data(host).ok_or(())?;
            if stored.remove(&INVENTORY.into()).is_some()
                && !matches!(latest.replace_data(host, stored), Ok(true))
            {
                return Err(());
            }
            Ok(())
        });
    }

    fn block_entity_update_tag(&self, event: &mut BlockEntityUpdateTagEvent<'_>) -> Option<Compound> {
        let display = event.entity.nbt.get(&DISPLAY.into()).cloned().unwrap_or(Tag::Int(-1));
        Some(Compound::from([(DISPLAY.into(), display)]))
    }

    fn block_entity_submit(&self, host: &dyn ClientHost, event: &mut BlockEntitySubmitEvent<'_>) {
        let Some(Tag::Int(active)) = event.entity.nbt.get(&DISPLAY.into()) else { return };
        if *active < 0 { return }
        let Some(stack) = mod_api::Identifier::parse(ITEM).ok().and_then(|id| host.item_key(&id))
            .and_then(|item| ItemStack::new(item, 1)) else { return };
        event.draw.push();
        event.draw.translate(self.center);
        if *active > 0 {
            event.draw.set_light(WORKING_LIGHT);
        } else if let Some(light) = self.light_sample
            .and_then(|direction| sample_render_light(host, offset(event.pos, direction))) {
            event.draw.set_light(light);
        }
        let _ = event.draw.item(&stack, mod_api::ItemDisplayContext::FirstPersonRightHand, None, 0);
        event.draw.pop();
        // Neighbor changes do not invalidate the SDK's retained draw list.
        if *active > 0 || self.light_sample.is_none() {
            event.draw.keep();
        }
    }

    fn block_entity_ticks(&self, _: &dyn Host, event: &mut BlockEntityTicksEvent<'_>) {
        event.ticks = self.reach > 0;
    }
    fn block_entity_tick(&self, host: &mut dyn ServerHost, event: &mut BlockEntityTickEvent<'_>) {
        let Some(level) = host.level(host.dimension()) else { return };
        for direction in self.outputs(host, level, event.pos) {
            let target_pos = offset(event.pos, direction);
            let side = Some(direction.opposite());
            // Java's ZPM push targets block entities. Cables can query the ring provider.
            if host.block_entity(level, target_pos).is_none() { continue }
            let internal = level.capability(host, &LONG_ENERGY, target_pos, side);
            let external = if internal.is_none() && EXTERNAL_EXTRACTION {
                level.capability(host, &ENERGY, target_pos, side)
            } else {
                None
            };
            if internal.is_none() && external.is_none() { continue }
            let Some(entity) = host.block_entity(level, event.pos) else { return };
            let Some(stack) = entity.item_slot(host, 0).ok().flatten() else { return };
            let limit = if internal.is_some() { self.reach } else { self.reach.min(i64::from(i32::MAX)) };
            let Some((_, available)) = debit(stack.clone(), limit, self.reach) else { return };
            let _: Result<(), ()> = host.transaction(|host, tx| {
                let accepted = if let Some(destination) = internal {
                    destination.insert(host, available, true)?
                } else if let Some(destination) = external {
                    i64::from(destination.insert(host, tx, available as u32))
                } else {
                    return Err(());
                };
                if accepted == 0 { return Ok(()) }
                if !(0..=available).contains(&accepted) { return Err(()) }
                let (stack, moved) = debit(stack, accepted, self.reach).ok_or(())?;
                if moved != accepted { return Err(()) }
                put(host, level, event.pos, entity, Some(stack))
            });
        }
    }
}
