//! Horizon item adapter for rules and content converted from Ma'Tok's Java implementation.

use mod_api::{
    AttributeModifier, AttributeOperation, ClientHost, ComponentId, ComponentTypesEvent,
    EquipmentSlotGroup, Flow, GameMode, Hand, Host, HostSide, HostTransaction, HurtEnemyEvent, Identifier,
    FluidResource, InteractionResult, ItemAttributeModifiers, ItemComponentFluidTank,
    ItemComponentHandler, ItemModelPropertyEvent, ItemPart, ItemPlace, ItemStack, PlayerRef,
    Registrar, ResourceHandler, ServerHost, SoundSource, StatType, Tag, Text,
    TooltipEvent, UseItemEvent,
};

#[path = "matok_generated.rs"]
mod generated;
#[path = "plasma.rs"]
pub(crate) mod plasma;
use generated::*;
use crate::energy::{FLUID_COMPONENT, world};
use crate::energy_items::{register_vial_holder, swap_offhand_vial};
use crate::staff_weapon_rules::StaffWeaponRules;

pub(crate) fn component_types(event: &mut ComponentTypesEvent<'_>) {
    event.types.push(OPEN_COMPONENT.to_owned());
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    let staff = registrar.item_key(ITEM);
    registrar.item_part(staff, StaffUse);
    register_vial_holder(registrar, ITEM);
    plasma::register(registrar);
}

fn is_open(stack: &ItemStack) -> bool {
    // The saved and networked component is a Boolean byte. Horizon's item
    // model resolver recreates its stack from JSON, where that byte is an int.
    stack.components().and_then(|patch| patch.as_nbt().get(&OPEN_COMPONENT.into()))
        .is_some_and(|value| matches!(value, Tag::Byte(1) | Tag::Int(1)))
}

fn is_staff(host: &dyn Host, stack: &ItemStack) -> bool {
    stack.item().id(host) == ITEM
}

pub(crate) fn item_model_property(host: &dyn ClientHost, event: &mut ItemModelPropertyEvent<'_>) {
    if event.property == OPEN_PROPERTY {
        event.value = is_staff(host, event.stack) && is_open(event.stack);
    }
}

pub(crate) fn item_attribute_modifier(stack: &ItemStack, modifiers: &mut ItemAttributeModifiers) {
    // This SDK hook has no Host. Its internal registry lookup is also how
    // ItemKey::id resolves the key. Respect explicit per-stack modifiers.
    if mod_api::__private::item_key_id(stack.item()).as_deref() != Some(ITEM)
        || stack.components().is_some_and(|patch| patch.as_nbt().get(&"minecraft:attribute_modifiers".into()).is_some())
    {
        return;
    }
    let [damage, speed] = if is_open(stack) { OPEN_MELEE } else { CLOSED_MELEE };
    for (attribute, id, amount) in [
        ("minecraft:attack_damage", "minecraft:base_attack_damage", damage),
        ("minecraft:attack_speed", "minecraft:base_attack_speed", speed),
    ] {
        modifiers.add(
            Identifier::parse(attribute).expect("valid Minecraft attribute"),
            AttributeModifier::new(
                Identifier::parse(id).expect("valid Minecraft attribute modifier ID"),
                f64::from(amount),
                AttributeOperation::AddValue,
            ),
            EquipmentSlotGroup::MainHand,
        );
    }
}

pub(crate) fn left_click_block(host: &dyn ServerHost) -> Flow {
    if let Some(player) = host.players().acting_player()
        && let Some(mode) = player.game_mode(host)
        && !StaffWeaponRules::can_attack_block(mode == GameMode::Creative)
        && host.living(player.entity()).and_then(|living| living.hand_item(host, Hand::Main))
            .is_some_and(|stack| is_staff(host, &stack))
    {
        return Flow::Cancel;
    }
    Flow::Continue
}

fn interaction(host: &dyn Host, player: PlayerRef, stack: &ItemStack) -> Option<i32> {
    let sneaking = player.entity().is_shift_key_down(host)?;
    let living = host.living(player.entity())?;
    let offhand_staff = living.hand_item(host, Hand::Off).is_some_and(|stack| is_staff(host, &stack));
    let mainhand_staff = living.hand_item(host, Hand::Main).is_some_and(|stack| is_staff(host, &stack));
    Some(StaffWeaponRules::use_action(sneaking, offhand_staff, mainhand_staff, is_open(stack)))
}

fn play_sound(host: &mut dyn ServerHost, player: PlayerRef, sound: &str, [volume, pitch]: [f32; 2]) {
    let entity = player.entity();
    let Some((level, pos)) = entity.level(host).zip(entity.position(host)) else { return };
    let _ = level.play_sound(host, sound, pos.map(f64::floor), SoundSource::Players, volume, pitch);
}

fn toggle(host: &mut dyn ServerHost, player: PlayerRef, current: &ItemStack) -> Option<InteractionResult> {
    let slot = i32::try_from(player.selected_slot(host)?).ok()?;
    let place = ItemPlace::PlayerSlot { player: player.uuid(), slot };
    let component = ComponentId::new(OPEN_COMPONENT).expect("valid generated Ma'Tok component");
    let opened = !is_open(current);
    let update = ItemComponentHandler::new(place, component);
    let updated: Result<(), ()> = host.transaction(|host, tx| {
        update.write(host, tx, Some(Tag::Byte(i8::from(opened)))).then_some(()).ok_or(())
    });
    updated.ok()?;
    let _ = player.set_item_cooldown(host, ITEM, TOGGLE_TICKS);
    play_sound(host, player, if opened { OPEN_SOUND } else { CLOSE_SOUND }, TOGGLE_EFFECT);
    Some(InteractionResult::Consume)
}

