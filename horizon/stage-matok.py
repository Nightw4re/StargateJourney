"""Stage Ma'Tok visuals and extract the source parameters for its Horizon adapters."""

import argparse
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from shutil import copyfile

from stage_item_owner import requires_owner, select_owner
from stage_assets import read_json, stage_sounds, stage_translations, write_json


JAVA = Path(__file__).resolve().parent.parent / "src/main/java/net/povstalec/sgjourney"
RESOURCES = JAVA.parents[3] / "resources"
NUM = r"(-?[0-9]+(?:\.[0-9]+)?)[Ff]?"


def read(path):
    return path.read_text(encoding="utf-8-sig")


def only(pattern, source, description):
    matches = re.findall(pattern, source)
    if len(matches) != 1:
        raise ValueError(f"expected one Java declaration for {description}, found {len(matches)}")
    return matches[0]


def number(pattern, source, name, convert=float):
    return convert(only(pattern, source, name))


def component_id(source, name, codec):
    return only(
        rf'\b{name}\s*=\s*register\("([^"]+)",\s*builder\s*->\s*builder\.persistent\({codec}\)\)',
        source,
        name,
    )


def model_ref(identifier):
    return {"type": "minecraft:model", "model": identifier}


def copy_asset(assets, pack, relative):
    to_path = pack / relative
    to_path.parent.mkdir(parents=True, exist_ok=True)
    copyfile(assets / relative, to_path)


def legacy_models(assets, pack, namespace, staff, property_id, owner):
    def path(identifier, prefix, extension):
        domain, name = identifier.split(":", 1)
        if domain != namespace:
            raise ValueError(f"expected a StargateJourney resource, found {identifier}")
        return f"{prefix}/{name}.{extension}"

    def copy_model(identifier):
        relative = path(identifier, "models", "json")
        value = read_json(assets / relative)
        copy_asset(assets, pack, relative)
        for texture in value.get("textures", {}).values():
            copy_asset(assets, pack, path(texture, "textures", "png"))

    base = read_json(assets / f"models/item/{staff}.json")
    inventory = base["base"]["parent"]
    alternatives = {}
    for override in base["overrides"]:
        predicates = override["predicate"]
        if set(predicates) != {property_id} or predicates[property_id] not in (0, 1):
            raise ValueError(f"unsupported Ma'Tok model override: {override}")
        state = "open" if predicates[property_id] else "closed"
        if state in alternatives:
            raise ValueError(f"duplicate Ma'Tok {state} model")
        legacy = read_json(assets / path(override["model"], "models", "json"))
        if legacy["loader"] != "neoforge:separate_transforms":
            raise ValueError(f"unsupported Ma'Tok model loader: {legacy['loader']}")
        if any(model != {"parent": inventory} for model in legacy["perspectives"].values()):
            raise ValueError(f"Ma'Tok {state} perspectives have different display models")
        alternatives[state] = (legacy["base"]["parent"], list(legacy["perspectives"]))

    closed, contexts = alternatives["closed"]
    opened, open_contexts = alternatives["open"]
    if sorted(open_contexts) != sorted(contexts):
        raise ValueError("Ma'Tok display contexts differ between open and closed models")
    for identifier in (inventory, closed, opened):
        copy_model(identifier)

    item = pack / f"items/{staff}.json"
    existing = read_json(item) if item.is_file() else {}
    existing["model"] = {
        "type": "minecraft:select",
        "property": "minecraft:display_context",
        "cases": [{"when": contexts, "model": model_ref(inventory)}],
        "fallback": select_owner(owner, {"type":"minecraft:condition", "property":property_id,
                                         "on_true":model_ref(opened), "on_false":model_ref(closed)}, model_ref(closed)),
    }
    write_json(item, existing)
    return {"inventory": inventory, "closed": closed, "open": opened, "property": property_id}


