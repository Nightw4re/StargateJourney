//! Bridge PersonalShieldItem's fuel tank and projectile handler to Horizon.
use std::sync::{OnceLock,atomic::{AtomicU32,Ordering}};
use mod_api::{DamageItemEvent, IPayloadContext, PayloadId, PlayerRef, ToClient, ClientHost, Compound, EntityRef, EquipmentSlot, Flow,
    Host, ITEM_FLUIDS, ItemBarEvent, ItemPart, ItemStack, LivingRef, ProjectileImpactEvent, Registrar,
    ServerHost, Tag, Text, TooltipEvent};
use crate::energy::FLUID_COMPONENT;
include!("personal_shield_generated.rs");

static SERVER_CAPACITY: AtomicU32 = AtomicU32::new(CAPACITY);
static CLIENT_CAPACITY: AtomicU32 = AtomicU32::new(0);
static CONFIG_CHANNEL: OnceLock<ToClient<ShieldSettings>> = OnceLock::new();

#[derive(mod_api::PayloadCodec)]
struct ShieldSettings { capacity: i32 }

fn local_capacity(host: &dyn Host) -> u32 {
    i32::try_from(crate::creative_tabs::common_value(host, CAPACITY_KEY))
        .ok().and_then(valid_capacity).unwrap_or(CAPACITY)
}

pub(crate) fn load(host: &dyn Host) {
    SERVER_CAPACITY.store(local_capacity(host), Ordering::Relaxed);
}

fn client_capacity(host: &dyn Host) -> u32 {
    let cached = CLIENT_CAPACITY.load(Ordering::Relaxed);
    if cached != 0 { return cached; }
    let local = local_capacity(host);
    match CLIENT_CAPACITY.compare_exchange(0, local, Ordering::Relaxed, Ordering::Relaxed) {
        Ok(_) => local, Err(synced) => synced,
    }
}

pub(crate) fn clear_client() { CLIENT_CAPACITY.store(0, Ordering::Relaxed); }

pub(crate) fn sync(host: &mut dyn ServerHost, player: PlayerRef) {
    if let Some(channel) = CONFIG_CHANNEL.get() {
        let capacity = SERVER_CAPACITY.load(Ordering::Relaxed) as i32;
        let _ = channel.send(host, player, &ShieldSettings {capacity});
    }
}

fn receive(settings: ShieldSettings, ctx: &mut dyn IPayloadContext) -> Result<(), String> {
    ctx.client_host().map_err(|err|format!("{err:?}"))?;
    let capacity = valid_capacity(settings.capacity).ok_or("Invalid personal shield capacity")?;
    CLIENT_CAPACITY.store(capacity, Ordering::Relaxed);
    Ok(())
}

fn charge(stack: &ItemStack) -> u32 {
    let Some(Tag::Compound(fluid)) = stack.components().and_then(|p| p.as_nbt().get(&FLUID_COMPONENT.into())) else {return 0};
    if !matches!(fluid.get(&"id".into()), Some(Tag::String(id)) if id.to_string_lossy() == FUEL) {return 0}
    match fluid.get(&"amount".into()) { Some(Tag::Int(n)) => (*n).max(0) as u32, _ => 0 }
}

fn set_charge(stack: &mut ItemStack, amount: u32) -> bool {
    let mut patch = stack.components().map(|p| p.as_nbt().clone()).unwrap_or_default();
    if amount == 0 {
        patch.remove(&FLUID_COMPONENT.into());
    } else {
        let fluid = patch.entry(FLUID_COMPONENT.into()).or_insert_with(|| Tag::Compound(Compound::new()));
        let Tag::Compound(fluid) = fluid else {return false};
        fluid.insert("id".into(), Tag::String(FUEL.into()));
        fluid.insert("amount".into(), Tag::Int(amount as i32));
    }
    stack.set_components(patch).is_ok()
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    let channel = registrar.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:personal_shield_capacity".into()), receive);
    let _ = CONFIG_CHANNEL.set(channel);
    let key = registrar.item_key(ITEM);
    registrar.item_part(key, Shield);
    registrar.item_capability(&ITEM_FLUIDS, ITEM, |_, place|
        Some(Box::new(crate::energy_items::filtered_tank(place.clone(), SERVER_CAPACITY.load(Ordering::Relaxed), &[FUEL]))));
}

