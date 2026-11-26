//! Crystallizer-specific recipe matching and atomic item output.

use super::{
    AttachmentType, BlockEntityPartState, Buffer, Compound, ENERGY, ENERGY_CAP, FLUIDS, FluidResource, LONG_ENERGY,
    FluidStack, Host, HostTransaction, Machine, MachineConfig, MachineProgressRules,
    ModContainer, PROGRESS, Port, SAVED, Tank, Value, container_slot_transfer,
    dump_container, fluid, fluid_recipe, fraction, number, open_machine_menu, put_fluid,
    tank_ui, MenuData, TankGui, TankWidget,
};
use std::sync::{Arc, Mutex, RwLock};

use mod_api::{
    BlockEntityPart, BlockEntityRef, BlockEntityTickEvent, BlockEntityTickReply, BlockEntityTicksEvent,
    BlockPart, BlockSide, BlockState, ClientHost, ComponentId, ComponentTypesEvent,
    ITEMS, Ingredient, InteractionResult, ItemResource, ItemStack, LevelHost, LevelRef,
    MenuButtonEvent, MenuContainer, MenuPart, MenuSlotRulesEvent, Registrar, Screen,
    ScreenClickEvent, ScreenDrawEvent, ScreenEvent, ScreenTooltipEvent, ServerHost, StateForPlacementEvent, Tag,
    UseWithoutItemEvent,
};

#[path = "crystallizers_generated.rs"]
mod generated;
use generated::*;

const INGREDIENTS: [u32; 3] = [0, 1, 2];
const RESULT: u32 = 3;
const EMPTY_CONTAINER: u32 = 4;
const INPUT_CONTAINER: u32 = 5;
const POWER: u32 = 6;

#[derive(Clone, Copy)]
struct Crystallizer(Machine);

struct Input {
    ingredient: Ingredient,
    amount: u32,
    deplete: bool,
}

struct Recipe {
    inputs: [Input; 3],
    fluid: FluidStack,
    // Java applies retained energy to its recipe result before returning a copy.
    result: Mutex<ItemStack>,
    progress: i32,
}

type Pending = Vec<(LevelRef, [i32; 3], Crystallizer)>;
static TICKS: Mutex<Pending> = Mutex::new(Vec::new());
static RECIPES: RwLock<Vec<(&str, Arc<[Recipe]>)>> = RwLock::new(Vec::new());

pub(super) fn component_types(event: &mut ComponentTypesEvent<'_>) {
    event.types.extend(CRYSTAL_COMPONENTS.iter().map(|key| (*key).to_owned()));
}

pub(super) fn register(registrar: &mut dyn Registrar) {
    for config in CRYSTALLIZERS {
        let machine = Machine(config);
        let crystal = Crystallizer(machine);
        super::harvest::register(registrar, config.block);
        let key = registrar.block_key(config.block);
        let kind = registrar.block_entity_type(config.block).blocks(&[config.block]).build();
        registrar.register_recipe_type(config.recipe_type);
        registrar.register_raw_recipe_serializer(config.serializer, config.recipe_type);
        registrar.block_container(&key, ModContainer {
            slots: CRYSTAL_SLOTS.len(),
            faces: super::container_faces(&AUTOMATION_FACES),
            inputs: vec![0, 1, 2, 5],
            outputs: vec![0, 1, 2, 3, 4, 5],
            menu: Some(config.block.to_owned()),
        });
        registrar.block_entity_capability(&ENERGY_CAP, &kind, move |_, side| {
            Some(Box::new(Buffer { side, machine }))
        });
        registrar.block_entity_capability(&LONG_ENERGY, &kind, move |_, side| {
            Some(Box::new(Buffer { side, machine }))
        });
        registrar.block_entity_capability(&FLUIDS, &kind, move |_, side| {
            Some(Box::new(Port { side, machine, tank: Tank::Input, input_validator: allows_fluid }))
        });
        registrar.block_entity_capability_before_game(&ITEMS, &kind, |host, side| {
            let state = side.level.block_state(host, side.pos);
            let state_name = state.and_then(|state| host.block_state_string(state));
            let facing = state_name.as_deref().and_then(super::facing_property).unwrap_or("north");
            Some(Box::new(super::Automation { side, slots: super::automation_slots(&AUTOMATION_FACES, facing, side.side), limits: AUTOMATION_LIMITS }))
        });
        registrar.block_part(key, OpenCrystallizer);
        registrar.menu_part(config.block, CrystallizerSlots);
        if let Err(error) = registrar.block_entity_part_with_state(&kind, crystal) {
            eprintln!("[StargateJourney] Crystallizer block entity part failed: {error:?}");
        }
    }
}