def source_parameters(java):
    mod = read(java / "StargateJourney.java")
    namespace = only(r'\bMODID\s*=\s*"([a-z0-9_]+)"', mod, "mod ID")
    common = java / "common"
    items = read(common / "init/ItemInit.java")
    item = only(r'\bMATOK\s*=\s*ITEMS\.register\("([^"]+)",\s*\(\)\s*->\s*new StaffWeaponItem\(', items, "staff")
    vial = only(r'\bVIAL\s*=\s*ITEMS\.register\("([^"]+)",\s*\(\)\s*->\s*new VialItem\(', items, "vial")
    property_name = only(r'ItemProperties\.register\(ItemInit\.MATOK\.get\(\), sgjourneyLocation\("([^"]+)"\), new WeaponStatePropertyFunction\(\)\)', mod, "Ma'Tok model property")
    staff = read(common / "items/StaffWeaponItem.java")
    plasma = read(common / "entities/PlasmaProjectile.java")
    if re.search(r"\b(?:addAdditionalSaveData|readAdditionalSaveData)\s*\(", plasma):
        raise ValueError("Review the projectile's new Java save fields")
    restored_explosion = number(rf"\bfloat explosionPower\s*=\s*{NUM};", plasma, "restored plasma explosion")
    flight = only(r"(?s)public void tick\(\)\s*\{(.*?)\n\s*@Override", plasma, "plasma flight loop")
    only(
        r"(?s)^\s*super\.tick\(\);\s*HitResult \w+ = ProjectileUtil\.getHitResultOnMoveVector\(.*?this\.hitTargetOrDeflectSelf\("
        r".*?this\.getDeltaMovement\(\).*?this\.isInWater\(\).*?this\.setDeltaMovement\("
        r".*?this\.applyGravity\(\).*?this\.setPos\(d0, d1, d2\)",
        flight, "plasma collision, movement and gravity order",
    )
    entity, width, height, tracking_range, update_interval = only(
        rf'\bJAFFA_PLASMA\s*=\s*ENTITIES\.register\("([^"]+)",\s*'
        rf'\(\)\s*->\s*EntityType\.Builder\.<PlasmaProjectile>of\(PlasmaProjectile::new, MobCategory\.MISC\)\s*'
        rf'\.sized\({NUM},\s*{NUM}\)\s*\.clientTrackingRange\((\d+)\)\s*\.setUpdateInterval\((\d+)\)\s*'
        r'\.build\(StargateJourney\.sgjourneyLocation\("\1"\)\.toString\(\)\)\);',
        read(common / "init/EntityInit.java"),
        "saveable plasma entity type",
    )
    projectile_renderer = read(java / "client/render/entity/PlasmaProjectileRenderer.java")
    texture = only(r'\bTEXTURE_LOCATION\s*=\s*StargateJourney\.sgjourneyLocation\("(textures/[^"]+)"\)', projectile_renderer, "plasma texture")
    only(r"RenderType\.entityCutoutNoCull\(TEXTURE_LOCATION\)", projectile_renderer, "two-sided plasma cutout layer")
    only(r"stack\.mulPose\(this\.entityRenderDispatcher\.cameraOrientation\(\)\)", projectile_renderer, "plasma camera-facing pose")
    only(r"\.setColor\(255, 255, 255, 255\)\s*\.setUv\(u, v\)\s*\.setOverlay\(OverlayTexture\.NO_OVERLAY\)", projectile_renderer, "plasma tint and overlay")
    vertices = re.findall(
        rf"vertex\(vertexconsumer, matrix4f, posestack\$pose, (-?SIZE), (-?SIZE), {NUM}, {NUM}\);",
        projectile_renderer,
    )
    if len(vertices) != 4:
        raise ValueError(f"expected four vertices for the original plasma quad, found {len(vertices)}")
    size = number(rf"\bSIZE\s*=\s*{NUM};", projectile_renderer, "plasma billboard half size")
    light = number(r"\bMAX_LIGHT\s*=\s*(\d+);", projectile_renderer, "plasma billboard light", int)
    components = read(common / "init/DataComponentInit.java")
    tag = only(r'\bPLASMA_FLAMMABLE\s*=\s*tag\("([^"]+)"\)', read(common / "init/TagInit.java"), "flammable block tag")
    fluid_registrations = read(common / "init/FluidInit.java")
    sound_registrations = read(common / "init/SoundInit.java")
    events = {}
    for name in ("fire", "attack", "open", "close"):
        pattern = rf'\bMATOK_{name.upper()}\s*=\s*registerSoundEvent\("([^"]+)"\)'
        events[name] = namespace + ":" + only(pattern, sound_registrations, f"{name} sound")
    effects = {
        name: [float(value) for value in only(
            rf"{sound_expression}, SoundSource\.PLAYERS, {NUM}, {NUM}\);",
            staff, f"{name} sound volume and pitch",
        )]
        for name, sound_expression in (
            ("toggle", r"isOpen \? SoundInit\.MATOK_OPEN\.get\(\) : SoundInit\.MATOK_CLOSE\.get\(\)"),
            ("attack", r"SoundInit\.MATOK_ATTACK\.get\(\)"),
            ("fire", r"SoundInit\.MATOK_FIRE\.get\(\)"),
        )
    }
    tooltip = only(
        r'isOpen\(stack\) \?\s*Component\.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.YELLOW\)\s*:\s*'
        r'Component\.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.YELLOW\);\s*'
        r'tooltipComponents\.add\(isOpen\);\s*'
        r'tooltipComponents\.add\(Component\.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.GRAY\)\.withStyle\(ChatFormatting\.ITALIC\)\);\s*'
        r'tooltipComponents\.add\(Component\.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.GRAY\)\.withStyle\(ChatFormatting\.ITALIC\)\);',
        staff, "Ma'Tok state and interaction hint translations",
    )
    fuel = {}
    for role, constants in (("regular", "LIQUID_NAQUADAH"), ("heavy", "HEAVY_LIQUID_NAQUADAH")):
        fluid_id = only(
            rf'\b{constants}_SOURCE\s*=\s*FLUIDS\.register\("([^"]+)",\s*\(\)\s*->\s*new BaseFlowingFluid\.Source\(',
            fluid_registrations,
            f"{role} fuel fluid",
        )
        fuel[role] = {
            "fluid": f"{namespace}:{fluid_id}",
            "depletion": number(rf"\b{constants}_DEPLETION\s*=\s*(\d+);", staff, f"{role} depletion", int),
            "explosion_power": number(rf"\b{constants}_EXPLOSION_POWER\s*=\s*{NUM};", staff, f"{role} explosion power"),
        }
    offset, power, inaccuracy = only(
        rf"\.shootFromRotation\(player, player\.getXRot\(\), player\.getYRot\(\), {NUM}, {NUM}, {NUM}\)",
        staff,
        "plasma launch",
    )
    shoot_ticks = number(
        r"player\.awardStat\(Stats\.ITEM_USED\.get\(this\)\);\s*"
        r"player\.getCooldowns\(\)\.addCooldown\(this, (\d+)\)",
        staff, "firing cooldown", int,
    )
    toggle_ticks = number(
        r"setOpen\(level, player, mainHandStack, !isOpen\(mainHandStack\)\);\s*"
        r"player\.getCooldowns\(\)\.addCooldown\(this, (\d+)\)",
        staff, "open/close cooldown", int,
    )
    open_component = component_id(components, "IS_OPEN", r"Codec\.BOOL")
    return {
        "item": f"{namespace}:{item}",
        "vial": f"{namespace}:{vial}",
        "model_property": f"{namespace}:{property_name}",
        "open_component": f"{namespace}:{open_component}",
        "fuel": fuel,
        "cooldown": {"shoot": shoot_ticks, "toggle": toggle_ticks},
        "melee": {
            state: {
                attribute: number(rf"\b{state.upper()}_ATTACK_{attribute.upper()}\s*=\s*{NUM};", staff, f"{state} attack {attribute}")
                for attribute in ("damage", "speed")
            }
            for state in ("open", "closed")
        },
        "sound_events": events,
        "sound_effects": effects,
        "tooltips": dict(zip(("open", "closed", "toggle", "reload"), tooltip)),
        "projectile": {
            "type": f"{namespace}:{entity}",
            "width": float(width),
            "height": float(height),
            "tracking_range": int(tracking_range),
            "update_interval": int(update_interval),
            "launch_offset": float(offset),
            "launch_power": float(power),
            "launch_inaccuracy": float(inaccuracy),
            "eye_y_subtraction": number(rf"shooter\.getEyeY\(\)\s*-\s*{NUM}", plasma, "plasma start height"),
            "damage": number(rf"entity\.hurt\(source, {NUM}\)", plasma, "plasma damage"),
            "restored_explosion": restored_explosion,
            "drag_water": number(rf"\bf\s*=\s*{NUM};\s*\}}\s*else", plasma, "water drag"),
            "drag_air": number(rf"else\s*\bf\s*=\s*{NUM};", plasma, "air drag"),
            "gravity": number(rf"getDefaultGravity\(\)\s*\{{\s*return {NUM};", plasma, "plasma gravity"),
            "bubble_count": number(r"for\(int i = 0; i < (\d+); \+\+i\)", plasma, "plasma bubble count", int),
            "bubble_offset": number(rf"d0 - vec3\.x \* {NUM},", plasma, "plasma bubble offset"),
            "flammable_tag": f"{namespace}:{tag}",
            "texture": f"{namespace}:{texture}",
            "billboard_half_size": size,
            "billboard_y_offset": number(rf"consumer\.addVertex\(matrix4f, x, y\s*\+\s*{NUM},", projectile_renderer, "plasma billboard height"),
            "billboard_y_rotation": number(rf"Axis\.YP\.rotationDegrees\({NUM}\)", projectile_renderer, "plasma billboard yaw"),
            "quad": [
                [-size if x.startswith("-") else size, -size if y.startswith("-") else size, float(u), float(v)]
                for x, y, u, v in vertices
            ],
            "light": light,
            "light_block": (light >> 4) & 15,
            "light_sky": (light >> 20) & 15,
        },
    }


