"""Stage Abydos's rigid jigsaw pieces and connector graph from original resources."""

import json
from collections import deque

from stage_assets import read_json, write_json
from stage_gate_structures import ABYDOS, identifier_path, render_pedestal


ABYDOS_SET = "sgjourney:stargate_temple"
NATIVE_SET = "sgjourney:horizon_abydos_pyramid"
NATIVE_TYPE = "stargatejourney_dev:abydos_pyramid"
CONNECTORS = {
    "north": [0, 0, -1], "east": [1, 0, 0], "south": [0, 0, 1], "west": [-1, 0, 0],
    "up": [0, 1, 0], "down": [0, -1, 0],
}
ROTATIONS = ["none", "clockwise_90", "clockwise_180", "counterclockwise_90"]
BLOCKS = {
    "minecraft:air", "minecraft:sandstone", "minecraft:smooth_sandstone", "minecraft:sandstone_wall",
    "minecraft:smooth_sandstone_stairs", "minecraft:smooth_sandstone_slab", "minecraft:polished_blackstone",
    "minecraft:polished_blackstone_wall", "minecraft:polished_blackstone_slab",
    "minecraft:polished_blackstone_stairs", "minecraft:orange_terracotta",
    "sgjourney:fire_pit", "sgjourney:sandstone_with_lapis", "sgjourney:goauld_transport_rings",
    "sgjourney:milky_way_stargate", "sgjourney:milky_way_ring", "sgjourney:milky_way_dhd",
}


def load_pool(nbt, source, staged, pool_id):
    pool = read_json(source / identifier_path(pool_id, "worldgen/template_pool", ".json"))
    entries = pool["elements"]
    expected = {"processors": "minecraft:empty", "projection": "rigid",
                "element_type": "minecraft:single_pool_element"}
    if (len(entries) != 1 or entries[0]["weight"] != 1 or pool["fallback"] != "minecraft:empty"
            or {key: value for key, value in entries[0]["element"].items() if key != "location"} != expected):
        raise ValueError(f"{pool_id} no longer uses a single rigid source piece with an empty fallback")
    template_id = entries[0]["element"]["location"]
    if not template_id.startswith(ABYDOS + "/"):
        raise ValueError(f"{pool_id} contains a template outside the original Abydos pyramid")
    path = identifier_path(template_id, "structure", ".nbt")
    template = nbt.load(staged / path)
    if "palettes" in template or template["entities"]:
        raise ValueError(f"{template_id} requires palette selection or entity placement")
    return template_id, template


def take_connectors(nbt, template_id, template):
    size = tuple(map(int, template["size"]))
    palette = template["palette"]
    connectors = []
    final_states = {str(state["Name"]): index for index, state in enumerate(palette) if "Properties" not in state}
    for block in template["blocks"]:
        state = palette[int(block["state"])]
        if state["Name"] != "minecraft:jigsaw":
            continue
        data = block.pop("nbt")
        orientation = str(state["Properties"]["orientation"]).split("_")
        front, top = (CONNECTORS[direction] for direction in orientation)
        pos = list(map(int, block["pos"]))
        attachment = [p + delta for p, delta in zip(pos, front)]
        if (data["joint"] != "rollable" or any(data.get(key, 0) != 0 for key in
                ("placement_priority", "selection_priority"))
                or all(0 <= value < limit for value, limit in zip(attachment, size))):
            raise ValueError(f"{template_id} uses different jigsaw attachment rules at {pos}")
        final = str(data["final_state"])
        if final not in ("minecraft:air", "minecraft:sandstone", "minecraft:smooth_sandstone"):
            raise ValueError(f"{template_id} has a new jigsaw final state: {final}")
        if final not in final_states:
            final_states[final] = len(palette)
            palette.append(nbt.Compound({"Name": nbt.String(final)}))
        block["state"] = nbt.Int(final_states[final])
        connectors.append((pos, front, str(data["name"]), str(data["target"]), str(data["pool"])))
    # JigsawReplacement substitutes the final state and discards the connector block entity.
    # Drop the now-unused jigsaw palette states while preserving every other palette entry.
    kept = [index for index, state in enumerate(palette) if state["Name"] != "minecraft:jigsaw"]
    mapping = {old: new for new, old in enumerate(kept)}
    template["palette"] = nbt.List[nbt.Compound]([palette[index] for index in kept])
    for block in template["blocks"]:
        block["state"] = nbt.Int(mapping[int(block["state"])])
    return connectors


