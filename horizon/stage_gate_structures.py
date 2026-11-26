"""Translate Stargate block states inside original Java structure templates."""

import gzip
import json
import os
from io import BytesIO
from pathlib import Path
import re

from stage_generation_config import load_generation_settings, stargate_axes
from stage_assets import read_json, write_json
from stage_gate_frames import original_layout
from stage_dhd_loadout import advance as advance_dhd


ABYDOS = "sgjourney:stargate/milky_way/temple/abydos_pyramid"
BASE = "sgjourney:milky_way_stargate"
RING = "sgjourney:milky_way_ring"
DHD = "sgjourney:milky_way_dhd"
GATE_MARKER = "sgjourney:generated_gate"
DHD_MARKER = "sgjourney:generated_dhd"


def identifier_path(identifier, kind, suffix):
    namespace, path = identifier.split(":", 1)
    return Path(namespace, kind, *path.split("/")).with_suffix(suffix)


def offset(position, origin):
    return [int(value) - int(base) for value, base in zip(position, origin)]


def java_absolute_offset(facing, relative):
    # CoordinateHelper.Relative.getAbsoluteOffset rotates Direction's
    # south/west/north/east data value clockwise around Y.
    x, y, z = map(int, relative)
    for _ in range(("south", "west", "north", "east").index(facing)):
        x, z = -z, x
    return [x, y, z]


def unique_entry(blocks, palette, name):
    found = [block for block in blocks if palette[int(block["state"])]["Name"] == name]
    if len(found) != 1:
        raise ValueError(f"Expected one {name} in the original Stargate start piece, found {len(found)}")
    return found[0]


def save_template(path, template):
    payload = BytesIO()
    template.write(payload, byteorder="big")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(payload.getvalue(), mtime=0))


def convert_abydos_gate(source, data, report):
    try:
        import nbtlib as nbt
    except ImportError:
        report["deferred_structure_templates"][ABYDOS] = "NBT adapter requires the Python nbtlib package"
        return

    convert_gate_template(source, data, report, nbt, ABYDOS)
    relative = identifier_path(ABYDOS, "worldgen/structure", ".json").as_posix()
    report["deferred_structure_generation"][relative] += (
        "; converted center template is available, but automatic placement needs fixed root rotation"
        " and the original recursive jigsaw connector search"
    )


PEGASUS_BASE = "sgjourney:pegasus_stargate"
PEGASUS_RING = "sgjourney:pegasus_ring"
PEGASUS_DHD = "sgjourney:pegasus_dhd"
PEGASUS_BLOCKS = {PEGASUS_BASE, PEGASUS_DHD, PEGASUS_RING}
CLASSIC_BASE = "sgjourney:classic_stargate"
CLASSIC_RING = "sgjourney:classic_ring"
CLASSIC_DHD = "sgjourney:classic_dhd"
CLASSIC_BLOCKS = {CLASSIC_BASE, CLASSIC_RING, CLASSIC_DHD}


def convert_unlinked_classic(source, data, report, nbt, structure, definition, pool, identifier, template, staged_data):
    """Older templates contain no Java gate-to-DHD offsets and use inactive legacy render states."""
    if any(key in definition for key in ("stargate_modifiers", "dhd_modifiers")):
        raise ValueError(f"{identifier}: unsupported modifiers for an unlinked classic gate")
    palette, blocks = template["palette"], template["blocks"]
    base = unique_entry(blocks, palette, CLASSIC_BASE)
    dhd = unique_entry(blocks, palette, CLASSIC_DHD)
    if "dhd_pos" in base["nbt"] or "stargate_pos" in dhd["nbt"]:
        raise ValueError(f"{identifier}: classic gate now supplies explicit link offsets")
    frame = original_layout(blocks, palette, base, source, CLASSIC_RING)
    definitions = {key: read_json(staged_data / identifier_path(key, "horizon/block", ".json"))
                   for key in CLASSIC_BLOCKS}
    for state in palette:
        block = str(state["Name"])
        if block not in definitions:
            continue
        schema = definitions[block]
        target = set(schema.get("default_state", {})) | set(schema.get("state_properties", {}))
        props = state["Properties"]
        for key in set(props) - target:
            if key == "stargate_part" and block == CLASSIC_BASE and props[key] == "base":
                pass
            elif (key, str(props[key])) not in {("connection_state","idle"), ("chevrons_active","0"), ("waterlogged","false")}:
                raise ValueError(f"{identifier}: unsupported legacy state {block}[{key}={props[key]}]")
            props.pop(key)
        if block == CLASSIC_BASE:
            if "assembled" not in target:
                raise ValueError(f"{identifier}: target family has no assembled state")
            props["assembled"] = nbt.String("true")
    save_template(data / identifier_path(identifier, "structure", ".nbt"), template)
    report["converted_gate_templates"][identifier] = {
        "structure": structure, "gate_position":list(map(int,base["pos"])), "dhd_position":list(map(int,dhd["pos"])),
        "ring_segments":frame["ring_cells"], "original_facing":frame["facing"], "automatic_placement":False,
        "source_link":"no saved offsets",
    }
    return template, definition, pool, identifier