def write_native_parameters(stage, result):
    definitions = [
        "// Generated by stage-matok.py from StaffWeaponItem and the Java registries.",
        f"pub(super) const ITEM: &str = {json.dumps(result['item'])};",
        f"pub(super) const OPEN_PROPERTY: &str = {json.dumps(result['model_property'])};",
        f"pub(super) const OPEN_COMPONENT: &str = {json.dumps(result['open_component'])};",
        f"pub(super) const TOGGLE_TICKS: i32 = {result['cooldown']['toggle']};",
        f"pub(super) const FIRE_TICKS: i32 = {result['cooldown']['shoot']};",
    ]
    for state, values in result["melee"].items():
        definitions.append(
            f"pub(super) const {state.upper()}_MELEE: [f32; 2] = [{values['damage']}, {values['speed']}];"
        )
    for event in ("open", "close", "attack", "fire"):
        definitions.append(f"pub(super) const {event.upper()}_SOUND: &str = {json.dumps(result['sound_events'][event])};")
    for event, effect in result["sound_effects"].items():
        definitions.append(f"pub(super) const {event.upper()}_EFFECT: [f32; 2] = [{effect[0]}, {effect[1]}];")
    for name, key in result["tooltips"].items():
        definitions.append(f"pub(super) const {name.upper()}_TOOLTIP: &str = {json.dumps(key)};")
    for name, settings in result["fuel"].items():
        prefix = name.upper()
        definitions.extend([
            f"pub(super) const {prefix}_FLUID: &str = {json.dumps(settings['fluid'])};",
            f"pub(super) const {prefix}_DEPLETION: i32 = {settings['depletion']};",
            f"pub(super) const {prefix}_EXPLOSION: f32 = {settings['explosion_power']};",
        ])
    projectile = result["projectile"]
    for key, rust_type in {
        "type": "&str", "flammable_tag": "&str", "width": "f64", "height": "f64",
        "shoot_event": "&str", "hit_margin": "f32", "hit_search_padding": "f64",
        "owner_search_padding": "f64",
        "restored_explosion": "f32", "save_owner": "&str", "save_left_owner": "&str",
        "save_fired": "&str", "save_position": "&str", "save_motion": "&str",
        "save_motion_limit": "f64", "save_horizontal_limit": "f64", "save_vertical_limit": "f64",
        "tracking_range": "i32", "launch_offset": "f32",
        "launch_power": "f32", "launch_inaccuracy": "f32", "eye_y_subtraction": "f64",
        "damage": "f32", "drag_water": "f32", "drag_air": "f32", "gravity": "f64",
        "bubble_count": "i32", "bubble_offset": "f64", "billboard_y_offset": "f64",
        "billboard_y_rotation": "f32", "model": "&str", "light_block": "u8", "light_sky": "u8",
    }.items():
        definitions.append(f"pub(super) const PLASMA_{key.upper()}: {rust_type} = {json.dumps(projectile[key])};")
    output = stage / "src/matok_generated.rs"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(definitions) + "\n", encoding="utf-8")


