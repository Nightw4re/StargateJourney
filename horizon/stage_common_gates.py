"""Convert configured random-spread Milky Way gate pools and their original modifiers."""
import json
import re

from stage_assets import read_json, structure_source, write_json
from stage_gate_structures import BASE, DHD, RING, PEDESTAL_ENTITIES, convert_gate_template, identifier_path, render_pedestal
from stage_gate_structures import supported_states

SET = "common_stargates:common_stargate"


def generate(source, data, prepared, report, setting, staged_data=None):
    set_path = identifier_path(SET,"worldgen/structure_set",".json")
    original = read_json(source/set_path)
    if (set(original["placement"]) != {"type","spacing","separation","salt"}
            or original["placement"]["type"] != "minecraft:random_spread"):
        raise ValueError("Original common Stargate spread changed")
    java = source.parents[1]/"java/net/povstalec/sgjourney/common"
    checks = re.sub(r"\s+", "", (java/"structures/CommonStargate.java").read_text(encoding="utf-8"))
    if ("context.chunkGenerator().getFirstOccupiedHeight(chunkpos.getMinBlockX(),chunkpos.getMinBlockZ(),Heightmap.Types.WORLD_SURFACE," not in checks
            or "return!columnOfBlocks.getBlock(landHeight).isAir();" not in checks):
        raise ValueError("Unsupported common Stargate surface predicate")
    if not setting:
        write_json(data / "common_stargates/tags/worldgen/biome/horizon_common_disabled.json", {"replace":False,"values":[]})
    templates, pools, heights, enabled = [], [], [], []
    temporary_report = {"converted_gate_templates":{}}
    try:
        import nbtlib as nbt
    except ImportError:
        nbt = None
    # Slot-free definitions remain addressable through /place structure. Adding
    # them to the natural set would change both biome selection and probabilities.
    assigned = {row["structure"] for ns in ("common_stargates","sgjourney")
                for p in (source/ns/"worldgen/structure_set").glob("*.json") for row in structure_source(p)["structures"]}
    standalone = []
    for ns in ("common_stargates","sgjourney"):
        root = source/ns/"worldgen/structure"
        for p in (root/"stargate/milky_way/pedestal").glob("*.json"):
            id = ns+":"+p.relative_to(root).with_suffix("").as_posix()
            if id not in assigned:
                standalone.append(id)
    registered = []
    for name in ([m["structure"] for m in original["structures"]]+standalone) if nbt else []:
        path = identifier_path(name,"worldgen/structure",".json")
        d = read_json(source/path)
        common_predicate = d["type"] == "sgjourney:common_stargate"
        if not ((common_predicate and d.get("common_stargates") is True)
                or (name in standalone and d["type"]=="sgjourney:stargate_pedestal" and "common_stargates" not in d)):
            raise ValueError(f"New structure primitive for {name}")
        if staged_data is None and not name.split(":",1)[1].startswith("stargate/milky_way/"):
            report["deferred_structure_generation"][path.as_posix()] = "requires the original Pegasus or Universe gate and matching DHD runtime"
            continue
        active = not common_predicate or setting
        if active and d["biomes"].lstrip("#") in report["deferred_biome_tags"]:
            continue
        cfg=d["start_height"]
        projected = d.get("project_start_to_heightmap")
        if set(cfg) == {"absolute"}:
            lo=hi=int(cfg["absolute"])
        elif (cfg.get("type")=="minecraft:uniform" and set(cfg)=={"type","min_inclusive","max_inclusive"}
              and set(cfg["min_inclusive"])=={"absolute"} and set(cfg["max_inclusive"])=={"absolute"}):
            lo,hi=cfg["min_inclusive"]["absolute"],cfg["max_inclusive"]["absolute"]
        else:
            raise ValueError(f"New common Stargate height provider for {name}")
        if (projected not in (None,"OCEAN_FLOOR_WG","WORLD_SURFACE_WG") or d["use_expansion_hack"] or d["size"]<1
                or d.get("terrain_adaptation","none") not in ("beard_thin","none")
                or set(d)-{"type","start_pool","size","max_distance_from_center","biomes","step","start_height",
                    "project_start_to_heightmap","use_expansion_hack","spawn_overrides","terrain_adaptation","common_stargates","stargate_modifiers","dhd_modifiers"}):
            raise ValueError(f"New common Stargate structure rule for {name}")
        pool = read_json(source/identifier_path(d["start_pool"],"worldgen/template_pool",".json"))
        if pool["fallback"] != "minecraft:empty":
            raise ValueError(f"New pool fallback for {name}")
        choices, members = [], []
        try:
            for e in pool["elements"]:
                element = e["element"]
                if (not 1<=e["weight"]<=150 or element.get("element_type")!="minecraft:single_pool_element"
                        or element["projection"]!="rigid" or element["processors"]!="minecraft:empty"):
                    raise ValueError(f"Unsupported weighted element for {name}")
                # A single source NBT can back both the unique primary gate and a common
                # upgraded gate. Keep per-structure overrides out of the shared template.
                id = element["location"]
                original_template = nbt.load(source/identifier_path(id,"structure",".nbt"))
                original_blocks = {str(s["Name"]) for s in original_template["palette"]}
                if "sgjourney:universe_stargate" in original_blocks:
                    from stage_universe_structures import prepare_piece
                    id,template,names = prepare_piece(source,data,prepared,staged_data,nbt,d,name,element,write_template=False)
                else:
                    template,_,_,id = convert_gate_template(source,data,temporary_report,nbt,name,e,write_template=False,staged_data=staged_data)
                    if "sgjourney:pegasus_stargate" in original_blocks:
                        from stage_universe_structures import target_states
                        names=target_states(template,staged_data,prepared,id)
                    else:
                        names=supported_states(template, prepared, id, PEDESTAL_ENTITIES|{RING})
                if template["entities"] or "palettes" in template or any(s["Name"] in {"minecraft:jigsaw","minecraft:structure_block"} for s in template["palette"]):
                    raise ValueError(f"Unsupported extra pieces/entities in {id}")
                entities = [b["nbt"] for b in template["blocks"] if "nbt" in b]
                if any(str(e["id"]) not in PEDESTAL_ENTITIES|{"sgjourney:pegasus_dhd","sgjourney:pegasus_stargate","sgjourney:universe_stargate","sgjourney:basic_interface","minecraft:comparator","minecraft:campfire","minecraft:sculk_sensor","minecraft:sculk_catalyst","minecraft:skull"} for e in entities):
                    raise ValueError(f"Unconverted block entity in {id}")
                unique = name+"@"+id
                members.append(render_pedestal(template,unique,0,names,beard=d.get("terrain_adaptation")=="beard_thin"))
                choices.append(f"({json.dumps(unique)},{e['weight']})")
        except ValueError as error:
            report["deferred_structure_generation"][path.as_posix()] = str(error)
            continue
        templates.extend(members)
        pools.append(f"({json.dumps(name)},None,&[{','.join(choices)}]),")
        heightmap={None:"None","OCEAN_FLOOR_WG":"Some(HeightmapType::OceanFloorWg)","WORLD_SURFACE_WG":"Some(HeightmapType::WorldSurfaceWg)"}[projected]
        heights.append(f"({json.dumps(name)},{lo},{hi},{heightmap},{str(common_predicate).lower()}),")
        out = {k:d[k] for k in ("step","spawn_overrides","terrain_adaptation") if k in d}
        out["biomes"] = d["biomes"] if active else "#common_stargates:horizon_common_disabled"
        write_json(data/path,{**out,"type":"stargatejourney_dev:common_gate", "pedestal":name})
        report["deferred_structure_generation"].pop(path.as_posix())
        registered.append(name)
    enabled = [row for row in original["structures"] if row["structure"] in registered]
    report["standalone_gate_structures"] = sorted(set(standalone) & set(registered))
    if enabled:
        write_json(data/set_path, {"structures":enabled, "placement":original["placement"]})
        if enabled == original["structures"]:
            report["deferred_structure_generation"].pop(set_path.as_posix())
        else:
            report["deferred_structure_generation"][set_path.as_posix()] = f"{len(enabled)}/{len(original['structures'])} members supported; see individual definitions"
    report["common_gate_structures"] = [member["structure"] for member in enabled]
    return "\n".join(["pub(super) mod common {", "use super::super::{Pedestal,Compound,Tag,HeightmapType};",
        "pub(in super::super) static PEDESTALS:&[Pedestal]=&[", *templates, "];",
        "pub(in super::super) static POOLS:&[(&str,Option<usize>,&[(&str,i32)])]=&[", *pools, "];",
        "pub(in super::super) static HEIGHTS:&[(&str,i32,i32,Option<HeightmapType>,bool)]=&[",*heights,"];","}",""])