def convert_gate_template(source, data, report, nbt, structure, entry=None, *, write_template=True, staged_data=None):
    definition = read_json(source / identifier_path(structure, "worldgen/structure", ".json"))
    start_pool = definition["start_pool"]
    pool = read_json(source / identifier_path(start_pool, "worldgen/template_pool", ".json"))
    entries = pool["elements"]
    if entry is None:
        if len(entries) != 1:
            raise ValueError(f"{start_pool} is no longer a single original start piece")
        entry = entries[0]
    if entry["element"]["element_type"] != "minecraft:single_pool_element":
        raise ValueError(f"{start_pool} has an unsupported start piece type")
    identifier = entry["element"]["location"]
    path = identifier_path(identifier, "structure", ".nbt")
    template = nbt.load(source / path)
    palette = template["palette"]
    blocks = template["blocks"]
    if staged_data is not None and CLASSIC_BLOCKS <= {str(s["Name"]) for s in palette}:
        return convert_unlinked_classic(source,data,report,nbt,structure,definition,pool,identifier,template,staged_data)
    is_pegasus = staged_data is not None and PEGASUS_BLOCKS <= {str(s["Name"]) for s in palette}
    base_id, ring_id, console_id = (PEGASUS_BASE, PEGASUS_RING, PEGASUS_DHD) if is_pegasus else (BASE, RING, DHD)
    base = unique_entry(blocks, palette, base_id)
    dhd = unique_entry(blocks, palette, console_id)
    common = source.parents[1] / "java/net/povstalec/sgjourney/common"
    advance_dhd(nbt, dhd["nbt"], common)
    base_state = palette[int(base["state"])]["Properties"]
    dhd_state = palette[int(dhd["state"])]["Properties"]
    facing = str(base_state["facing"])
    frame = original_layout(blocks, palette, base, source, ring_id)
    if base_state["waterlogged"] != "false":
        raise ValueError("Original template uses an unsupported gate fluid state")
    if dhd_state["waterlogged"] != "false":
        raise ValueError("Original template uses a waterlogged DHD")

    dhd_offset = offset(dhd["pos"], base["pos"])
    gate_offset = offset(base["pos"], dhd["pos"])
    dhd_facing = str(dhd_state["facing"])
    if (java_absolute_offset(facing, base["nbt"]["dhd_pos"]) != dhd_offset
            or java_absolute_offset(dhd_facing, dhd["nbt"]["stargate_pos"]) != gate_offset):
        raise ValueError("Original structure does not contain reciprocal gate and DHD links")

    modifiers = (source.parents[1]/"java/net/povstalec/sgjourney/common/structures/StargateStructure.java").read_text(encoding="utf-8")
    def defaults(fields):
        values = {}
        for serialized, java_field in fields:
            rule = re.search(r"this\."+java_field+r" = "+java_field+r"\.orElse\((true|false)\);", modifiers)
            if rule is None:
                raise ValueError("Unrecognized Java default modifier "+java_field)
            values[serialized] = rule[1] == "true"
        return values
    gate_settings = {**defaults([("primary","primary"),("protected","isProtected"),("local_point_of_origin","localPointOfOrigin")]), **definition.get("stargate_modifiers",{})}
    dhd_settings = {**defaults([("protected","isProtected")]), **definition.get("dhd_modifiers",{})}
    if "display_id" in gate_settings or "upgraded" in gate_settings:
        entity = (source.parents[1]/"java/net/povstalec/sgjourney/common/block_entities/stargate/AbstractStargateEntity.java").read_text(encoding="utf-8")
        for field,method,constant in [("display_id","displayID","DISPLAY_ID"),("upgraded","upgraded","UPGRADED")]:
            enabled = gate_settings.pop(field,False)
            if (not isinstance(enabled,bool) or not re.search(rf"if\({method}\)\s*stargate\.{method}\(\);",modifiers)
                    or not re.search(rf"void {method}\(\)\s*\{{\s*{method} = true;",entity)
                    or not re.search(rf"if\({method}\)\s*tag\.putBoolean\({constant}, true\);",entity)):
                raise ValueError(f"Unsupported source Stargate modifier {field}")
            key = re.search(rf'{constant}\s*=\s*"([^"]+)";',entity)[1]
            if enabled:
                base["nbt"][key] = nbt.Byte(1)
    if set(gate_settings) != {"primary", "protected", "local_point_of_origin"} or set(dhd_settings) != {"protected"}:
        raise ValueError("Original structure now uses other structure modifiers that require an explicit conversion")
    base["nbt"][GATE_MARKER] = nbt.Compound({
        "structure": nbt.String(structure),
        "source_facing": nbt.String(facing),
        "dhd_offset": nbt.IntArray(dhd_offset),
        "primary": nbt.Byte(gate_settings["primary"]),
        "protected": nbt.Byte(gate_settings["protected"]),
        "local_point_of_origin": nbt.Byte(gate_settings["local_point_of_origin"]),
        "dhd_protected": nbt.Byte(dhd_settings["protected"]),
    })
    dhd["nbt"][DHD_MARKER] = nbt.Compound({
        "structure": nbt.String(structure),
        "source_facing": nbt.String(dhd_facing),
        "gate_offset": nbt.IntArray(gate_offset),
        "protected": nbt.Byte(dhd_settings["protected"]),
    })

    base_state.pop("stargate_part")
    base_state.pop("waterlogged")
    base_state["assembled"] = nbt.String("true")
    if not is_pegasus or "connected" in read_json(staged_data / identifier_path(base_id,"horizon/block",".json"))["default_state"]:
        base_state["connected"] = nbt.String("false")
    dhd_state.pop("waterlogged")
    for state in palette:
        if state["Name"] == ring_id:
            state["Properties"].pop("waterlogged")

    # Preserve every original block, jigsaw and entity. Only the properties
    # and registration markers change when targeting Horizon's block codec.
    if write_template:
        save_template(data / path, template)
    report["converted_gate_templates"][identifier] = {
        "structure": structure,
        "gate_position": list(map(int, base["pos"])),
        "dhd_position": list(map(int, dhd["pos"])),
        "ring_segments": frame["ring_cells"],
        "original_facing": facing,
        "automatic_placement": False,
    }
    return template, definition, pool, identifier