def stage_plasma_sprite(assets, pack, projectile):
    namespace, name = projectile["type"].split(":", 1)
    texture = projectile["texture"].split(":", 1)[1]
    sprite = pack / f"textures/particle/{name}.png"
    sprite.parent.mkdir(parents=True, exist_ok=True)
    copyfile(assets / texture, sprite)
    half_size = projectile["billboard_half_size"]
    write_json(pack / f"particles/{name}.json", {
        "textures": [f"{namespace}:{name}"],
        "horizon:behaviour": {
            "lifetime": 1, "size": [half_size, half_size], "velocity": [0.0, 0.0, 0.0],
            "friction": 1.0, "gravity": 0.0,
        },
    })
    # Retain each original vertex position and UV in the no-cull cutout quad.
    # The reversed face lets the engine's world model support both sides.
    base = f"block/horizon/{name}"
    texture_copy = pack / f"textures/{base}.png"
    texture_copy.parent.mkdir(parents=True, exist_ok=True)
    copyfile(assets / texture, texture_copy)
    model = pack / "models" / (base + ".json")
    write_json(model, {
        "loader": "neoforge:obj",
        "model": f"{namespace}:models/{base}.obj",
        "shade_quads": False,
        "textures": {"plasma": f"{namespace}:{base}"},
    })
    lines = [f"mtllib {name}.mtl"]
    lines += [f"v {x} {y + projectile['billboard_y_offset']} 0" for x, y, _, _ in projectile["quad"]]
    lines += [f"vt {u} {v}" for _, _, u, v in projectile["quad"]]
    lines += ["usemtl plasma", "f 1/1 2/2 3/3 4/4", "f 4/4 3/3 2/2 1/1"]
    model.with_suffix(".obj").write_text("\n".join(lines) + "\n", encoding="utf-8")
    model.with_suffix(".mtl").write_text("newmtl plasma\nmap_Kd #plasma\n", encoding="utf-8")
    projectile["model"] = f"{namespace}:{base}"


