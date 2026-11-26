"""Translate the single-piece temple pools selected by StargateStructure#getStartPool."""

from stage_assets import read_json, write_json
from stage_gate_structures import BASE, DHD, RING, convert_gate_template, identifier_path, render_pedestal, obstructed_selection, save_template, supported_states

TYPE = "stargatejourney_dev:nether_gate_temple"
FAMILY = "sgjourney:stargate_temple"
EMPTY = "pub(super) static TEMPLE: Option<Temple> = None;\n"
HEADER = "use super::{Temple, Pedestal, Compound, Tag};\n"


def stage_nether_temple(source, data, prepared, report):
    try:
        import nbtlib as nbt
    except ImportError:
        return HEADER + EMPTY
    original = read_json(source / identifier_path(FAMILY, "worldgen/structure_set", ".json"))
    java = source.parents[1] / "java/net/povstalec/sgjourney/common"
    default_obstructed, obstructed = obstructed_selection(java)
    structures = []
    for member in original["structures"]:
        name = member["structure"]
        path = identifier_path(name, "worldgen/structure", ".json")
        definition = read_json(source / path)
        if definition["type"] != FAMILY or "obstructed_start_pool" not in definition:
            continue
        if (definition["biomes"].removeprefix("#") in report["deferred_biome_tags"]
                or "project_start_to_heightmap" in definition):
            continue
        if (definition["size"] != 1 or definition["use_expansion_hack"] or definition.get("terrain_adaptation") != "beard_thin"
                or set(definition) - {"type","start_pool","obstructed_start_pool","size","max_distance_from_center",
                    "biomes","step","start_height","use_expansion_hack","spawn_overrides","terrain_adaptation","stargate_modifiers","dhd_modifiers"}):
            raise ValueError(f"{name} no longer uses a single unprojected root")
        height = definition["start_height"]
        if (set(height) != {"type","min_inclusive","max_inclusive"} or height["type"] != "minecraft:uniform"
                or any(set(height[k]) != {"absolute"} for k in ("min_inclusive","max_inclusive"))):
            raise ValueError(f"{name} no longer uses a uniform absolute start height")
        lo, hi = [height[k]["absolute"] for k in ("min_inclusive","max_inclusive")]
        if lo > hi:
            raise ValueError(f"Invalid start bounds for {name}")
        pools = [definition["start_pool"], definition["obstructed_start_pool"]]
        pieces = []
        identifiers = []
        for pool_id in pools:
            pool = read_json(source / identifier_path(pool_id, "worldgen/template_pool", ".json"))
            entry, = pool["elements"]
            if (entry["weight"] != 1 or pool["fallback"] != "minecraft:empty" or
                    entry["element"] != {"element_type":"minecraft:single_pool_element","processors":"minecraft:empty",
                                         "projection":"rigid","location":entry["element"]["location"]}):
                raise ValueError(f"{pool_id} is no longer a rigid unprocessed single-piece pool")
            template, _, _, identifier = convert_gate_template(source, data, report, nbt, name, entry)
            if template["entities"] or "palettes" in template or any(b["nbt"].get("id") not in (BASE,DHD)
                    for b in template["blocks"] if "nbt" in b):
                raise ValueError(f"{identifier} contains additional game entities")
            names = supported_states(template, prepared, identifier)
            if "minecraft:jigsaw" in names or "minecraft:structure_block" in names:
                raise ValueError(f"{identifier} now contains runtime structure markers")
            # The staged NBT and the native worker must reference the same target block states.
            save_template(data / identifier_path(identifier, "structure", ".nbt"), template)
            piece = render_pedestal(template, identifier, 0, names).strip().removesuffix(",")
            pieces.append(piece)
            identifiers.append(identifier)
        active = int(obstructed)
        identifier, pool_id = identifiers[active], pools[active]
        structures.append(f"Temple {{ salt: {original['placement']['salt']}, min_y: {lo}, max_y: {hi}, "
                          f"active: {active}, pieces: [{', '.join(pieces)}] }}")
        converted = {k:definition[k] for k in ("biomes","spawn_overrides","step","terrain_adaptation")}
        write_json(data / path, {**converted,"type": TYPE})
        report["deferred_structure_generation"].pop(path.as_posix())
        report["automatic_gate_structures"].append(name)
        report["converted_gate_templates"][identifier]["automatic_placement"] = True
        report["nether_temple"] = {"structure":name,"pool":pool_id,"template":identifier,"height":[lo,hi],
                                  "java_default_obstructed": default_obstructed, "obstructed": obstructed}
    if len(structures) > 1:
        raise ValueError("More than one unprojected gate temple now requires native type dispatch")
    return HEADER + (f"pub(super) static TEMPLE: Option<Temple> = Some({structures[0]});\n" if structures else EMPTY)