def convert_abydos(source, data, report):
    original_set = read_json(source / identifier_path(ABYDOS_SET, "worldgen/structure_set", ".json"))
    placement = original_set["placement"]
    if placement.get("type") != "sgjourney:stargate_placement" or set(placement) != {"type", "salt"}:
        raise ValueError("The original Stargate temple set uses a different placement configuration")
    salt = placement["salt"]
    header = "// Generated from original Abydos pyramid pool graphs and structure NBT.\n"
    try:
        import nbtlib as nbt
    except ImportError:
        return header + "use super::Temple;\npub(super) static ABYDOS: Option<Temple> = None;\n"

    definition_path = identifier_path(ABYDOS, "worldgen/structure", ".json")
    definition = read_json(source / definition_path)
    if (definition["type"] != "sgjourney:stargate_temple" or definition["use_expansion_hack"]
            or set(definition["start_height"]) != {"absolute"}
            or definition["project_start_to_heightmap"] != "WORLD_SURFACE_WG"
            or definition["terrain_adaptation"] != "beard_thin" or "start_jigsaw_name" in definition
            or "obstructed_start_pool" in definition):
        raise ValueError("Abydos no longer uses the supported source jigsaw settings")
    turns = ROTATIONS.index(definition["rotation"])
    root_pool = definition["start_pool"]
    queue = deque([root_pool])
    pools = {}
    while queue:
        pool_id = queue.popleft()
        if pool_id == "minecraft:empty" or pool_id in pools:
            continue
        template_id, template = load_pool(nbt, source, data, pool_id)
        connectors = take_connectors(nbt, template_id, template)
        pools[pool_id] = (template_id, template, connectors)
        queue.extend(connector[-1] for connector in connectors)

    pool_indices = {pool_id: index for index, pool_id in enumerate(pools)}
    generated = []
    for template_id, template, connectors in pools.values():
        generated += ["        Template {", "            piece: " +
                      render_pedestal(template, template_id, 0, BLOCKS, "            ").lstrip(),
                      "            connectors: &["]
        for pos, front, name, target, pool in connectors:
            index = "&[]" if pool == "minecraft:empty" else f"&[{pool_indices[pool]}]"
            generated.append(f"                Connector {{ pos: {pos}, front: {front}, "
                             f"name: {json.dumps(name)}, target: {json.dumps(target)}, pool: {index} }},")
        generated += ["            ],", "        },"]

    converted = {key: definition[key] for key in ("biomes", "step", "spawn_overrides", "terrain_adaptation")}
    converted["type"] = NATIVE_TYPE
    write_json(data / definition_path, converted)
    enabled = {ABYDOS} | set(report["automatic_gate_structures"])
    entries = [entry for entry in original_set["structures"] if entry["structure"] in enabled]
    if sum(entry["structure"] == ABYDOS for entry in entries) != 1:
        raise ValueError("The original Stargate temple set no longer has one Abydos entry")
    write_json(data / identifier_path(NATIVE_SET, "worldgen/structure_set", ".json"), {
        "structures": entries,
        "placement": {"type": "minecraft:random_spread", "spacing": 1, "separation": 0, "salt": salt},
    })
    original_key = identifier_path(ABYDOS_SET, "worldgen/structure_set", ".json").as_posix()
    if entries == original_set["structures"]:
        report["deferred_structure_generation"].pop(original_key)
        report.setdefault("converted_structure_sets", {})[ABYDOS_SET] = NATIVE_SET
    else:
        report["deferred_structure_generation"][original_key] += (
            f"; {len(entries)} of {len(original_set['structures'])} members run in {NATIVE_SET} with the original seed guard"
        )
    report["deferred_structure_generation"].pop(definition_path.as_posix())
    report["automatic_gate_structures"].append(ABYDOS)
    report["converted_gate_templates"][pools[root_pool][0]]["automatic_placement"] = True
    report["abydos_pyramid"] = {
        "original_structure": ABYDOS, "root_pool": root_pool, "fixed_root_rotation": definition["rotation"],
        "maximum_depth": definition["size"], "placement_salt": salt,
        "templates": [entry[0] for entry in pools.values()],
        "terrain_difference": "The native piece API supports rigid piece beard density but has no junction-density hook",
    }
    return "\n".join([
        header, "use super::{Connector, Template, Temple};", "use super::super::{Compound, Pedestal, Tag};",
        "pub(super) static ABYDOS: Option<Temple> = Some(Temple {",
        f"    salt: {salt},", f"    roots: &[{pool_indices[root_pool]}],", f"    turns: {turns},",
        f"    depth: {definition['size']},", f"    radius: {definition['max_distance_from_center']},",
        f"    start_height: {definition['start_height']['absolute']},", "    templates: &[", *generated,
        "    ],", "});", "",
    ])