def projectile_shoot_event(vanilla):
    if not vanilla:
        return "minecraft:projectile_shoot", {}
    vanilla = Path(vanilla)
    owner_path = "net/minecraft/world/entity/projectile/Projectile.java"
    registry_path = "net/minecraft/world/level/gameevent/GameEvent.java"
    owner, registry = [vanilla.joinpath(path).read_bytes() for path in (owner_path, registry_path)]
    field = only(r"if\s*\(!this\.hasBeenShot\)\s*\{\s*this\.gameEvent\(GameEvent\.(\w+),\s*this\.getOwner\(\)\);\s*"
                 r"this\.hasBeenShot\s*=\s*true;", owner.decode("utf-8-sig"), "inherited first-tick projectile event")
    event = only(rf'\b{re.escape(field)}\s*=\s*register\("([a-z0-9_]+)"',
                 registry.decode("utf-8-sig"), "vanilla projectile event registry identifier")
    return f"minecraft:{event}", {owner_path: sha256(owner).hexdigest(), registry_path: sha256(registry).hexdigest()}


def projectile_hit_geometry(vanilla):
    if not vanilla:
        return {"hit_margin": 0.3, "hit_search_padding": 1.0, "owner_search_padding": 1.0}, {}
    vanilla = Path(vanilla)
    owner_path = "net/minecraft/world/entity/projectile/Projectile.java"
    util_path = "net/minecraft/world/entity/projectile/ProjectileUtil.java"
    owner, util = [vanilla.joinpath(path).read_bytes() for path in (owner_path, util_path)]
    owner_source, utility_source = owner.decode("utf-8-sig"), util.decode("utf-8-sig")
    only(r"return entity == null \|\| this\.leftOwner \|\| !entity\.isPassengerOfSameVehicle\(target\);",
         owner_source, "base projectile same-vehicle rule")
    default_sweep = only(r"(?s)getHitResultOnMoveVector\(Entity projectile, Predicate<Entity> filter\)\s*\{([^}]+)\}",
                         utility_source, "two-argument plasma collision sweep")
    margin = number(rf"return getHitResult\(vec31, projectile, filter, vec3, level, {NUM}, ClipContext\.Block\.COLLIDER\);",
                    default_sweep, "plasma collision margin")
    search = number(rf"projectile\.getBoundingBox\(\)\.expandTowards\(deltaMovement\)\.inflate\({NUM}\), filter, margin",
                    utility_source, "plasma broad-phase padding")
    owner_search = number(rf"this\.getBoundingBox\(\)\.expandTowards\(this\.getDeltaMovement\(\)\)\.inflate\({NUM}\)",
                          owner_source, "plasma owner search padding")
    return ({"hit_margin": margin, "hit_search_padding": search, "owner_search_padding": owner_search},
            {owner_path: sha256(owner).hexdigest(), util_path: sha256(util).hexdigest()})