PEDESTAL_SET = "sgjourney:stargate_pedestal"
NATIVE_SET = "sgjourney:horizon_gate_pedestals"
NATIVE_TYPE = "stargatejourney_dev:single_gate_pedestal"
PEDESTAL_ENTITIES = {BASE, DHD, "sgjourney:goauld_transport_rings", "sgjourney:goauld_ring_panel"}
PEDESTAL_BLOCKS = {
    BASE, RING, DHD, "minecraft:air", "minecraft:stone_bricks", "minecraft:cracked_stone_bricks",
    "minecraft:stone_brick_slab", "minecraft:stone_brick_stairs", "minecraft:chiseled_stone_bricks",
    "sgjourney:goauld_transport_rings", "sgjourney:goauld_ring_panel",
} | {"minecraft:" + block for block in (
    "mossy_stone_bricks mossy_stone_brick_slab mossy_stone_brick_stairs stone_slab stone_brick_wall "
    "cracked_deepslate_bricks deepslate_bricks deepslate_brick_slab deepslate_brick_stairs polished_deepslate "
    "polished_deepslate_slab polished_deepslate_stairs polished_deepslate_wall red_sand sand sandstone "
    "smooth_sandstone chiseled_sandstone sandstone_slab sandstone_stairs smooth_sandstone_slab smooth_sandstone_stairs "
    "red_sandstone red_sandstone_slab red_sandstone_stairs smooth_red_sandstone smooth_red_sandstone_slab "
    "smooth_red_sandstone_stairs jungle_leaves vine brown_mushroom dirt mushroom_stem mycelium red_mushroom "
    "red_mushroom_block blue_ice ice packed_ice powder_snow snow snow_block"
).split()}


