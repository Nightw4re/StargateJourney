//! Powered processing machines with generated Java recipes, settings and tick rules.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, RwLock};

use mod_api::{
    AttachmentCodec, AttachmentType, BlockEntityPart, BlockEntityPartState, BlockEntityRef,
    BlockEntityTickEvent, BlockEntityTickReply,
    BlockEntityTicksEvent, BlockPart, BlockSide, ClientHost, Components, Compound, Direction, ENERGY as ENERGY_CAP,
    EnergyHandler, FLUIDS, FluidResource, FluidStack, Host, HostTransaction, ITEM_ENERGY,
    ITEM_FLUIDS, Ingredient, InteractionResult, ItemResource, ItemStack, LevelRef,
    MenuButtonEvent, MenuContainer, MenuPart, MenuSlotRulesEvent, ModContainer, Registrar, ResourceHandler, Screen,
    ScreenClickEvent, ScreenDrawEvent, ScreenEvent, ScreenTooltipEvent, ServerHost, Tag, Transaction,
    UseWithoutItemEvent, move_resources,
};
use mod_api::serde_json::Value;

use crate::energy::{EnergyStorage, TECH_ACCEPTS_ZERO_POINT};
use crate::milky_way::power::{LONG_ENERGY, LongEnergyReceiver};

#[path = "battery.rs"]
pub(crate) mod battery;
#[path = "machine_harvest.rs"]
pub(crate) mod harvest;
#[path = "machines_generated.rs"]
mod generated;
#[path = "crystallizers.rs"]
mod crystallizers;
#[path = "machine_tanks.rs"]
mod tank_ui;
#[allow(warnings)]
#[path = "machine_progress_rules.rs"]
mod rules;

use generated::{BUCKETS, ENERGY, FLUID_TANK_1, FLUID_TANK_2, INVENTORY_ORIGIN, MACHINES, PROGRESS, SLOT_POSITIONS, TANK_GUI};
pub(crate) use rules::MachineProgressRules;
use tank_ui::{MenuData, TankGui, TankWidget};

const MATERIAL: u32 = 0;
const INPUT_CONTAINER: u32 = 1;
const OUTPUT_CONTAINER: u32 = 2;
const FULL_CONTAINER: u32 = 3;
const EMPTY_CONTAINER: u32 = 4;
const POWER: u32 = 5;
const BUCKET_VOLUME: u32 = 1_000;
const EMPTY_BUCKET: &str = "minecraft:bucket";