def projectile_save_keys(vanilla):
    if not vanilla:
        return {"save_owner": "Owner", "save_left_owner": "LeftOwner", "save_fired": "HasBeenShot",
                "save_position": "Pos", "save_motion": "Motion", "save_motion_limit": 10.0,
                "save_horizontal_limit": 30000512.0, "save_vertical_limit": 20000000.0}, {}
    vanilla = Path(vanilla)
    owner_path = "net/minecraft/world/entity/projectile/Projectile.java"
    entity_path = "net/minecraft/world/entity/Entity.java"
    owner, entity = [vanilla.joinpath(path).read_bytes() for path in (owner_path, entity_path)]
    owner_source, entity_source = owner.decode("utf-8-sig"), entity.decode("utf-8-sig")
    keys = {
        "save_owner": only(r'compound\.putUUID\("(\w+)", this\.ownerUUID\)', owner_source, "projectile owner NBT"),
        "save_left_owner": only(r'if \(this\.leftOwner\)\s*\{\s*compound\.putBoolean\("(\w+)", true\)',
                                owner_source, "projectile left-owner NBT"),
        "save_fired": only(r'compound\.putBoolean\("(\w+)", this\.hasBeenShot\)', owner_source, "projectile fired NBT"),
        "save_position": only(r'compound\.put\("(\w+)", this\.newDoubleList\(this\.getX\(\), this\.getY\(\), this\.getZ\(\)\)\)',
                              entity_source, "entity position NBT"),
        "save_motion": only(r'compound\.put\("(\w+)", this\.newDoubleList\(vec3\.x, vec3\.y, vec3\.z\)\)',
                            entity_source, "entity motion NBT"),
    }
    motion_limit = only(r"this\.setDeltaMovement\(Math\.abs\(d0\) > ([\d.]+) \? 0\.0 : d0, "
                        r"Math\.abs\(d1\) > \1 \? 0\.0 : d1, Math\.abs\(d2\) > \1 \? 0\.0 : d2\);",
                        entity_source, "saved motion component limit")
    horizontal, vertical = only(r"(?s)Mth\.clamp\(listtag\.getDouble\(0\), -([\d.E]+), \1\),\s*"
                                r"Mth\.clamp\(listtag\.getDouble\(1\), -([\d.E]+), \2\),\s*"
                                r"Mth\.clamp\(listtag\.getDouble\(2\), -\1, \1\)",
                                entity_source, "saved position component limits")
    keys.update(save_motion_limit=float(motion_limit), save_horizontal_limit=float(horizontal),
                save_vertical_limit=float(vertical))
    return keys, {owner_path: sha256(owner).hexdigest(), entity_path: sha256(entity).hexdigest()}


