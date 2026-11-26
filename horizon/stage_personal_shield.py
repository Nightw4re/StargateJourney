"""Convert PersonalShieldItem and its projectile impact handler from the Java mod."""
import json
import re

from stage_mesh import source
from stage_creative_settings import Settings
from stage_crystal_memory import method, verify
from stage_assets import stage_translations
from stage_crystal_programming import require, capture


def stage(java, directory):
    common = java / "common"
    item = source(common / "items/armor/PersonalShieldItem.java")
    events = method(source(common / "events/ForgeEvents.java"), "onProjectileHit")
    modid = capture(r'String\s+MODID\s*=\s*"([^"]+)"', source(java / "StargateJourney.java"), "mod ID")
    var = capture(r'new ItemStack\(ItemInit\.(\w+)\.get\(\)\)', item, "shield creative item")
    registry = source(common / "init/ItemInit.java")
    shield_id = capture(rf'{var}\s*=\s*ITEMS.register\("([^"]+)"', registry, "shield item ID")
    plasma_id = capture(r'EntityType<PlasmaProjectile>>\s+\w+\s*=\s*ENTITIES.register\("([^"]+)"',
                        source(common / "init/EntityInit.java"), "plasma entity ID")
    key = capture(r'int getMaxCapacity\(\)\s*\{\s*return CommonTechConfig\.(\w+)\.get\(\);', item, "shield capacity")
    schema = Settings(common)
    capacity_key = schema.reference("CommonTechConfig", key)
    _, capacity, minimum, maximum = schema.rows[capacity_key]
    require(source(common / "config/SyncedConfig.java"),
            f"{key} = SYNCED_VALUES.create(CommonTechConfig.{key}.get());", "client shield capacity")
    verify(item, "getMaxCapacity", f"return CommonTechConfig.{key}.get();")
    wear = capture(r"^\s*return\s+(-?\d+|amount)\s*;\s*$", method(item, "damageItem"), "shield durability result")
    fuel = capture(r'return stack.getFluid\(\) == FluidInit\.(\w+)\.get\(\);', item, "shield fluid filter")
    name = capture(rf'{fuel}\s*=\s*FLUIDS.register\("([^"]+)"', source(common / "init/FluidInit.java"), fuel)
    require(item, f'cap.fill(new FluidStack(FluidInit.{fuel}.get().getSource(), getMaxCapacity()), IFluidHandler.FluidAction.EXECUTE);', "filled shield")
    require(events, "if(event.getRayTraceResult() instanceof EntityHitResult hitResult && hitResult.getEntity() instanceof LivingEntity entity)", "living projectile target")
    require(events, "ItemStack stack = entity.getItemBySlot(EquipmentSlot.CHEST);", "shield equipment slot")
    require(events, f'if(stack.is(ItemInit.{var}.get()) && PersonalShieldItem.getFluidAmount(stack) > 0)', "shield enabled")
    require(events, "int naquadahDepleted = (int) projectile.getDeltaMovement().length(); PersonalShieldItem.drainNaquadah(stack, naquadahDepleted);", "shield projectile debit")
    verify(item, "drainNaquadah", """
        IFluidHandlerItem cap = stack.getCapability(Capabilities.FluidHandler.ITEM);
        if(cap != null)
            cap.drain(amount, IFluidHandler.FluidAction.EXECUTE);
    """)
    scale = float(capture(r'projectile.setDeltaMovement\(projectile.getDeltaMovement\(\).reverse\(\).scale\(([\d.]+)\)\);\s*event.setCanceled\(true\);', events, "projectile reflection"))
    verify(item, "isBarVisible", "return true;")
    width = float(capture(r'return Math.round\(([\d.]+)F \* \(float\) getFluidAmount\(stack\) / SyncedConfig\.' + key, item, "shield meter"))
    divisor = float(capture(r'return Mth.hsvToRgb\(f / ([\d.]+)F, 1.0F, 1.0F\);', item, "shield meter hue"))
    require(item, f"float f = Math.max(0.0F, (float) getFluidAmount(stack) / SyncedConfig.{key}.get());", "charge ratio")
    require(source(common / "init/TabInit.java"), "items.accept(PersonalShieldItem.personalShieldSetup());", "filled creative shield")
    fuel_label = f"fluid_type.{modid}.{name}"
    assets = java.parents[3] / "resources/assets" / modid
    stage_translations(assets, directory / "assets" / modid, [fuel_label])
    result = {"id": f"{modid}:{shield_id}", "fuel": f"{modid}:{name}", "capacity": capacity,
              "reflection": scale, "reflection_paths": ["native_projectile", f"{modid}:{plasma_id}"]}
    generated = directory / "src/personal_shield_generated.rs"
    generated.parent.mkdir(parents=True, exist_ok=True)
    generated.write_text(f"""pub const ITEM: &str = {json.dumps(result["id"])};
pub const FUEL_LABEL: &str = {json.dumps(fuel_label)};
pub const FUEL: &str = {json.dumps(result["fuel"])};
pub const CAPACITY: u32 = {capacity};
pub const CAPACITY_KEY: &str = {json.dumps(capacity_key)};
pub fn valid_capacity(value: i32) -> Option<u32> {{
    ({minimum}..={maximum}).contains(&value).then_some(value as u32)
}}
pub fn wear(_amount: i32) -> i32 {{ {("_amount" if wear == "amount" else wear)} }}
pub fn meter_width(charge: u32, capacity: u32) -> i32 {{
    (METER_WIDTH * charge as f32 / capacity as f32).round() as i32
}}
pub const METER_WIDTH: f32 = {width};
pub const HUE_DIVISOR: f32 = {divisor};

pub fn reflect(velocity: [f64; 3], charge: u32) -> Option<([f64; 3], u32)> {{
    if charge == 0 {{ return None; }}
    let speed = velocity.iter().map(|v| v * v).sum::<f64>().sqrt();
    Some((velocity.map(|v| -v * {scale}), charge.saturating_sub(speed as u32)))
}}
""", encoding="utf-8")
    result["deferred_effects"] = [
        "Hooks::living_damage_pre provides a damage container and the direct damage source, but lends only "
        "LevelRandomHost. It cannot read or update the equipped shield on the victim or dispatch "
        "LivingEntity.knockback on a living direct attacker before zeroing the damage."
    ]
    return result