struct MachineConfig {
    block: &'static str,
    recipe_type: &'static str,
    serializer: &'static str,
    texture: &'static str,
    capacity: u32,
    energy_receive: u32,
    energy_per_tick: u32,
    input_capacity: u32,
    output_capacity: u32,
    fluid_receive: u32,
    fluid_extract: u32,
    default_input_fluid: (&'static str, u32),
    default_output_fluid: (&'static str, u32),
    default_progress: i32,
}

impl MachineConfig {
    fn tank_capacity(&self, tank: Tank) -> u32 {
        match tank {
            Tank::Input => self.input_capacity,
            Tank::Output => self.output_capacity,
        }
    }
}

struct Recipe {
    ingredient: Ingredient,
    input: FluidStack,
    output: FluidStack,
    progress: i32,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Tank {
    Input,
    Output,
}

impl Tank {
    fn field(self) -> &'static str {
        match self {
            Self::Input => FLUID_TANK_1,
            Self::Output => FLUID_TANK_2,
        }
    }
}

#[derive(Clone, Copy)]
struct Machine(&'static MachineConfig);

type Tasks = Vec<(LevelRef, [i32; 3], Machine)>;
static TICKS: Mutex<Tasks> = Mutex::new(Vec::new());
static RECIPES: RwLock<Vec<(&str, Arc<[Recipe]>)>> = RwLock::new(Vec::new());
static RECIPES_DIRTY: AtomicBool = AtomicBool::new(true);

// Editing a Part attachment participates in the item/fluid transaction without
// reconstructing the block entity and invalidating menu storage on every tick.
static SAVED: AttachmentType<Compound> = AttachmentType {
    namespace: "sgjourney",
    name: "liquidizer",
    default: Compound::new,
    codec: Some(AttachmentCodec { encode: |data| Ok(data.clone()), decode: |data| Ok(data.clone()) }),
    copy_on_death: false,
    sync: false,
};

impl BlockEntityPartState for Machine {
    type Data = Compound;
    const DATA: &'static AttachmentType<Compound> = &SAVED;
}

pub(crate) fn component_types(event: &mut mod_api::ComponentTypesEvent<'_>) {
    crystallizers::component_types(event);
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    battery::register(registrar);
    crystallizers::register(registrar);
    for config in MACHINES {
        let machine = Machine(config);
        harvest::register(registrar, config.block);
        let key = registrar.block_key(config.block);
        let kind = registrar.block_entity_type(config.block).blocks(&[config.block]).build();
        registrar.register_recipe_type(config.recipe_type);
        registrar.register_raw_recipe_serializer(config.serializer, config.recipe_type);
        registrar.block_container(&key, ModContainer {
            slots: SLOT_POSITIONS.len(),
            faces: container_faces(&generated::AUTOMATION_FACES),
            inputs: vec![0, 1, 2],
            outputs: vec![0, 1, 2, 3, 4],
            menu: Some(config.block.to_owned()),
        });
        // This part owns the saved data; no parallel default buffer or tanks.
        registrar.block_entity_capability(&ENERGY_CAP, &kind, move |_, side| {
            Some(Box::new(Buffer { side, machine }))
        });
        registrar.block_entity_capability(&LONG_ENERGY, &kind, move |_, side| {
            Some(Box::new(Buffer { side, machine }))
        });
        registrar.block_entity_capability(&FLUIDS, &kind, move |_, side| {
            Some(Box::new(Port {
                side, machine,
                tank: if side.side == Some(Direction::Down) { Tank::Output } else { Tank::Input },
                input_validator: Machine::input_allowed,
            }))
        });
        registrar.block_entity_capability_before_game(&mod_api::ITEMS, &kind, |host, side| {
            let state = side.level.block_state(host, side.pos).and_then(|state| host.block_state_string(state));
            let facing = state.as_deref().and_then(facing_property).unwrap_or("north");
            Some(Box::new(Automation {
                side,
                slots: automation_slots(&generated::AUTOMATION_FACES, facing, side.side),
                limits: generated::AUTOMATION_LIMITS,
            }))
        });
        registrar.block_part(key, OpenLiquidizer);
        registrar.menu_part(config.block, LiquidizerSlots);
        if let Err(error) = registrar.block_entity_part_with_state(&kind, machine) {
            eprintln!("[StargateJourney] Liquidizer block entity part failed: {error:?}");
        }
    }
}

pub(crate) fn invalidate_recipes() {
    RECIPES_DIRTY.store(true, Ordering::Release);
}

fn reload_recipes(host: &dyn ServerHost) {
    crystallizers::tags_updated(host);
    let parsed = MACHINES.iter().map(|config| (config.recipe_type,
        host.recipes_of_type(config.recipe_type).iter().filter_map(|recipe| {
            let parsed = decode_recipe(host, config, &recipe.json);
            if parsed.is_none() {
                eprintln!("[StargateJourney] Liquidizer recipe {} has unsupported ingredients or fluid data", recipe.id);
            }
            parsed
        }).collect::<Vec<_>>().into()
    )).collect();
    *RECIPES.write().unwrap_or_else(|error| error.into_inner()) = parsed;
}

pub(crate) fn clear() {
    harvest::clear();
    crystallizers::clear();
    TICKS.lock().unwrap_or_else(|error| error.into_inner()).clear();
    RECIPES.write().unwrap_or_else(|error| error.into_inner()).clear();
    invalidate_recipes();
}

pub(crate) fn tick(host: &mut dyn ServerHost, level: LevelRef) {
    harvest::expire(level);
    // The pinned SDK resolves fluid keys only while the level is running.
    if RECIPES_DIRTY.swap(false, Ordering::AcqRel) {
        reload_recipes(host);
    }
    crystallizers::tick(host, level);
    let tasks = {
        let mut queued = TICKS.lock().unwrap_or_else(|error| error.into_inner());
        let old = std::mem::take(&mut *queued);
        let (ready, waiting) = old.into_iter().partition::<Vec<_>, _>(|(world, _, _)| *world == level);
        *queued = waiting;
        ready
    };
    for (_, pos, machine) in tasks {
        if let Some(entity) = host.block_entity(level, pos) {
            machine.process(host, entity, level, pos);
        }
    }
}

fn decode_recipe(host: &dyn Host, config: &MachineConfig, recipe: &Value) -> Option<Recipe> {
    let ingredient = recipe.get("ingredient")?;
    let normalized = if let Some(item) = ingredient.get("item").and_then(Value::as_str) {
        Value::String(item.to_owned())
    } else if let Some(tag) = ingredient.get("tag").and_then(Value::as_str) {
        Value::String(format!("#{tag}"))
    } else {
        ingredient.clone()
    };
    Some(Recipe {
        ingredient: host.recipe_ingredient(&normalized.to_string()).ok()??,
        input: fluid_recipe(host, recipe.get("input_fluid"), config.default_input_fluid)?,
        output: fluid_recipe(host, recipe.get("output_fluid"), config.default_output_fluid)?,
        progress: match recipe.get("progress") {
            Some(value) => i32::try_from(value.as_i64()?).ok()?,
            None => config.default_progress,
        },
    })
}

fn fluid_recipe(host: &dyn Host, data: Option<&Value>, default: (&str, u32)) -> Option<FluidStack> {
    let (id, amount) = if let Some(data) = data {
        let data = data.as_object()?;
        if data.keys().any(|key| key != "id" && key != "amount") {
            return None;
        }
        let amount = data.get("amount").map_or(Some(1), Value::as_u64)?;
        (data.get("id")?.as_str()?, u32::try_from(amount).ok()?)
    } else {
        default
    };
    if amount == 0 || amount > i32::MAX as u32 {
        return None;
    }
    Some(FluidStack::new(host.fluid_key(id)?, amount))
}

fn number(nbt: &Compound, key: &str) -> i64 {
    match nbt.get(&key.into()) {
        Some(Tag::Int(value)) => i64::from(*value),
        Some(Tag::Long(value)) => *value,
        _ => 0,
    }
}

fn fluid(host: &dyn Host, nbt: &Compound, tank: Tank) -> Option<FluidStack> {
    let Some(Tag::Compound(data)) = nbt.get(&tank.field().into()) else { return None };
    let Some(Tag::String(id)) = data.get(&"id".into()) else { return None };
    let amount = u32::try_from(number(data, "amount")).ok().filter(|&amount| amount > 0)?;
    let mut stack = FluidStack::new(host.fluid_key(&id.to_string_lossy())?, amount);
    if let Some(Tag::Compound(components)) = data.get(&"components".into()) {
        stack.components = Some(Box::new(Components::from(components.clone())));
    }
    Some(stack)
}

fn put_fluid(host: &dyn Host, nbt: &mut Compound, tank: Tank, stack: Option<&FluidStack>) -> Result<(), ()> {
    let Some(stack) = stack.filter(|stack| stack.amount != 0) else {
        nbt.remove(&tank.field().into());
        return Ok(());
    };
    let key = stack.key().ok_or(())?;
    let mut data = Compound::from([
        ("id".into(), Tag::String(key.id(host).as_str().into())),
        ("amount".into(), Tag::Int(i32::try_from(stack.amount).map_err(|_| ())?)),
    ]);
    if let Some(components) = &stack.components {
        data.insert("components".into(), Tag::Compound(components.as_nbt().clone()));
    }
    nbt.insert(tank.field().into(), Tag::Compound(data));
    Ok(())
}

struct Buffer {
    side: BlockSide,
    machine: Machine,
}

impl EnergyHandler for Buffer {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 {
        host.block_entity(self.side.level, self.side.pos).and_then(|entity| Machine::state(host, entity).ok())
            .map_or(0, |data| number(&data, ENERGY).clamp(0, i64::from(self.machine.0.capacity)) as u32)
    }

    fn capacity(&self, _: &mut dyn ServerHost) -> u32 {
        self.machine.0.capacity
    }

    fn insert(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        LongEnergyReceiver::insert(self, host, i64::from(amount.min(i32::MAX as u32)), false)
            .unwrap_or(0) as u32
    }

    fn extract(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 {
        0
    }
}

impl LongEnergyReceiver for Buffer {
    fn insert(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        if amount <= 0 || zero_point && !TECH_ACCEPTS_ZERO_POINT {
            return Ok(0);
        }
        let entity = host.block_entity(self.side.level, self.side.pos).ok_or(())?;
        let config = self.machine.0;
        Machine::edit_state(host, entity, |_, data| {
            let buffer = EnergyStorage {
                stored: number(data, ENERGY),
                capacity: i64::from(config.capacity),
                max_receive: i64::from(config.energy_receive),
                max_extract: 0,
            };
            let received = buffer.receive(amount);
            if received.moved > 0 {
                data.insert(ENERGY.into(), Tag::Long(received.stored_after));
            }
            received.moved
        }).map_err(|_| ())
    }
}

struct Port {
    side: BlockSide,
    machine: Machine,
    tank: Tank,
    input_validator: fn(Machine, &FluidResource) -> bool,
}

impl Port {
    fn held(&self, host: &dyn Host) -> Option<FluidStack> {
        let entity = host.block_entity(self.side.level, self.side.pos)?;
        fluid(host, &Machine::state(host, entity).ok()?, self.tank)
    }

    fn maximum(&self) -> u32 {
        self.machine.0.tank_capacity(self.tank)
    }

    fn replace(&self, host: &mut dyn ServerHost, stack: &FluidStack, moved: u32) -> u32 {
        let Some(entity) = host.block_entity(self.side.level, self.side.pos) else { return 0 };
        let result = Machine::edit_state(host, entity, |host, data| {
            put_fluid(host, data, self.tank, Some(stack))
        });
        if matches!(result, Ok(Ok(()))) {
            moved
        } else {
            0
        }
    }
}

impl ResourceHandler<FluidResource> for Port {
    fn size(&self, _: &mut dyn ServerHost) -> usize { 1 }

    fn resource(&self, host: &mut dyn ServerHost, index: usize) -> Option<FluidResource> {
        self.held(host).filter(|_| index == 0).as_ref().map(FluidResource::of)
    }

    fn amount(&self, host: &mut dyn ServerHost, index: usize) -> u32 {
        self.held(host).filter(|_| index == 0).map_or(0, |stack| stack.amount)
    }

    fn capacity(&self, _: &mut dyn ServerHost, index: usize, _: &FluidResource) -> u32 {
        if index == 0 { self.maximum() } else { 0 }
    }

    fn is_valid(&self, _: &mut dyn ServerHost, index: usize, resource: &FluidResource) -> bool {
        index == 0 && (self.tank == Tank::Output || (self.input_validator)(self.machine, resource))
    }

    fn insert(&self, host: &mut dyn ServerHost, _: &Transaction, index: usize,
              resource: &FluidResource, amount: u32) -> u32 {
        if !self.is_valid(host, index, resource) {
            return 0;
        }
        let held = self.held(host);
        if held.as_ref().is_some_and(|stack| !resource.matches(stack)) {
            return 0;
        }
        let stored = held.map_or(0, |stack| stack.amount);
        let moved = amount.min(self.maximum().saturating_sub(stored));
        if moved == 0 { 0 } else { self.replace(host, &resource.to_stack(stored + moved), moved) }
    }

    fn extract(&self, host: &mut dyn ServerHost, _: &Transaction, index: usize,
               resource: &FluidResource, amount: u32) -> u32 {
        let Some(held) = self.held(host).filter(|stack| index == 0 && resource.matches(stack)) else { return 0 };
        let moved = amount.min(held.amount);
        if moved == 0 { 0 } else { self.replace(host, &held.with_amount(held.amount - moved), moved) }
    }
}

impl Machine {
    fn input_allowed(self, resource: &FluidResource) -> bool {
        let recipes = RECIPES.read().unwrap_or_else(|error| error.into_inner());
        recipes.iter().find(|(kind, _)| *kind == self.0.recipe_type).is_some_and(|(_, recipes)| {
            recipes.iter().any(|recipe| recipe.input.fluid == *resource.fluid())
        })
    }

    fn port(self, level: LevelRef, pos: [i32; 3], tank: Tank) -> Port {
        Port { side: BlockSide { level, pos, side: None }, machine: self, tank,
            input_validator: Machine::input_allowed }
    }

    fn process(self, host: &mut dyn ServerHost, entity: BlockEntityRef, level: LevelRef, pos: [i32; 3]) {
        let input = self.port(level, pos, Tank::Input);
        let output = self.port(level, pos, Tank::Output);
        self.container_transfer(host, entity, &input);
        dump_container(host, entity, INPUT_CONTAINER, EMPTY_CONTAINER, false);
        self.charge(host, entity, level, pos, POWER);
        let total = self.progress(host, entity);
        self.container_transfer(host, entity, &output);
        dump_container(host, entity, OUTPUT_CONTAINER, FULL_CONTAINER, true);
        self.output_below(host, level, pos, &output);
        tank_ui::publish(host, entity, total);
    }

    fn output_below(self, host: &mut dyn ServerHost, level: LevelRef, pos: [i32; 3], output: &Port) {
        let [x, y, z] = pos;
        let Some(y) = y.checked_sub(1) else { return };
        let below = [x, y, z];
        if output.held(host).is_none() || host.block_entity(level, below).is_none() {
            return;
        }
        let Some(from) = level.capability(host, &FLUIDS, pos, Some(Direction::Down)) else { return };
        let Some(to) = level.capability(host, &FLUIDS, below, Some(Direction::Up)) else { return };
        let _: Result<(), ()> = host.transaction(|host, tx| {
            move_resources(host, &from, &to, |_| true, self.0.fluid_extract, tx).map_err(|_| ())?;
            Ok(())
        });
    }

    fn charge(self, host: &mut dyn ServerHost, entity: BlockEntityRef, level: LevelRef, pos: [i32; 3], slot: u32) {
        let Some(stack) = entity.item_slot(host, slot).ok().flatten() else { return };
        let Some(destination) = level.capability(host, &ENERGY_CAP, pos, None) else { return };
        let room = self.0.capacity.saturating_sub(destination.amount(host));
        if room == 0 {
            return;
        }
        let _: Result<(), ()> = host.transaction(|host, tx| {
            let scratch = host.scratch_slots(tx, stack).map_err(|_| ())?.ok_or(())?;
            let source = scratch.capability(host, &ITEM_ENERGY).ok_or(())?;
            // The Power Cell can extract energy from its vial with a zero buffer.
            // Horizon's move_energy would cap the request by its reported buffer.
            let requested = room.min(self.0.energy_receive);
            let extracted = source.extract(host, tx, requested);
            if extracted == 0 {
                return Ok(());
            }
            if extracted > requested || destination.insert(host, tx, extracted) != extracted {
                return Err(());
            }
            let (modified, spill) = host.scratch_take_slots(tx, &scratch).ok_or(())?;
            if spill.is_some() {
                return Err(());
            }
            entity.set_item_slot(host, tx, slot, modified).map_err(|_| ())?;
            Ok(())
        });
    }

    fn progress(self, host: &mut dyn ServerHost, entity: BlockEntityRef) -> i32 {
        let Ok(mut data) = Machine::state(host, entity) else { return self.0.default_progress };
        let Ok(item) = entity.item_slot(host, MATERIAL) else { return self.0.default_progress };
        let input = fluid(host, &data, Tank::Input);
        let output = fluid(host, &data, Tank::Output);
        let energy = number(&data, ENERGY);
        let progress = number(&data, PROGRESS) as i32;
        let candidates = RECIPES.read().unwrap_or_else(|error| error.into_inner())
            .iter().find(|(kind, _)| *kind == self.0.recipe_type).map(|(_, recipes)| Arc::clone(recipes));
        let recipe = item.as_ref().zip(input.as_ref()).and_then(|(stack, input)| {
            candidates.as_ref()?.iter().find(|recipe| {
                input.fluid == recipe.input.fluid && input.amount >= recipe.input.amount
                    && recipe.ingredient.test(host, stack)
            })
        });
        let output_fits = recipe.is_some_and(|recipe| can_output(output.as_ref(), &recipe.output, self.0.output_capacity));
        let total = recipe.map_or(self.0.default_progress, |recipe| recipe.progress);
        let action = MachineProgressRules::action(
            recipe.is_some(), output_fits, progress, total, energy >= i64::from(self.0.energy_per_tick),
        );
        let output_amount = output.as_ref().map_or(0, |stack| stack.amount);
        let _: Result<(), ()> = host.transaction(|host, tx| {
            match action {
                0 if progress != 0 => {
                    data.insert(PROGRESS.into(), Tag::Int(0));
                }
                2 => {
                    data.insert(ENERGY.into(), Tag::Long(energy - i64::from(self.0.energy_per_tick)));
                    data.insert(PROGRESS.into(), Tag::Int(progress + 1));
                }
                3 => {
                    let recipe = recipe.ok_or(())?;
                    let input = input.as_ref().ok_or(())?;
                    // Exact payload matching in the tank prevents committing
                    // a recipe after a component-sensitive drain would fail.
                    if !input.same_fluid_same_components(&recipe.input) {
                        return Ok(());
                    }
                    let left = input.with_amount(input.amount - recipe.input.amount);
                    let produced = recipe.output.with_amount(output_amount + recipe.output.amount);
                    put_fluid(host, &mut data, Tank::Input, Some(&left))?;
                    put_fluid(host, &mut data, Tank::Output, Some(&produced))?;
                    data.insert(PROGRESS.into(), Tag::Int(0));
                    let mut stack = item.clone().ok_or(())?;
                    let count = stack.count();
                    let left_item = if count == 1 { None } else {
                        stack.set_count(count - 1).map_err(|_| ())?;
                        Some(stack)
                    };
                    if !entity.set_item_slot(host, tx, MATERIAL, left_item).map_err(|_| ())? {
                        return Err(());
                    }
                }
                _ => {}
            }
            if action == 2 || action == 3 || (action == 0 && progress != 0) {
                Machine::edit_state(host, entity, |_, saved| *saved = data).map_err(|_| ())?;
            }
            Ok(())
        });
        total
    }

    fn container_transfer(self, host: &mut dyn ServerHost, entity: BlockEntityRef, port: &Port) {
        let (slot, limit) = match port.tank {
            Tank::Input => (INPUT_CONTAINER, self.0.fluid_receive),
            Tank::Output => (OUTPUT_CONTAINER, self.0.fluid_extract),
        };
        container_slot_transfer(host, entity, port, slot, limit);
    }
}

fn container_slot_transfer(
    host: &mut dyn ServerHost, entity: BlockEntityRef, port: &Port, slot: u32, limit: u32,
) {
        let Some(stack) = entity.item_slot(host, slot).ok().flatten().filter(|stack| stack.count() == 1)
            else { return };
        let _: Result<(), ()> = host.transaction(|host, tx| {
            if let Some(result) = bucket_transfer(host, tx, port, &stack, limit) {
                let Some(changed) = result? else { return Ok(()) };
                entity.set_item_slot(host, tx, slot, Some(changed)).map_err(|_| ())?;
                return Ok(());
            }
            let scratch = host.scratch_slots(tx, stack).map_err(|_| ())?.ok_or(())?;
            let item = scratch.capability(host, &ITEM_FLUIDS).ok_or(())?;
            let moved = match port.tank {
                Tank::Input => transfer(host, &*item, port, limit),
                Tank::Output => transfer(host, port, &*item, limit),
            };
            if moved == 0 {
                return Ok(());
            }
            let (changed, spill) = host.scratch_take_slots(tx, &scratch).ok_or(())?;
            if spill.is_some() {
                return Err(());
            }
            entity.set_item_slot(host, tx, slot, changed).map_err(|_| ())?;
            Ok(())
        });
}

fn can_output(held: Option<&FluidStack>, output: &FluidStack, capacity: u32) -> bool {
    held.is_none_or(|stack| stack.same_fluid_same_components(output))
        && output.amount <= capacity.saturating_sub(held.map_or(0, |stack| stack.amount))
}

fn transfer(
    host: &mut dyn ServerHost, source: &dyn ResourceHandler<FluidResource>,
    target: &dyn ResourceHandler<FluidResource>, limit: u32,
) -> u32 {
    let Some(resource) = source.resource(host, 0) else { return 0 };
    let first = limit.min(source.amount(host, 0));
    let attempt = |host: &mut dyn ServerHost, ask| host.transaction(|host, tx| {
        let removed = source.extract(host, tx, 0, &resource, ask);
        if removed == 0 || removed > ask {
            return Err(0);
        }
        let added = target.insert(host, tx, 0, &resource, removed);
        if added == removed { Ok(added) } else if added < removed { Err(added) } else { Err(0) }
    });
    match attempt(host, first) {
        Ok(amount) => amount,
        Err(next) if next > 0 && next < first => attempt(host, next).unwrap_or(0),
        Err(_) => 0,
    }
}

fn make_item(host: &dyn Host, id: &str) -> Option<ItemStack> {
    ItemStack::new(host.item_key(&mod_api::Identifier::parse(id).ok()?)?, 1)
}

fn bucket_transfer(
    host: &mut dyn ServerHost, tx: &Transaction, port: &Port, stack: &ItemStack, limit: u32,
) -> Option<Result<Option<ItemStack>, ()>> {
    let id = stack.item().id(host);
    let (taking, fluid, result) = match port.tank {
        Tank::Input => {
            let (_, fluid) = BUCKETS.iter().find(|(bucket, _)| id == *bucket)?;
            (false, FluidResource::of(&FluidStack::new(host.fluid_key(fluid)?, BUCKET_VOLUME)), EMPTY_BUCKET)
        }
        Tank::Output if id == EMPTY_BUCKET => {
            let held = port.held(host)?;
            let fluid = held.key()?.id(host);
            let (bucket, _) = BUCKETS.iter().find(|(_, candidate)| fluid == *candidate)?;
            if held.has_components() {
                return Some(Ok(None));
            }
            (true, FluidResource::of(&held), *bucket)
        }
        _ => return None,
    };
    if limit < BUCKET_VOLUME {
        return Some(Ok(None));
    }
    let Some(result) = make_item(host, result) else { return Some(Err(())) };
    let moved = if taking {
        port.extract(host, tx, 0, &fluid, BUCKET_VOLUME)
    } else {
        port.insert(host, tx, 0, &fluid, BUCKET_VOLUME)
    };
    // Refuse a partial bucket and let the surrounding transaction restore the tank.
    Some(match moved {
        0 => Ok(None),
        BUCKET_VOLUME => Ok(Some(result)),
        _ => Err(()),
    })
}

fn dump_container(host: &mut dyn ServerHost, entity: BlockEntityRef, from: u32, to: u32, full: bool) {
    let Some(stack) = entity.item_slot(host, from).ok().flatten() else { return };
    let _: Result<(), ()> = host.transaction(|host, tx| {
        let id = stack.item().id(host);
        let (should_dump, fluid_handler) = if id == EMPTY_BUCKET {
            (!full, true)
        } else if BUCKETS.iter().any(|(bucket, _)| *bucket == id) {
            (full, true)
        } else {
            let scratch = host.scratch_slots(tx, stack.clone()).map_err(|_| ())?.ok_or(())?;
            let cap = scratch.capability(host, &ITEM_FLUIDS);
            match cap {
                Some(cap) if full => (cap.resource(host, 0).is_some_and(|resource| {
                    cap.amount(host, 0) >= cap.capacity(host, 0, &resource)
                }), true),
                Some(cap) => (cap.resource(host, 0).is_none(), true),
                None => (true, false),
            }
        };
        if !should_dump {
            return Ok(());
        }
        let existing = entity.item_slot(host, to).map_err(|_| ())?;
        if existing.as_ref().is_some_and(|held| !ItemResource::of(&stack).matches(held)) {
            return Ok(());
        }
        let max_count = stack.components().and_then(|components| {
            let patch=components.as_nbt();
            match patch.get(&"minecraft:max_stack_size".into()) {
                Some(Tag::Int(limit)) => u32::try_from(*limit).ok(),
                _ if patch.contains_key(&"!minecraft:max_stack_size".into()) => Some(1),
                _ => None,
            }
        }).or_else(|| host.max_stack_size(stack.item())).unwrap_or(1);
        let Some((remaining, total)) = generated::dump_counts(stack.count(),
            existing.as_ref().map_or(0, ItemStack::count), max_count, fluid_handler) else {
            return Ok(());
        };
        let mut result = stack.clone();
        result.set_count(total).map_err(|_| ())?;
        let remainder = if remaining == 0 { None } else {
            let mut source = stack;
            source.set_count(remaining).map_err(|_| ())?;
            Some(source)
        };
        if !entity.set_item_slot(host, tx, to, Some(result)).map_err(|_| ())?
            || !entity.set_item_slot(host, tx, from, remainder).map_err(|_| ())?
        {
            return Err(());
        }
        Ok(())
    });
}

struct OpenLiquidizer;

#[mod_api::horizon_part]
impl BlockPart for OpenLiquidizer {
    fn on_block_exploded(&self,host:&mut dyn ServerHost,event:&mut mod_api::OnBlockExplodedEvent<'_>) {
        harvest::exploded(host,event);
    }

    fn on_destroyed_by_player(&self, host: &mut dyn ServerHost, event: &mut mod_api::OnDestroyedByPlayerEvent<'_>) -> Option<bool> {
        harvest::remove(host, event)
    }

    fn use_without_item(&self, host: &mut dyn ServerHost, event: &mut UseWithoutItemEvent<'_>)
        -> Option<InteractionResult>
    {
        open_machine_menu(host, event, SLOT_POSITIONS.len())
    }
}

pub(crate) fn open_machine_menu(
    host: &mut dyn ServerHost, event: &UseWithoutItemEvent<'_>, slots: usize,
) -> Option<InteractionResult> {
        let level = host.level(host.dimension())?;
        let entity = host.block_entity(level, event.click.pos)?;
        let player = host.player(event.click.player)?;
        let last = (slots - 1) as u32;
        if matches!(entity.item_slot(host, last), Ok(None)) {
            // Populate the native sparse slot backing before publishing its menu.
            let initialized: Result<(), ()> = host.transaction(|host, tx| {
                let seed = make_item(host, "minecraft:paper").ok_or(())?;
                if !entity.set_item_slot(host, tx, last, Some(seed)).map_err(|_| ())?
                    || !entity.set_item_slot(host, tx, last, None).map_err(|_| ())?
                {
                    return Err(());
                }
                Ok(())
            });
            initialized.ok()?;
        }
        player.open_menu(host, entity).ok()?.then_some(InteractionResult::SuccessServer)
}

#[mod_api::horizon_part]
impl BlockPart for Machine {}

#[mod_api::horizon_part]
impl BlockEntityPart for Machine {
    fn block_entity_ticks(&self, _: &dyn Host, event: &mut BlockEntityTicksEvent<'_>) {
        event.ticks = true;
    }

    fn block_entity_tick(&self, host: &mut dyn ServerHost, event: &mut BlockEntityTickEvent<'_>) {
        *event.reply = BlockEntityTickReply::Unchanged;
        if let Some(level) = host.level(host.dimension()) {
            TICKS.lock().unwrap_or_else(|error| error.into_inner()).push((level, event.pos, *self));
        }
    }

    fn screen(&self, _: &dyn Host, _: &mut ScreenEvent<'_>) -> Option<Screen> {
        Some(Screen {
            width: 176.0,
            height: 166.0,
            slots: SLOT_POSITIONS.into_iter().map(Some).collect(),
            inventory_x: INVENTORY_ORIGIN[0],
            inventory_y: INVENTORY_ORIGIN[1],
            own_background: true,
            ..Default::default()
        })
    }

    fn screen_draw(&self, host: &dyn ClientHost, event: &mut ScreenDrawEvent<'_>) {
        let [left, top] = event.origin;
        event.draw.sprite(self.0.texture, [0.0, 0.0, 176.0, 166.0], [left, top, 176.0, 166.0], None);
        let data = MenuData::decode(event.data);
        TANK_GUI.draw(host, event, self.0, data.as_ref());
        let Some(data) = data else { return };
        let energy = fraction(data.energy, self.0.capacity as i32, 52.0);
        let progress = fraction(data.progress, data.total, 36.0);
        if energy > 0.0 {
            event.draw.sprite(self.0.texture, [176.0, 52.0 - energy, 6.0, energy],
                [left + 162.0, top + 69.0 - energy, 6.0, energy], None);
        }
        if progress > 0.0 {
            event.draw.sprite(self.0.texture, [0.0, 166.0, progress, 8.0],
                [left + 52.0, top + 40.0, progress, 8.0], None);
        }
    }

    fn screen_tooltip(&self, host: &dyn ClientHost, event: &mut ScreenTooltipEvent<'_>) {
        TANK_GUI.tooltip(host, event, self.0);
    }

    fn screen_click(&self, _: &dyn ClientHost, event: &mut ScreenClickEvent<'_>) -> Option<i32> {
        TANK_GUI.click(event)
    }

    fn menu_button(&self, host: &mut dyn ServerHost, event: &mut MenuButtonEvent<'_>) {
        TANK_GUI.dump(host, event);
    }
}

fn fraction(value: i32, total: i32, size: f32) -> f32 {
    if total <= 0 { 0.0 } else { (value as f32 / total as f32).clamp(0.0, 1.0).mul_add(size, 0.0).round() }
}

struct LiquidizerSlots;

#[mod_api::horizon_part]
impl MenuPart for LiquidizerSlots {
    fn menu_slot_rules(&self, host: &dyn Host, event: &mut MenuSlotRulesEvent<'_>) {
        if event.container != MenuContainer::Main || event.slot >= SLOT_POSITIONS.len() {
            return;
        }
        let id = event.stack.item().id(host);
        let valid = match event.slot as u32 {
            INPUT_CONTAINER | OUTPUT_CONTAINER => {
                event.max_stack = event.max_stack.min(1);
                matches!(id.as_str(),
                    "minecraft:bucket" | "minecraft:lava_bucket" | "minecraft:water_bucket"
                    | "sgjourney:vial" | "sgjourney:naquadah_power_cell")
                    || BUCKETS.iter().any(|(bucket, _)| *bucket == id)
            }
            FULL_CONTAINER | EMPTY_CONTAINER => false,
            POWER => {
                event.max_stack = event.max_stack.min(1);
                matches!(id.as_str(), "sgjourney:naquadah_power_cell" | "sgjourney:energy_crystal"
                    | "sgjourney:advanced_energy_crystal" | "sgjourney:zero_point_module")
            }
            _ => true,
        };
        event.may_place &= valid;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generated_java_progress_pauses_charges_each_tick_and_completes_next_tick() {
        let total = MACHINES[0].default_progress;
        let per_tick = MACHINES[0].energy_per_tick;
        let mut progress = 0;
        let mut energy = per_tick * total as u32;
        for _ in 0..total {
            assert_eq!(MachineProgressRules::action(true, true, progress, total, energy >= per_tick), 2);
            energy -= per_tick;
            progress += 1;
        }
        assert_eq!(energy, 0);
        assert_eq!(MachineProgressRules::action(true, true, progress, total, false), 3);
        assert_eq!(MachineProgressRules::action(true, true, progress - 1, total, false), 1);
        assert_eq!(MachineProgressRules::action(true, false, progress, total, true), 0);
        assert_eq!(MachineProgressRules::action(false, true, progress, total, true), 0);
    }

}

fn facing_property(state: &str) -> Option<&str> {
    state.split_once('[')?.1.strip_suffix(']')?.split(',')
        .find_map(|property| property.strip_prefix("facing="))
}

fn container_faces(faces: &[&'static [u32]; 5]) -> [Vec<usize>; 6] {
    use Direction::{Down, East, North, South, Up, West};
    [Down, Up, North, South, West, East].map(|side| {
        automation_slots(faces, "north", Some(side)).iter().map(|&slot| slot as usize).collect()
    })
}

fn automation_slots(faces: &[&'static [u32]; 5], facing: &str, side: Option<Direction>) -> &'static [u32] {
    use Direction::{Down, East, North, South, Up, West};
    let (clockwise, counter_clockwise) = match facing {
        "north" => (East, West),
        "east" => (South, North),
        "south" => (West, East),
        "west" => (North, South),
        _ => (East, West),
    };
    match side {
        Some(Up) => faces[1],
        Some(Down) => faces[0],
        Some(side) if side == clockwise => faces[2],
        Some(side) if side == counter_clockwise => faces[3],
        _ => faces[4],
    }
}

struct Automation {
    side: BlockSide,
    slots: &'static [u32],
    limits: &'static [(u32, bool)],
}

impl Automation {
    fn slot(&self, host: &dyn Host, index: usize) -> Option<(BlockEntityRef, u32)> {
        Some((host.block_entity(self.side.level, self.side.pos)?, *self.slots.get(index)?))
    }
}

impl ResourceHandler<ItemResource> for Automation {
    fn size(&self, _: &mut dyn ServerHost) -> usize {
        self.slots.len()
    }

    fn resource(&self, host: &mut dyn ServerHost, index: usize) -> Option<ItemResource> {
        let (entity, slot) = self.slot(host, index)?;
        entity.item_slot(host, slot).ok().flatten().as_ref().map(ItemResource::of)
    }

    fn amount(&self, host: &mut dyn ServerHost, index: usize) -> u32 {
        self.slot(host, index).and_then(|(entity, slot)| entity.item_slot(host, slot).ok().flatten())
            .map_or(0, |stack| stack.count())
    }

    fn capacity(&self, host: &mut dyn ServerHost, index: usize, resource: &ItemResource) -> u32 {
        let Some((limit, needs_fluid)) = self.slots.get(index).and_then(|&slot| self.limits.get(slot as usize)) else {
            return 0;
        };
        let item = resource.item().id(host);
        if *needs_fluid && item != EMPTY_BUCKET && !BUCKETS.iter().any(|(bucket, _)| item == *bucket) {
            let Some(stack) = resource.to_stack(1) else { return 0 };
            let supported: Result<bool, ()> = host.transaction(|host, tx| {
                let scratch = host.scratch_slots(tx, stack).map_err(|_| ())?.ok_or(())?;
                Ok(scratch.capability(host, &ITEM_FLUIDS).is_some())
            });
            if supported != Ok(true) { return 0; }
        }
        host.max_stack_size(resource.item()).unwrap_or(0).min(*limit)
    }

    fn insert(&self, host: &mut dyn ServerHost, tx: &Transaction, index: usize,
              resource: &ItemResource, amount: u32) -> u32 {
        let Some((entity, slot)) = self.slot(host, index) else { return 0 };
        let Ok(existing) = entity.item_slot(host, slot) else { return 0 };
        if existing.as_ref().is_some_and(|stack| !resource.matches(stack)) {
            return 0;
        }
        let held = existing.as_ref().map_or(0, ItemStack::count);
        let moved = amount.min(self.capacity(host, index, resource).saturating_sub(held));
        if moved == 0 {
            return 0;
        }
        let Some(stack) = resource.to_stack(held + moved) else { return 0 };
        if matches!(entity.set_item_slot(host, tx, slot, Some(stack)), Ok(true)) { moved } else { 0 }
    }

    fn extract(&self, host: &mut dyn ServerHost, tx: &Transaction, index: usize,
               resource: &ItemResource, amount: u32) -> u32 {
        let Some((entity, slot)) = self.slot(host, index) else { return 0 };
        let Ok(Some(stack)) = entity.item_slot(host, slot) else { return 0 };
        if !resource.matches(&stack) {
            return 0;
        }
        let moved = amount.min(stack.count());
        if moved == 0 {
            return 0;
        }
        let left = stack.count() - moved;
        let keep = resource.to_stack(left);
        if matches!(entity.set_item_slot(host, tx, slot, keep), Ok(true)) { moved } else { 0 }
    }
}