pub(super) fn tags_updated(host: &dyn ServerHost) {
    let parsed = CRYSTALLIZERS.iter().map(|config| {
        let recipes = host.recipes_of_type(config.recipe_type).iter().filter_map(|recipe| {
            let decoded = decode(host, config, &recipe.json);
            if decoded.is_none() {
                eprintln!("[StargateJourney] Crystallizer recipe {} has unsupported materials, fluid or result", recipe.id);
            }
            decoded
        }).collect::<Vec<_>>();
        (config.recipe_type, recipes.into())
    }).collect();
    *RECIPES.write().unwrap_or_else(|error| error.into_inner()) = parsed;
}

pub(super) fn clear() {
    TICKS.lock().unwrap_or_else(|error| error.into_inner()).clear();
    RECIPES.write().unwrap_or_else(|error| error.into_inner()).clear();
}

fn recipes(machine: Machine) -> Option<Arc<[Recipe]>> {
    RECIPES.read().unwrap_or_else(|error| error.into_inner()).iter()
        .find(|(kind, _)| *kind == machine.0.recipe_type)
        .map(|(_, recipes)| Arc::clone(recipes))
}

fn allows_fluid(machine: Machine, fluid: &FluidResource) -> bool {
    recipes(machine).is_some_and(|recipes| recipes.iter().any(|recipe| recipe.fluid.fluid == *fluid.fluid()))
}

fn decode(host: &dyn Host, config: &MachineConfig, data: &Value) -> Option<Recipe> {
    let input = |field: &str, base| {
        let ingredient = data.get(field)?;
        let matcher = ingredient.get("ingredient")?;
        let predicate = if let Some(item) = matcher.get("item").and_then(Value::as_str) {
            Value::String(item.to_owned())
        } else if let Some(tag) = matcher.get("tag").and_then(Value::as_str) {
            Value::String(format!("#{tag}"))
        } else {
            matcher.clone()
        };
        let amount = u32::try_from(ingredient.get("amount")?.as_u64()?).ok()?;
        if amount == 0 || amount > i32::MAX as u32 {
            return None;
        }
        let deplete = if base { true } else {
            match ingredient.get("deplete") {
                Some(value) => value.as_bool()?,
                None => true,
            }
        };
        Some(Input { ingredient: host.recipe_ingredient(&predicate.to_string()).ok()??, amount, deplete })
    };
    Some(Recipe {
        inputs: [input("crystal_base", true)?, input("primary_ingredient", false)?, input("secondary_ingredient", false)?],
        fluid: fluid_recipe(host, data.get("input_fluid"), config.default_input_fluid)?,
        result: Mutex::new(host.recipe_result(&data.get("output")?.to_string()).ok()??),
        progress: match data.get("progress") {
            Some(value) => i32::try_from(value.as_i64()?).ok()?,
            None => config.default_progress,
        },
    })
}

pub(super) fn tick(host: &mut dyn ServerHost, level: LevelRef) {
    let ready = {
        let mut queued = TICKS.lock().unwrap_or_else(|error| error.into_inner());
        let (ready, waiting) = std::mem::take(&mut *queued).into_iter()
            .partition::<Vec<_>, _>(|(world, _, _)| *world == level);
        *queued = waiting;
        ready
    };
    for (_, pos, crystal) in ready {
        let Some(entity) = host.block_entity(level, pos) else { continue };
        let port = Port {
            side: BlockSide { level, pos, side: None },
            machine: crystal.0, tank: Tank::Input, input_validator: allows_fluid,
        };
        container_slot_transfer(host, entity, &port, INPUT_CONTAINER, crystal.0.0.fluid_receive);
        dump_container(host, entity, INPUT_CONTAINER, EMPTY_CONTAINER, false);
        crystal.0.charge(host, entity, level, pos, POWER);
        let total = crystal.progress(host, entity);
        tank_ui::publish(host, entity, total);
    }
}