def placement_defaults(source, settings=None):
    java = source.parents[1] / "java/net/povstalec/sgjourney/common"
    return stargate_axes(java, settings or load_generation_settings(java))


def rust_nbt(tag):
    name = type(tag).__name__
    if name == "Compound":
        if not tag:
            return "Tag::Compound(Compound::new())"
        members = ", ".join(f"({json.dumps(key)}.into(), {rust_nbt(value)})" for key, value in tag.items())
        return f"Tag::Compound(Compound::from([{members}]))"
    if name == "String":
        return f"Tag::String({json.dumps(str(tag))}.into())"
    if name in ("Byte", "Short", "Int", "Long"):
        return f"Tag::{name}({int(tag)})"
    if name == "IntArray":
        return f"Tag::IntArray(vec!{list(map(int, tag))})"
    if name.startswith("List"):
        return f"Tag::List(vec![{', '.join(map(rust_nbt, tag))}])"
    raise ValueError(f"Unrecognized pedestal NBT type {name}")


def render_pedestal(template, identifier, height, known_blocks=PEDESTAL_BLOCKS, indent="    ", beard=True, terrain_matching=False):
    palette = []
    for state in template["palette"]:
        name = str(state["Name"])
        if name not in known_blocks:
            raise ValueError(f"{identifier} contains a new block with unverified rotations: {name}")
        properties = ", ".join(f"({json.dumps(key)}, {json.dumps(str(value))})"
                               for key, value in state.get("Properties", {}).items())
        palette.append(f"        ({json.dumps(name)}, &[{properties}]),")
    runs = []
    block_entities = []
    for block in template["blocks"]:
        pos = list(map(int, block["pos"]))
        state = int(block["state"])
        if (runs and runs[-1][0][:2] == pos[:2]
                and runs[-1][1] + 1 == pos[2] and runs[-1][2] == state):
            runs[-1][1] = pos[2]
        else:
            runs.append([pos, pos[2], state])
        if "nbt" in block:
            block_entities.append(f"        ({pos}, || match {rust_nbt(block['nbt'])} {{"
                                  " Tag::Compound(data) => data, _ => unreachable!() }),")
    blocks = [f"        ({pos}, {end_z}, {state})," for pos, end_z, state in runs]
    return "\n".join(indent + line for line in [
        "Pedestal {", f"    id: {json.dumps(identifier)},",
        f"    size: {list(map(int, template['size']))},",
        f"    start_height: {height},", f"    beard: {str(beard and not terrain_matching).lower()},",
        f"    terrain_matching: {str(terrain_matching).lower()},",
        "    palette: &[", *palette, "    ],",
        "    runs: &[", *blocks, "    ],",
        "    block_entities: &[", *block_entities, "    ],",
        "},",
    ])


ROTATIONS = ("none", "clockwise_90", "180", "counterclockwise_90")


def obstructed_selection(java, settings=None):
    select = (java / "structures/StargateStructure.java").read_text(encoding="utf-8-sig")
    chosen = re.search(r"return\s+obstructedStartPool\s*!=\s*null\s*&&\s*"
        r"CommonGenerationConfig\.(\w+)\.get\(\)\s*\?\s*obstructedStartPool\s*:\s*startPool\s*;", select)
    if not chosen:
        raise ValueError("The Java obstructed stargate pool selection changed")
    settings = settings or load_generation_settings(java)
    default = settings.fields[chosen[1]].default
    value = os.environ.get("SGJ_GENERATE_OBSTRUCTED_STARGATES", str(settings.value(chosen[1]))).lower()
    if value not in {"true", "false"}:
        raise ValueError("SGJ_GENERATE_OBSTRUCTED_STARGATES expects true or false")
    return default, value == "true"


