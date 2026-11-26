"""Generate the original buried Stargate set and pool pieces for the single-gate worker."""
import json
import re

from stage_generation_config import load_generation_settings, stargate_axes
from stage_assets import read_json, write_json
from stage_cartouches import advance_engraving_step, steps
from stage_gate_structures import BASE, DHD, RING, ROTATIONS, convert_gate_template, identifier_path, render_pedestal
from stage_gate_structures import supported_states

SET = "sgjourney:buried_stargate"
NATIVE = "stargatejourney_dev:buried_gate"


def buried_bounds(java, settings=None):
    return stargate_axes(java, settings or load_generation_settings(java), buried=True)


def generate(source, data, prepared, report, settings=None):
    java = source.parents[1] / "java/net/povstalec/sgjourney/common"
    set_path = identifier_path(SET,"worldgen/structure_set",".json")
    original = read_json(source/set_path)
    placement = original["placement"]
    if set(placement) != {"type","salt","locate_offset"} or placement["type"] != "sgjourney:buried_stargate_placement":
        raise ValueError("Unsupported original buried gate set")
    lines = ["pub(super) mod buried {", "use super::super::{Pedestal, Compound, Tag};",
             f"pub(in super::super) const AXIS_DEFAULTS:[[i32;2];2]={buried_bounds(java, settings)};",
             f"pub(in super::super) const SALT:i32={placement['salt']};","pub(in super::super) static PEDESTALS:&[Pedestal]=&["]
    pieces, pools, enabled = [], [], []
    try:
        import nbtlib as nbt
    except ImportError:
        report["deferred_structure_templates"][SET] = "Original buried structure gates need NBT conversion"
        nbt = None
    step = dict(steps(java))
    for entry in original["structures"] if nbt else []:
        name = entry["structure"]
        path = identifier_path(name,"worldgen/structure",".json")
        definition = read_json(source/path)
        if definition["biomes"].lstrip("#") in report["deferred_biome_tags"]:
            continue
        if (definition["type"]!=SET or definition["size"]!=1 or definition["use_expansion_hack"]
                or definition["project_start_to_heightmap"]!="OCEAN_FLOOR_WG" or set(definition["start_height"])!={"absolute"}
                or definition["rotation"] not in ROTATIONS or set(definition)-{"type","start_pool","size","max_distance_from_center",
                    "biomes","step","start_height","project_start_to_heightmap","use_expansion_hack","spawn_overrides","rotation"}):
            raise ValueError(f"Unsupported buried settings for {name}")
        template, _, pool, id = convert_gate_template(source,data,report,nbt,name)
        element, = pool["elements"]
        if (element["weight"] != 1 or pool["fallback"] != "minecraft:empty" or element["element"]["processors"] != "minecraft:empty"
                or element["element"]["projection"] != "rigid" or template["entities"] or "palettes" in template):
            raise ValueError(f"Unsupported buried template {id}")
        extra = {str(s["Name"]) for s in template["palette"] if s["Name"].startswith("sgjourney:")}
        allowed = {BASE, RING, DHD, "sgjourney:red_sandstone_glyphs","sgjourney:sandstone_hieroglyphs"} | {
            f"sgjourney:{material}_{kind}" for material in ("stone","sandstone","red_sandstone") for kind in ("symbol","cartouche")}
        if extra - allowed or any(s["Name"] in {"minecraft:jigsaw","minecraft:structure_block"} for s in template["palette"]):
            raise ValueError(f"Unsupported blocks in buried template {id}: {extra - allowed}")
        for b in template["blocks"]:
            payload = b.get("nbt",{})
            block = str(template["palette"][int(b["state"])]["Name"])
            if payload and payload.get("id") != block:
                raise ValueError(f"Unexpected buried entity {payload.get('id')} in {id}")
            if block.endswith(("_cartouche", "_symbol")) and advance_engraving_step(payload, step, nbt):
                if "address_table" in payload and not (source / identifier_path(str(payload["address_table"]),"sgjourney/address_table",".json")).is_file():
                    raise ValueError(f"Missing buried cartouche address table in {id}")
        names = supported_states(template,prepared,id,extra)
        pieces.append(render_pedestal(template,id,definition["start_height"]["absolute"],names,beard=False))
        turns = ROTATIONS.index(definition["rotation"])
        pools.append(f'({json.dumps(name)},Some({turns}),&[({json.dumps(id)},1)]),')
        converted = {k:definition[k] for k in ("biomes","step","spawn_overrides")}
        write_json(data/path,{**converted,"type":NATIVE,"pedestal":name})
        enabled.append(entry)
        report["deferred_structure_generation"].pop(path.as_posix())
        report["converted_gate_templates"][id]["automatic_placement"] = True
    if enabled:
        write_json(data/set_path, {"structures":enabled,"placement":{"type":"minecraft:random_spread","spacing":1,
                        "separation":0,"salt":placement["salt"],"locate_offset":placement["locate_offset"]}})
        report["buried_gate_structures"] = [entry["structure"] for entry in enabled]
        if enabled == original["structures"]:
            report["deferred_structure_generation"].pop(set_path.as_posix())
    return "\n".join([*lines,*pieces,"];", "pub(in super::super) static POOLS:&[(&str,Option<usize>,&[(&str,i32)])]=&[",
                      *pools,"];","}",""])