impl Crystallizer {
    fn progress(self, host: &mut dyn ServerHost, entity: BlockEntityRef) -> i32 {
        let Ok(mut saved) = Machine::state(host, entity) else { return self.0.0.default_progress };
        let slots = INGREDIENTS.map(|slot| entity.item_slot(host, slot).ok().flatten());
        let input = fluid(host, &saved, Tank::Input);
        let existing = entity.item_slot(host, RESULT).ok().flatten();
        let candidates = recipes(self.0);
        let recipe = input.as_ref().and_then(|input| {
            candidates.as_ref()?.iter().find(|recipe| {
                input.fluid == recipe.fluid.fluid && input.amount >= recipe.fluid.amount
                    && recipe.inputs.iter().zip(&slots).all(|(candidate, stack)| {
                        stack.as_ref().is_some_and(|stack| {
                            stack.count() >= candidate.amount && candidate.ingredient.test(host, stack)
                        })
                    })
            })
        });
        let result = recipe.map(|recipe| recipe.result.lock().unwrap_or_else(|error| error.into_inner()).clone());
        let can_output = result.as_ref().is_some_and(|result| {
            (result.item().id(host) != UPGRADE_CRYSTAL || crate::dhd::gate_policy::upgrade())
                && existing.as_ref().is_none_or(|existing| {
                    existing.count() < host.max_stack_size(existing.item()).unwrap_or(1)
                        && ItemResource::of(result).matches(existing)
                })
        });
        let energy = number(&saved, ENERGY);
        let progress = number(&saved, PROGRESS) as i32;
        let total = recipe.map_or(self.0.0.default_progress, |recipe| recipe.progress);
        let per_tick = i64::from(self.0.0.energy_per_tick);
        let action = MachineProgressRules::action(recipe.is_some(), can_output, progress, total, energy >= per_tick);
        let template_update: Result<Option<ItemStack>, ()> = host.transaction(|host, tx| {
            let mut template_update = None;
            match action {
                0 if progress != 0 => {
                    saved.insert(PROGRESS.into(), Tag::Int(0));
                }
                2 => {
                    saved.insert(PROGRESS.into(), Tag::Int(progress + 1));
                    saved.insert(ENERGY.into(), Tag::Long(energy - per_tick));
                }
                3 => {
                    let recipe = recipe.ok_or(())?;
                    let input = input.as_ref().ok_or(())?;
                    if !input.same_fluid_same_components(&recipe.fluid) {
                        return Ok(None);
                    }
                    let result = assembled(host, tx, result.ok_or(())?, &slots)?;
                    let mut grown = result.clone();
                    if let Some(existing) = &existing {
                        if !ItemResource::of(&result).matches(existing) {
                            return Ok(Some(result));
                        }
                        grown.set_count(existing.count() + 1).map_err(|_| ())?;
                    }
                    if !entity.set_item_slot(host, tx, RESULT, Some(grown)).map_err(|_| ())? {
                        return Err(());
                    }
                    for (index, (rule, slot)) in recipe.inputs.iter().zip(slots).enumerate() {
                        let mut stack = slot.ok_or(())?;
                        let count = ingredient_remaining(stack.count(), rule).ok_or(())?;
                        if count == stack.count() {
                            continue;
                        }
                        let remainder = if count == 0 { None } else {
                            stack.set_count(count).map_err(|_| ())?;
                            Some(stack)
                        };
                        if !entity.set_item_slot(host, tx, INGREDIENTS[index], remainder).map_err(|_| ())? {
                            return Err(());
                        }
                    }
                    let fluid = input.with_amount(input.amount - recipe.fluid.amount);
                    put_fluid(host, &mut saved, Tank::Input, Some(&fluid))?;
                    saved.insert(PROGRESS.into(), Tag::Int(0));
                    Machine::edit_state(host, entity, |_, state| *state = saved.clone()).map_err(|_| ())?;
                    template_update = Some(result);
                }
                _ => {}
            }
            if action == 2 || (action == 0 && progress != 0) {
                Machine::edit_state(host, entity, |_, state| *state = saved).map_err(|_| ())?;
            }
            Ok(template_update)
        });
        if let (Some(recipe), Ok(Some(result))) = (recipe, template_update) {
            *recipe.result.lock().unwrap_or_else(|error| error.into_inner()) = result;
        }
        total
    }
}