struct FuelDraw {
    tank: ItemComponentFluidTank,
    fluid: FluidResource,
    available: i32,
    kind: String,
}

fn read_fuel(host: &mut dyn ServerHost, player: PlayerRef, hand: Hand) -> Option<FuelDraw> {
    let slot = if hand == Hand::Off { -106 } else { i32::try_from(player.selected_slot(host)?).ok()? };
    let parent = ItemPlace::PlayerSlot { player: player.uuid(), slot };
    let tank = ItemComponentFluidTank::new(
        ItemPlace::Nested { parent: Box::new(parent), slot: 0 },
        ComponentId::new(FLUID_COMPONENT).expect("valid generated fluid component"),
        world::server().vial_capacity as u32,
    );
    let fluid = tank.resource(host, 0)?;
    let kind = fluid.to_stack(1).key()?.id(host).to_string();
    let available = i32::try_from(tank.amount(host, 0)).ok()?;
    (available > 0).then_some(FuelDraw { tank, fluid, available, kind })
}

fn shoot(host: &mut dyn ServerHost, player: PlayerRef, hand: Hand) -> Option<()> {
    let creative = player.game_mode(host)? == GameMode::Creative;
    let fuel = read_fuel(host, player, hand);
    let units = if creative {
        0
    } else {
        let fuel = fuel.as_ref()?;
        let cost = match fuel.kind.as_str() {
            REGULAR_FLUID => REGULAR_DEPLETION,
            HEAVY_FLUID => HEAVY_DEPLETION,
            _ => return None,
        };
        StaffWeaponRules::fuel_to_drain(fuel.available, cost)
    };
    let power = if fuel.as_ref().is_some_and(|fuel| fuel.kind == HEAVY_FLUID && fuel.available > units) {
        HEAVY_EXPLOSION
    } else {
        REGULAR_EXPLOSION
    };
    let bolt = plasma::prepare(host, player, power)?;
    let result: Result<(), ()> = host.transaction(|host, tx| {
        if let Some(fuel) = fuel.as_ref().filter(|_| units > 0)
            && fuel.tank.extract(host, tx, 0, &fuel.fluid, units as u32) != units as u32 {
            return Err(());
        }
        bolt.publish(host)
    });
    result.ok()?;
    play_sound(host, player, FIRE_SOUND, FIRE_EFFECT);
    let _ = player.award_stat(host, StatType::Used, ITEM, 1);
    let _ = player.set_item_cooldown(host, ITEM, FIRE_TICKS);
    Some(())
}

struct StaffUse;

#[mod_api::horizon_part]
impl ItemPart for StaffUse {
    fn use_item(&self, side: HostSide<'_>, event: &mut UseItemEvent<'_>) -> Option<InteractionResult> {
        match side {
            HostSide::Client(host) => {
                let action = interaction(host, host.local_player()?, event.stack)?;
                Some(match action {
                    StaffWeaponRules::RELOAD => InteractionResult::Pass,
                    StaffWeaponRules::SHOOT => InteractionResult::Consume,
                    _ => InteractionResult::Success,
                })
            }
            HostSide::Server(host) => {
                let player = host.player(event.player)?;
                match interaction(host, player, event.stack)? {
                    StaffWeaponRules::RELOAD => Some(
                        swap_offhand_vial(host, event.player, ITEM)
                            .map_or(InteractionResult::Pass, |()| InteractionResult::SuccessServer)
                    ),
                    StaffWeaponRules::TOGGLE => toggle(host, player, event.stack),
                    StaffWeaponRules::SHOOT => Some(
                        shoot(host, player, event.hand)
                            .map_or(InteractionResult::Consume, |()| InteractionResult::SuccessServer)
                    ),
                    StaffWeaponRules::PASS => Some(InteractionResult::Consume),
                    _ => None,
                }
            }
        }
    }

    fn hurt_enemy(&self, host: &mut dyn ServerHost, _: &mut HurtEnemyEvent<'_>) {
        if let Some(player) = host.players().acting_player() {
            play_sound(host, player, ATTACK_SOUND, ATTACK_EFFECT);
        }
    }

    fn item_bar(&self, host: &dyn mod_api::ClientHost, e: &mut mod_api::ItemBarEvent<'_>) {
        crate::vial_display::bar(host, e);
    }
    fn tooltip(&self, host: &dyn ClientHost, event: &mut TooltipEvent<'_>) {
        crate::vial_display::tooltip(host, event, true);
        let status = if is_open(event.stack) { OPEN_TOOLTIP } else { CLOSED_TOOLTIP };
        event.lines.push((Text::translate(status, vec![]), 0xffff55ff));
        for hint in [TOGGLE_TOOLTIP, RELOAD_TOOLTIP] {
            let mut text = Text::translate(hint, vec![]);
            text.style.italic = Some(true);
            event.lines.push((text, 0xaaaaaaff));
        }
    }
}