pub(crate) fn creative_stack(host: &dyn Host, capacity: u32) -> Option<ItemStack> {
    let mut stack = ItemStack::new(host.item_key(&mod_api::Identifier::parse(ITEM).ok()?)?, 1)?;
    set_charge(&mut stack, capacity).then_some(stack)
}

struct Shield;

#[mod_api::horizon_part]
impl ItemPart for Shield {
    fn damage_item(&self, _: &mut dyn ServerHost, event: &mut DamageItemEvent<'_>) -> Flow {
        event.amount = wear(event.amount);
        Flow::Continue
    }

    fn item_bar(&self, host: &dyn ClientHost, e: &mut ItemBarEvent<'_>) {
        let capacity = client_capacity(host);
        let amount = charge(e.stack);
        let fraction = amount as f32 / capacity as f32;
        let h = (fraction / HUE_DIVISOR * 6.).rem_euclid(6.);
        let x = 1. - (h.rem_euclid(2.) - 1.).abs();
        let (r,g,b) = match h as u32 {
            0 => (1.,x,0.), 1 => (x,1.,0.), 2 => (0.,1.,x),
            3 => (0.,x,1.), 4 => (x,0.,1.), _ => (1.,0.,x),
        };
        *e.bar = Some((meter_width(amount,capacity),
            ((r*255.) as u32)<<16 | ((g*255.) as u32)<<8 | (b*255.) as u32));
    }

    fn tooltip(&self, _: &dyn ClientHost, e: &mut TooltipEvent<'_>) {
        let amount = charge(e.stack);
        if amount > 0 {
            let mut text = Text::translate(FUEL_LABEL, vec![]);
            text.children.push(Text::literal(format!(" {amount}mB")));
            e.lines.push((text, 0x55ff55ff));
        }
    }
}

struct Reflection {
    velocity: [f64; 3],
    shield: Option<ItemStack>,
}

impl Reflection {
    fn prepare(host: &dyn ServerHost, target: LivingRef, incoming: [f64; 3]) -> Option<Self> {
        let mut stack = target.equipment(host, EquipmentSlot::Chest)?;
        if stack.item().id(host) != ITEM { return None; }
        let original = charge(&stack);
        let (velocity, left) = reflect(incoming, original)?;
        let shield = if left == original {
            None
        } else {
            if !set_charge(&mut stack, left) { return None; }
            Some(stack)
        };
        Some(Self { velocity, shield })
    }

    fn commit(self, host: &mut dyn ServerHost, target: LivingRef) -> Option<[f64; 3]> {
        if let Some(shield) = self.shield {
            if !matches!(target.set_equipment(host, EquipmentSlot::Chest, Some(shield)), Ok(true)) {
                return None;
            }
        }
        Some(self.velocity)
    }
}

/// The Ma'Tok adapter simulates the flight without a native projectile entity.
pub(crate) fn reflect_synthetic(host: &mut dyn ServerHost, victim: EntityRef, velocity: [f64; 3]) -> Option<[f64; 3]> {
    let target = host.living(victim)?;
    Reflection::prepare(host, target, velocity)?.commit(host, target)
}

pub(crate) fn impact(host: &mut dyn ServerHost, e: &mut ProjectileImpactEvent<'_>) -> Flow {
    if e.cancelled { return Flow::Continue; }
    let Some(target) = e.entity.and_then(|id| host.entity(id)).and_then(|entity| host.living(entity)) else {return Flow::Continue};
    let Some(projectile) = host.entity(e.projectile) else {return Flow::Continue};
    let Some(level) = projectile.level(host) else {return Flow::Continue};
    if level.dimension_id() != e.dimension || target.entity().level(host) != Some(level) { return Flow::Continue; }
    let Some(old) = projectile.velocity(host) else {return Flow::Continue};
    let Some(reflection) = Reflection::prepare(host, target, old) else {return Flow::Continue};
    if !projectile.set_velocity(host, reflection.velocity) {return Flow::Continue}
    if reflection.commit(host, target).is_none() {
        projectile.set_velocity(host, old);
        return Flow::Continue;
    }
    e.cancelled = true;
    Flow::Cancel
}