fn assembled(
    host: &mut dyn ServerHost, tx: &mod_api::Transaction, mut result: ItemStack,
    slots: &[Option<ItemStack>; 3],
) -> Result<ItemStack, ()> {
    let id = result.item().id(host);
    let Some((cap, _)) = crate::crystal_settings::storage(id.as_ref(), false) else { return Ok(result) };
    let key = ComponentId::new(ENERGY_COMPONENT).ok_or(())?;
    let mut energy = 0i64;
    for stack in slots.iter().flatten() {
        let id = stack.item().id(host);
        let amount = if id == POWER_CELL || ENERGY_CRYSTALS.iter().any(|(crystal, _)| *crystal == id) {
            match ItemResource::of(stack).value(host, &key) {
                Some(Tag::Long(value)) => value,
                _ => 0,
            }
        } else {
            let scratch = host.scratch_slots(tx, stack.clone()).map_err(|_| ())?.ok_or(())?;
            let amount = scratch.capability(host, &mod_api::ITEM_ENERGY).map_or(0, |energy| energy.amount(host));
            host.scratch_take_slots(tx, &scratch).ok_or(())?;
            i64::from(amount)
        };
        energy = energy.wrapping_add(amount);
    }
    let mut patch = result.components().map_or_else(Compound::new, |patch| patch.as_nbt().clone());
    patch.insert(ENERGY_COMPONENT.into(), Tag::Long(energy.min(cap)));
    result.set_components(patch).map_err(|_| ())?;
    Ok(result)
}

fn ingredient_remaining(count: u32, rule: &Input) -> Option<u32> {
    let consumed = count.checked_sub(rule.amount)?;
    Some(if rule.deplete { consumed } else { count })
}

struct OpenCrystallizer;

#[mod_api::horizon_part]
impl BlockPart for OpenCrystallizer {
    fn on_block_exploded(&self,host:&mut dyn ServerHost,event:&mut mod_api::OnBlockExplodedEvent<'_>) {
        super::harvest::exploded(host,event);
    }

    fn on_destroyed_by_player(&self, host: &mut dyn ServerHost, event: &mut mod_api::OnDestroyedByPlayerEvent<'_>) -> Option<bool> {
        super::harvest::remove(host, event)
    }

    fn state_for_placement(&self, level: &dyn LevelHost, event: &mut StateForPlacementEvent<'_>)
        -> Option<Option<BlockState>>
    {
        let direction = ["north", "east", "south", "west"]
            [((event.context.yaw / 90.0 + 0.5).floor() as i32).rem_euclid(4) as usize];
        level.state_with_property(event.state, "facing", direction).map(Some)
    }

    fn use_without_item(&self, host: &mut dyn ServerHost, event: &mut UseWithoutItemEvent<'_>)
        -> Option<InteractionResult>
    {
        open_machine_menu(host, event, CRYSTAL_SLOTS.len())
    }
}

impl BlockEntityPartState for Crystallizer {
    type Data = Compound;
    const DATA: &'static AttachmentType<Compound> = &SAVED;
}

#[mod_api::horizon_part]
impl BlockPart for Crystallizer {}

#[mod_api::horizon_part]
impl BlockEntityPart for Crystallizer {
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
            width: 176.0, height: 166.0,
            slots: CRYSTAL_SLOTS.into_iter().map(Some).collect(),
            inventory_x: INVENTORY_ORIGIN[0], inventory_y: INVENTORY_ORIGIN[1],
            own_background: true,
            ..Default::default()
        })
    }

    fn screen_draw(&self, host: &dyn ClientHost, event: &mut ScreenDrawEvent<'_>) {
        let [left, top] = event.origin;
        let texture = self.0.0.texture;
        event.draw.sprite(texture, [0.0, 0.0, 176.0, 166.0], [left, top, 176.0, 166.0], None);
        let data = MenuData::decode(event.data);
        TANK_GUI.draw(host, event, self.0.0, data.as_ref());
        let Some(data) = data else { return };
        let energy = fraction(data.energy, self.0.0.capacity as i32, 52.0);
        let progress = fraction(data.progress, data.total, 54.0);
        if energy > 0.0 {
            event.draw.sprite(texture, [176.0, 52.0 - energy, 6.0, energy],
                [left + 162.0, top + 69.0 - energy, 6.0, energy], None);
        }
        if progress > 0.0 {
            event.draw.sprite(texture, [0.0, 166.0, progress, 8.0],
                [left + 52.0, top + 40.0, progress, 8.0], None);
        }
    }

    fn screen_tooltip(&self, host: &dyn ClientHost, event: &mut ScreenTooltipEvent<'_>) {
        TANK_GUI.tooltip(host, event, self.0.0);
    }

    fn screen_click(&self, _: &dyn ClientHost, event: &mut ScreenClickEvent<'_>) -> Option<i32> {
        TANK_GUI.click(event)
    }

    fn menu_button(&self, host: &mut dyn ServerHost, event: &mut MenuButtonEvent<'_>) {
        TANK_GUI.dump(host, event);
    }
}