def supported_states(template, prepared, identifier, extra=(), catalog=None):
    if catalog is None:
        catalog = read_json(prepared / "model-states.json")
    names = set()
    for state in template["palette"]:
        name = str(state["Name"])
        if name in (BASE, RING, DHD) or name in extra:
            names.add(name)
            continue
        if name == "minecraft:chain" and name not in catalog:
            name = "minecraft:iron_chain"
            state["Name"] = type(state["Name"])(name)
        if name not in catalog:
            raise ValueError(f"{identifier} has unavailable block {name}")
        props = {str(key): str(value) for key, value in state.get("Properties", {}).items()}
        allowed = {"facing", "axis", "north", "east", "south", "west", "up", "waterlogged", "shape",
                   "half", "face", "powered", "power", "locked", "delay", "level", "hanging", "type",
                   "hinge", "open", "mode", "extended", "short", "lit", "signal_fire", "snowy", "layers", "distance", "attached", "disarmed", "enabled", "has_book", "in_wall", "occupied", "part", "pickles",
                   "persistent", "down", "rotation", "candles", "sculk_sensor_phase", "bloom"}
        schema = catalog[name]["schema"]
        if set(props) - allowed or set(props) != set(schema):
            raise ValueError(f"{identifier} uses unverified state properties on {name}: {props}")
        for key, value in props.items():
            domain = schema[key]
            if "integer" in domain:
                lo, hi = domain["integer"]
                valid = value.isdigit() and lo <= int(value) <= hi
            else:
                valid = value in domain["named"]
            if not valid:
                raise ValueError(f"{identifier} has invalid {name} {key}={value}")
        names.add(name)
    return names


def pedestal_external_blocks(source, definition, nbt, catalog, staged_data):
    """Check the external IDs in both upstream pools, independent of the active switch."""
    matrix = {}
    for key in ("start_pool", "obstructed_start_pool"):
        if key not in definition:
            continue
        pool = read_json(source / identifier_path(definition[key], "worldgen/template_pool", ".json"))
        for entry in pool["elements"]:
            location = entry["element"].get("location")
            if not location:
                continue
            template = nbt.load(source / identifier_path(location,"structure",".nbt"))
            used = {}
            for state in template["palette"]:
                block = str(state["Name"])
                if not block.startswith(("minecraft:", "sgjourney:")):
                    used.setdefault(block, []).append(state)
            if not used:
                continue
            row = {"required":sorted(used), "missing":[], "incompatible":{}}
            for block, states in sorted(used.items()):
                if block not in catalog:
                    file = staged_data / identifier_path(block,"horizon/block",".json") if staged_data else None
                    if file is None or not file.is_file():
                        row["missing"].append(block)
                        continue
                    descriptor = read_json(file)
                    base = catalog.get(descriptor.get("template"))
                    if base is None or descriptor.get("base_block"):
                        row["incompatible"][block] = "No compiled property schema or verified template inheritance"
                        continue
                    schema = dict(base["schema"])
                    for prop, domain in descriptor.get("state_properties", {}).items():
                        if domain == {"type":"boolean"}:
                            values = ["false","true"]
                        elif (domain.get("type") == "enum" and isinstance(domain.get("values"),list)
                              and domain["values"] and all(isinstance(v,str) for v in domain["values"])):
                            values = domain["values"]
                        else:
                            break
                        if prop in schema or len(set(values)) != len(values):
                            break
                        schema[prop] = {"named":values}
                    else:
                        catalog[block] = {"schema":schema}
                    if block not in catalog:
                        row["incompatible"][block] = "Unsupported or duplicate descriptor state property"
                        continue
                try:
                    supported_states({"palette":states}, None, location, catalog=catalog)
                except ValueError as exc:
                    row["incompatible"][block] = str(exc)
            matrix.setdefault(key, {})[location] = row
    return matrix


def supported_pedestal(source, definition, pool_id, nbt, prepared, staged_data, catalog=None):
    if (definition["type"] != "sgjourney:stargate_pedestal"
            or definition.get("terrain_adaptation", "none") not in ("none", "beard_thin")
            or ("rotation" in definition and definition["rotation"] not in ROTATIONS)):
        return False
    pool = read_json(source / identifier_path(pool_id, "worldgen/template_pool", ".json"))
    for entry in pool["elements"]:
        element = entry["element"]
        if (not 1 <= entry["weight"] <= 150 or element.get("element_type") != "minecraft:single_pool_element"
                or element.get("processors") != "minecraft:empty" or element.get("projection") != "rigid"):
            return False
        template = nbt.load(source / identifier_path(element["location"], "structure", ".nbt"))
        blocks = {str(state["Name"]) for state in template.get("palette", [])}
        family_blocks = next((family for family in (CLASSIC_BLOCKS,PEGASUS_BLOCKS)
                              if staged_data is not None and family <= blocks),set())
        if not family_blocks and not {BASE, DHD, RING} <= blocks:
            return False
        if blocks - PEDESTAL_BLOCKS:
            if prepared is None:
                return False
            supported_states(template, prepared, element["location"], PEDESTAL_ENTITIES | family_blocks, catalog)
    return bool(pool["elements"])


