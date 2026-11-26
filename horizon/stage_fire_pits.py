"""Translate FirePitBlock interactions and client particles from Java."""
import gzip
import io
import json
import re

from stage_assets import write_json
from stage_machine_harvest import method


# Registry names of the vanilla SoundEvents fields referenced by the Java block.
SOUNDS = {
    "FLINTANDSTEEL_USE": "minecraft:item.flintandsteel.use",
    "FIRECHARGE_USE": "minecraft:item.firecharge.use",
}


def fire_pit_interactions(source, prop):
    compact = re.sub(r"\s+", "", re.sub(r"/\*.*?\*/|//[^\r\n]*", "", source, flags=re.S))
    flag = re.escape(prop)
    empty = re.search(
        rf"useWithoutItem\([^)]*\)\{{if\(!level\.isClientSide\(\)&&state\.getValue\({flag}\)==true\)"
        rf"level\.setBlock\(pos,state\.setValue\({flag},false\),(\d+)\);returnInteractionResult\.SUCCESS;\}}",
        compact,
    )
    used = re.search(r"useItemOn\([^)]*\)\{(.*?)returnItemInteractionResult\.FAIL;\}", compact)
    if not empty or not used:
        raise ValueError("Unsupported FirePitBlock item or empty-hand dispatch")
    branch = re.compile(
        rf"if\(state\.getValue\({flag}\)==(true|false)&&player\.getItemInHand\(hand\)\.getItem\(\)==Items\.(\w+)\)\{{"
        r"level\.playSound\(\(Player\)null,pos,SoundEvents\.(\w+),SoundSource\.BLOCKS,"
        r"([\d.]+)F,level\.getRandom\(\)\.nextFloat\(\)\*([\d.]+)F\+([\d.]+)F\);"
        rf"level\.setBlock\(pos,state\.setValue\({flag},true\),(\d+)\);"
        r"(?:player\.getItemInHand\(hand\)\.hurtAndBreak\((\d+),player,LivingEntity\.getSlotForHand\(hand\)\)"
        r"|if\(!player\.isCreative\(\)\)player\.getItemInHand\(hand\)\.shrink\((\d+)\));"
        r"returnItemInteractionResult\.SUCCESS;\}"
    )
    rules = []
    for body in used[1].split("elseif"):
        match = branch.fullmatch(body if not rules else "if" + body)
        if not match or match[3] not in SOUNDS:
            raise ValueError("Unsupported FirePitBlock ignition rule or sound")
        lit, item, sound, volume, spread, base, flags, wear, shrink = match.groups()
        rules.append((lit, f"minecraft:{item.lower()}", SOUNDS[sound], volume, spread, base, flags,
                      "Wear" if wear else "Consume", wear or shrink))
    return int(empty[1]), rules


def fire_pit_emitters(source, registrations, property_field, property_name, ids):
    body = method(source, "animateTick")
    coord = r"double(\w+)=\(double\)pos\.get([XYZ])\(\)\+([\d.]+)D;"
    guard = re.fullmatch(
        rf"(?P<position>(?:{coord}){{3}})if\(state\.getValue\({re.escape(property_field)}\)==true\)\{{(?P<effects>.+)\}}", body,
    )
    if not guard:
        raise ValueError("Unsupported FirePitBlock animation or condition")
    coordinates = {axis.lower(): (variable, value) for variable, axis, value in re.findall(coord, guard['position'])}
    if set(coordinates) != {"x", "y", "z"} or any(not 0 <= float(value) < 1 for _, value in coordinates.values()):
        raise ValueError("Fire pit particle position must stay in the emitting block")
    position = ",".join(re.escape(coordinates[axis][0]) for axis in "xyz")
    spawn = re.compile(rf"level\.addParticle\((ParticleTypes\.\w+|this\.flameParticle),{position},"
                       r"(-?[\d.]+)D,(-?[\d.]+)D,(-?[\d.]+)D\);")
    particles = spawn.findall(guard['effects'])
    if not particles or spawn.sub("", guard['effects']):
        raise ValueError("Unsupported FirePitBlock particle calls")
    argument = re.search(r"FirePitBlock\([^)]*ParticleOptions\s+(\w+)\)", source)
    if not argument or f"this.flameParticle={argument[1]};" not in method(source, "FirePitBlock"):
        raise ValueError("Unsupported FirePitBlock constructor particle")

    modifiers = {}
    for identifier in ids:
        name = identifier.split(":", 1)[1]
        flame = re.search(
            rf'\bregisterBlock\("{re.escape(name)}",\s*\(\)\s*->\s*new FirePitBlock\('
            r'[^;]+,\s*ParticleTypes\.(\w+)\)\);', registrations,
        )
        if not flame:
            raise ValueError(f"Unsupported registered fire particle for {identifier}")
        emitters = []
        for kind, dx, dy, dz in particles:
            particle = kind.split(".")[1] if kind.startswith("ParticleTypes.") else flame[1]
            emitters.append({
                "particle": "minecraft:" + particle.lower(),
                "spawn_location": "lower_corner",
                "tick_source": "animate_tick",
                **{axis: coordinates[axis][1] for axis in "xyz"},
                "dx": dx, "dy": dy, "dz": dz,
                "state_predicate": {
                    "predicate_type": "minecraft:blockstate_match",
                    "block_state": {"Name": identifier, "Properties": {property_name: "true"}},
                },
            })
        modifiers[identifier] = {"targets": [identifier], "particle_emitters": emitters}
    return modifiers