struct CrystallizerSlots;

#[mod_api::horizon_part]
impl MenuPart for CrystallizerSlots {
    fn menu_slot_rules(&self, host: &dyn Host, event: &mut MenuSlotRulesEvent<'_>) {
        if event.container != MenuContainer::Main || event.slot >= CRYSTAL_SLOTS.len() {
            return;
        }
        let id = event.stack.item().id(host);
        event.may_place &= match event.slot as u32 {
            RESULT | EMPTY_CONTAINER => false,
            INPUT_CONTAINER => {
                event.max_stack = event.max_stack.min(1);
                is_fluid_container(&id)
            }
            POWER => {
                event.max_stack = event.max_stack.min(1);
                id == POWER_CELL || ENERGY_CRYSTALS.iter().any(|(crystal, _)| *crystal == id)
            }
            _ => true,
        };
    }
}

fn is_fluid_container(id: &str) -> bool {
    matches!(id, "minecraft:bucket" | "minecraft:lava_bucket" | "minecraft:water_bucket"
        | "sgjourney:vial" | "sgjourney:naquadah_power_cell")
        || super::BUCKETS.iter().any(|(bucket, _)| *bucket == id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use mod_api::Direction;

    #[test]
    fn clockwise_and_counter_clockwise_slots_follow_block_orientation() {
        assert_eq!(crate::machines::automation_slots(&AUTOMATION_FACES, "north", Some(Direction::East)), &[1]);
        assert_eq!(crate::machines::automation_slots(&AUTOMATION_FACES, "east", Some(Direction::North)), &[2]);
        assert_eq!(crate::machines::automation_slots(&AUTOMATION_FACES, "south", Some(Direction::West)), &[1]);
        assert_eq!(crate::machines::automation_slots(&AUTOMATION_FACES, "west", Some(Direction::North)), &[1]);
        assert_eq!(crate::machines::automation_slots(&AUTOMATION_FACES, "east", Some(Direction::East)), &[INPUT_CONTAINER]);
        assert_eq!(crate::machines::automation_slots(&AUTOMATION_FACES, "west", Some(Direction::Down)), &[RESULT, EMPTY_CONTAINER]);
    }

    #[test]
    fn a_non_depletable_ingredient_must_be_present_but_is_retained() {
        let mut rule = Input {
            ingredient: Ingredient::of(vec!["minecraft:redstone".into()]),
            amount: 3, deplete: true,
        };
        assert_eq!(ingredient_remaining(3, &rule), Some(0));
        assert_eq!(ingredient_remaining(8, &rule), Some(5));
        assert_eq!(ingredient_remaining(2, &rule), None);
        rule.deplete = false;
        assert_eq!(ingredient_remaining(3, &rule), Some(3));
        assert_eq!(ingredient_remaining(2, &rule), None);
    }
}