def inspect_buried_layouts(source, report, nbt):
    original_set = read_json(source / identifier_path("sgjourney:buried_stargate", "worldgen/structure_set", ".json"))
    for member in original_set["structures"]:
        structure = read_json(source / identifier_path(member["structure"], "worldgen/structure", ".json"))
        pool = read_json(source / identifier_path(structure["start_pool"], "worldgen/template_pool", ".json"))
        for entry in pool["elements"]:
            location = entry["element"]["location"]
            template = nbt.load(source / identifier_path(location, "structure", ".nbt"))
            blocks, palette = template["blocks"], template["palette"]
            base = unique_entry(blocks,palette,BASE)
            dhd = unique_entry(blocks,palette,DHD)
            frame = original_layout(blocks,palette,base,source)
            dhd_facing = str(palette[int(dhd["state"])]["Properties"]["facing"])
            if (java_absolute_offset(frame["facing"],base["nbt"]["dhd_pos"]) != offset(dhd["pos"],base["pos"])
                    or java_absolute_offset(dhd_facing,dhd["nbt"]["stargate_pos"]) != offset(base["pos"],dhd["pos"])):
                raise ValueError(f"Unexpected buried gate DHD offset in {location}")
            frame["dhd_offset"] = offset(dhd["pos"],base["pos"])
            report.setdefault("buried_gate_layouts",{})[location] = frame