def fire_pit_template_support(template, identifiers):
    placements = 0
    missing = []
    for palette in template.get("palettes", [template.get("palette", [])]):
        by_position = {tuple(map(int, block["pos"])): palette[int(block["state"])] for block in template["blocks"]}
        for (x, y, z), state in by_position.items():
            if str(state["Name"]) not in identifiers:
                continue
            placements += 1
            support = by_position.get((x, y - 1, z), {})
            name = str(support.get("Name", ""))
            # The vanilla wall's raised collision post covers SupportType.CENTER on its top face.
            if not (name.startswith("minecraft:") and name.endswith("_wall")
                    and str(support.get("Properties", {}).get("up")) == "true"):
                missing.append([x, y, z])
    return placements, missing


def audit_fire_pit_worldgen(data, ids):
    try:
        import nbtlib
    except ImportError:
        return {"deferred_support": {"source_templates": "The original structure palettes require nbtlib"}}
    ids = set(ids)
    names = [name.encode("utf-8") for name in ids]
    verified = {}
    deferred = {}
    for path in sorted(data.glob("*/structure/**/*.nbt")):
        raw = path.read_bytes()
        payload = gzip.decompress(raw) if raw.startswith(b"\x1f\x8b") else raw
        if not any(name in payload for name in names):
            continue
        template = nbtlib.File.parse(io.BytesIO(payload))
        count, missing = fire_pit_template_support(template, ids)
        key = path.relative_to(data).as_posix()
        if count:
            verified[key] = count - len(missing)
        if missing:
            deferred[key] = f"Unverified centered support beneath fire pits at {missing}"
    for path in sorted(data.glob("*/worldgen/configured_feature/**/*.json")):
        text = path.read_text(encoding="utf-8-sig")
        if any(json.dumps(identifier) in text for identifier in ids):
            deferred[path.relative_to(data).as_posix()] = (
                "Configured feature refers to a fire pit. Pinned WorldgenHost has no block-face centered support predicate."
            )
    return {"template_placements_with_center_support": verified, "deferred_support": deferred}


def stage_fire_pits(stage, ids, java_blocks):
    source = (java_blocks / "FirePitBlock.java").read_text(encoding="utf-8-sig")
    prop = re.search(r'(\w+)\s*=\s*BooleanProperty\.create\(\s*"(\w+)"\s*\)', source)
    if not prop:
        raise ValueError("Missing FirePitBlock state flag")
    support = re.search(r"boolean canSurvive\([^{}]+\)\s*\{\s*return canSupportCenter\(reader, pos\.(below|above)\(\), Direction\.(UP|DOWN)\);", source)
    if not support or support.groups() != ("below", "UP") or re.search(r"\bupdateShape\s*\(", source):
        raise ValueError("Review the original fire pit support check")
    flags, rules = fire_pit_interactions(source, prop[1])
    registrations = (java_blocks.parent / "init/BlockInit.java").read_text(encoding="utf-8-sig")
    for identifier, modifier in fire_pit_emitters(source, registrations, prop[1], prop[2], ids).items():
        namespace, name = identifier.split(":", 1)
        write_json(stage / "assets" / namespace / "polytone/block_modifiers" / f"{name}.json", modifier)
    lines = [
        "// Generated from FirePitBlock.java and its BlockInit registrations.",
        "use super::{Igniter, Payment};",
        "pub(super) const BLOCKS: &[&str] = &[" + ", ".join(map(json.dumps, sorted(ids))) + "];",
        f"pub(super) const FLAG: &str = {json.dumps(prop[2])};",
        f"pub(super) const EXTINGUISH_FLAGS: i32 = {flags};",
        "pub(super) const IGNITERS: &[Igniter] = &[",
    ]
    for lit, item, sound, volume, spread, base, flags, cost, amount in rules:
        lines.append(
            f"    Igniter {{ lit: {lit}, item: {json.dumps(item)}, sound: {json.dumps(sound)}, "
            f"volume: {volume}f32, spread: {spread}f32, base: {base}f32, flags: {flags}, "
            f"payment: Payment::{cost}({amount}) }},"
        )
    (stage / "src/fire_pits_generated.rs").write_text("\n".join([*lines, "];", ""]), encoding="utf-8")