def stage_matok(stage, java=JAVA, resources=RESOURCES):
    result = source_parameters(java)
    namespace, staff = result["item"].split(":", 1)
    assets = resources / "assets" / namespace
    pack = stage / "assets" / namespace
    owner = requires_owner(read(java / "common/items/properties/WeaponStatePropertyFunction.java"),
                           "stack.getItem()instanceofStaffWeaponItem", "StaffWeaponItem.isOpen(stack)?1:0")
    result["models"] = legacy_models(assets, pack, namespace, staff, result["model_property"], owner)
    result["sound_clips"] = stage_sounds(assets, pack, result["sound_events"].values())
    stage_plasma_sprite(assets, pack, result["projectile"])
    stage_translations(assets, pack, result["tooltips"].values())
    vanilla = os.environ.get("SGJ_VANILLA_JAVA_SOURCES")
    event, event_sources = projectile_shoot_event(vanilla)
    geometry, geometry_sources = projectile_hit_geometry(vanilla)
    save_keys, save_sources = projectile_save_keys(vanilla)
    result["projectile"].update({**geometry, **save_keys}, shoot_event=event, shoot_event_java_sources=event_sources,
                               hit_geometry_java_sources=geometry_sources, save_java_sources=save_sources)
    write_native_parameters(stage, result)
    result["projectile"]["chunk_tick_admission"] = (
        "Synthetic flight only advances when Horizon's entity tickets allow ticking in the current column, "
        "matching ServerLevel's inEntityTickingRange admission."
    )
    result["projectile"]["persistence"] = (
        "The synthetic flight saves position, motion, owner and the two inherited projectile flags with its "
        "current chunk. Like Java, the restored projectile uses the constructor's explosion value."
    )
    result["deferred_runtime"] = {
        ("Persistent plasma projectile: the pinned registered thrown types all use Snowball flight. "
         "They apply gravity and drag before collision, whereas PlasmaProjectile.tick sweeps its original velocity "
         "and applies drag and gravity afterward. The SDK has no custom projectile motion factory."):
            "Chunk-attached Rust flight now persists the original saved fields. The projectile still has no native "
            "entity handle for vanilla legacy entity-row import, projectile interaction dispatch or impact events.",
        "custom auxiliary camera rendering; the standard client uses the original cutout plane": True,
        "NeoForge third-party projectile deflection, impact and block-place hooks and post-hit enchantment dispatch": True,
    }
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--stage", required=True, type=Path)
    cli.add_argument("--report", required=True, type=Path)
    args = cli.parse_args()
    result = stage_matok(args.stage)
    report = read_json(args.report) if args.report.is_file() else {}
    report["matok"] = result
    write_json(args.report, report)
    print(f"Ma'Tok: staged original staff models and {result['sound_clips']} sound clips.")


if __name__ == "__main__":
    main()