def convert_pedestals(source, data, report, prepared=None, staged_data=None, settings=None):
    original_set = read_json(source / identifier_path(PEDESTAL_SET, "worldgen/structure_set", ".json"))
    placement = original_set["placement"]
    if placement.get("type") != "sgjourney:stargate_placement" or set(placement) != {"type", "salt"}:
        raise ValueError("The original Stargate pedestal set uses a different placement configuration")
    salt = placement["salt"]
    constants = (
        "use super::{Pedestal, Compound, Tag};\n"
        f"pub(super) const SALT: i32 = {salt};\n"
        f"pub(super) const AXIS_DEFAULTS: [[i32; 2]; 2] = {placement_defaults(source, settings)};\n"
    )
    try:
        import nbtlib as nbt
    except ImportError:
        report["deferred_structure_templates"][PEDESTAL_SET] = "NBT adapter requires the Python nbtlib package"
        return constants.replace(", Compound, Tag", "") + (
            "pub(super) static PEDESTALS: &[Pedestal] = &[];\n"
            "pub(super) static POOLS: &[(&str, Option<usize>, &[(&str, i32)])] = &[];\n"
        )

    inspect_buried_layouts(source, report, nbt)
    native_entries = []
    definitions = []
    pools = []
    generated_ids = set()
    catalog = read_json(prepared / "model-states.json") if prepared else {}
    for entry in original_set["structures"]:
        structure = entry["structure"]
        key = identifier_path(structure, "worldgen/structure", ".json").as_posix()
        definition = read_json(source / key)
        pool_id = definition["start_pool"]
        if "obstructed_start_pool" in definition:
            java = source.parents[1] / "java/net/povstalec/sgjourney/common"
            _, obstructed = obstructed_selection(java, settings)
            if obstructed:
                pool_id = definition["obstructed_start_pool"]
        if definition["type"] == "sgjourney:stargate_pedestal":
            matrix = pedestal_external_blocks(source, definition, nbt, catalog, staged_data)
            if matrix:
                report.setdefault("external_pedestal_blocks", {})[structure] = matrix
                selected = "obstructed_start_pool" if pool_id == definition.get("obstructed_start_pool") else "start_pool"
                failures = []
                for location, row in matrix.get(selected, {}).items():
                    failures.extend(f"{location}: unavailable block {block}" for block in row["missing"])
                    failures.extend(f"{location}: {block}: {reason}" for block,reason in row["incompatible"].items())
                if failures:
                    report["deferred_structure_generation"][key] = "; ".join(failures)
                    continue
        try:
            if not supported_pedestal(source, definition, pool_id, nbt, prepared, staged_data, catalog):
                continue
        except ValueError as error:
            report["deferred_structure_generation"][key] = str(error)
            continue
        tag = definition["biomes"].removeprefix("#")
        if tag in report.get("deferred_biome_tags", {}):
            key = identifier_path(structure, "worldgen/structure", ".json").as_posix()
            report["deferred_structure_generation"][key] += f"; missing required members of biome tag {tag}"
            continue
        pool = read_json(source / identifier_path(pool_id, "worldgen/template_pool", ".json"))
        choices = []
        for pool_entry in pool["elements"]:
            template, _, _, identifier = convert_gate_template(source, data, report, nbt, structure, pool_entry, staged_data=staged_data)
            special_blocks = {str(s["Name"]) for s in template["palette"]} & (CLASSIC_BLOCKS | PEGASUS_BLOCKS)
            element = pool_entry["element"]
            positions = {tuple(map(int, block["pos"])) for block in template["blocks"]}
            size = tuple(map(int, template["size"]))
            if (element.get("processors") != "minecraft:empty" or element.get("projection") != "rigid"
                    or pool.get("fallback") != "minecraft:empty" or "palettes" in template or template["entities"]
                    or len(positions) != len(template["blocks"])
                    or any(not all(0 <= value < limit for value, limit in zip(pos, size)) for pos in positions)
                    or any(
                        template["palette"][int(block["state"])]["Name"] != block["nbt"].get("id")
                        or block["nbt"]["id"] not in PEDESTAL_ENTITIES | special_blocks
                        for block in template["blocks"] if "nbt" in block
                    )
                    or any("jigsaw" in state["Name"] for state in template["palette"])):
                raise ValueError(f"{identifier} no longer has the supported rigid single-piece layout")
            piece = structure if len(pool["elements"]) == 1 else f"{structure}@{identifier}"
            choices.append(f"({json.dumps(piece)}, {pool_entry['weight']})")
            if piece not in generated_ids:
                names = {str(state["Name"]) for state in template["palette"]}
                if names - PEDESTAL_BLOCKS:
                    names = supported_states(template, prepared, identifier, PEDESTAL_ENTITIES | special_blocks, catalog)
                    save_template(data / identifier_path(identifier, "structure", ".nbt"), template)
                definitions.append(render_pedestal(template, piece, definition["start_height"]["absolute"], names,
                                                   beard=definition.get("terrain_adaptation") == "beard_thin"))
                generated_ids.add(piece)
            report["converted_gate_templates"][identifier]["automatic_placement"] = True
        rotation = f"Some({ROTATIONS.index(definition['rotation'])})" if "rotation" in definition else "None"
        pools.append(f"    ({json.dumps(structure)}, {rotation}, &[{', '.join(choices)}]),")
        start_height = definition.get("start_height", {})
        if (definition["type"] != "sgjourney:stargate_pedestal" or definition["size"] != 1
                or definition["use_expansion_hack"] or set(start_height) != {"absolute"}
                or definition["project_start_to_heightmap"] != "OCEAN_FLOOR_WG"
                or set(definition) - {"type", "start_pool", "obstructed_start_pool", "size", "max_distance_from_center", "biomes",
                                       "step", "start_height", "project_start_to_heightmap", "use_expansion_hack",
                                       "spawn_overrides", "terrain_adaptation", "rotation", "stargate_modifiers", "dhd_modifiers"}):
            raise ValueError(f"{structure} no longer uses the supported Java pedestal definition")
        path = identifier_path(structure, "worldgen/structure", ".json")
        output = {key: definition[key] for key in ("biomes", "step", "spawn_overrides", "terrain_adaptation") if key in definition}
        output.update(type=NATIVE_TYPE, pedestal=structure)
        write_json(data / path, output)
        native_entries.append(entry)
        report["deferred_structure_generation"].pop(path.as_posix())

    write_json(data / identifier_path(NATIVE_SET, "worldgen/structure_set", ".json"), {
        "structures": native_entries,
        "placement": {"type": "minecraft:random_spread", "spacing": 1, "separation": 0, "salt": salt},
    })
    report["automatic_gate_structures"] = [entry["structure"] for entry in native_entries]
    original_relative = identifier_path(PEDESTAL_SET, "worldgen/structure_set", ".json").as_posix()
    report["deferred_structure_generation"][original_relative] += (
        f"; {len(native_entries)} of {len(original_set['structures'])} original members run in {NATIVE_SET}"
        " with the original seed guard and effective Java chunk bounds"
    )
    return "\n".join([
        "// Generated from original Java pedestal data and structure NBT.",
        constants, "pub(super) static PEDESTALS: &[Pedestal] = &[", *definitions, "];",
        "pub(super) static POOLS: &[(&str, Option<usize>, &[(&str, i32)])] = &[", *pools, "];", "",
    ])
