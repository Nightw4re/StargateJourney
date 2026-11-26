"""Stage Universe single-piece sets with the source unique-placement codec and station machinery."""
import json
import re
from stage_assets import read_json, write_json
from stage_gate_frames import original_layout
from stage_gate_structures import (DHD_MARKER, GATE_MARKER, PEGASUS_BASE, placement_defaults, convert_gate_template, identifier_path, java_absolute_offset,
                                  obstructed_selection, offset, render_pedestal, save_template, unique_entry, supported_states)

BASE = "sgjourney:universe_stargate"
RING = "sgjourney:universe_ring"
CONSOLE = "sgjourney:classic_dhd"
TYPE = "stargatejourney_dev:unique_gate_site"


def axes(java, placement):
    text = (java/"world/UniqueStructurePlacement.java").read_text()
    codec = text.split("public UniqueStructurePlacement(",1)[0]
    keys = set(re.findall(r'optionalFieldOf\("([^"]+)"',codec))
    if not {"x","z",*(f"{axis}_{field}" for axis in ("x","z") for field in ("chunk_offset","bound_min","bound_max"))} <= keys:
        raise ValueError("Upstream unique placement codec changed")
    max_bound = int(re.search(r'int MAX_BOUND\s*=\s*(\d+)',text)[1])
    for axis in ("X","Z"):
        for method,field,fallback in (("Offset","Offset","0"),("BoundMin","BoundMin","0"),("BoundMax","BoundMax","MAX_BOUND")):
            rule = f"return this.chunk{field}{axis} == null ? {fallback} : this.chunk{field}{axis};"
            if rule not in text:
                raise ValueError(f"Changed upstream unique position default {field}{axis}")
    result = []
    for axis in ("x","z"):
        fixed = placement.get(axis)
        offset = placement.get(axis+"_chunk_offset",0)
        lo,hi = placement.get(axis+"_bound_min",0),placement.get(axis+"_bound_max",max_bound)
        if lo < 0 or hi < lo or hi > max_bound:
            raise ValueError("Invalid original unique placement bounds")
        result.append((fixed,offset,lo,hi))
    return result


def target_states(template, data, prepared, id):
    catalog = read_json(prepared/"model-states.json")
    names = {str(s["Name"]) for s in template["palette"] if str(s["Name"]).startswith("sgjourney:")}
    schemas = {}
    for key in names:
        schema = read_json(data/identifier_path(key,"horizon/block",".json"))
        inherited = catalog.get(schema["template"],{}).get("schema",{})
        properties = dict(inherited)
        for prop,d in schema.get("state_properties",{}).items():
            if d["type"] == "boolean":
                properties[prop] = {"named":["true","false"]}
            elif d["type"] == "enum":
                properties[prop] = {"named":d["values"]}
            elif d["type"] in ("int","integer"):
                properties[prop] = {"integer":[d["min"],d["max"]]}
            else:
                raise ValueError(f"{id}: unknown target {key}.{prop} domain")
        schemas[key] = properties
    for s in template["palette"]:
        key = str(s["Name"])
        if key not in schemas:
            continue
        props = s.get("Properties",{})
        for prop,val in props.items():
            domain = schemas[key].get(prop,{})
            value = str(val)
            valid = (value in domain.get("named",[]) or ("integer" in domain and value.lstrip("-").isdigit()
                     and domain["integer"][0] <= int(value) <= domain["integer"][1]))
            if not valid:
                raise ValueError(f"{id}: target does not represent {key}[{prop}={value}]")
    return supported_states(template,prepared,id,names)


def prepare_piece(source, data, prepared, staged_data, nbt, definition, structure, element, *, write_template=True):
    id = element["location"]
    path = identifier_path(id,"structure",".nbt")
    t = nbt.load(source/path)
    if t["entities"] or "palettes" in t or any(s["Name"] in ("minecraft:jigsaw","minecraft:structure_block") for s in t["palette"]):
        raise ValueError(f"{id}: template no longer consists of a single piece")
    base = unique_entry(t["blocks"],t["palette"],BASE)
    frame = original_layout(t["blocks"],t["palette"],base,source,RING)
    props = t["palette"][int(base["state"])]["Properties"]
    if props.pop("waterlogged")!="false" or props.pop("stargate_part")!="base":
        raise ValueError(f"{id}: unsupported Universe gate base")
    props["assembled"]=nbt.String("true")
    console = [b for b in t["blocks"] if b.get("nbt",{}).get("id")==CONSOLE]
    if len(console)>1:
        raise ValueError(f"{id}: multiple Universe DHDs")
    marker = nbt.Compound({"structure":nbt.String(structure),"source_facing":nbt.String(frame["facing"])})
    gate = definition.get("stargate_modifiers",{})
    if set(gate)-{"primary","protected","address","display_id","upgraded"} or set(definition.get("dhd_modifiers",{}))-{"protected"}:
        raise ValueError(f"{id}: unsupported source gate modifiers")
    base_class=(source.parents[1]/"java/net/povstalec/sgjourney/common/structures/StargateStructure.java").read_text()
    if any(token not in base_class for token in ("stargate.setPrimary();", "stargate.setProtected(true);", "stargate.set9ChevronAddress(address.address());",
            "stargate.set9ChevronAddress(BlockEntityList.get(level.getLevel()).generate9ChevronAddress(randomSource));",
            "address.isRandomizable() && StargateNetworkSettings.get(level.getLevel()).randomizeAddresses()")):
        raise ValueError(f"{id}: changed Java structure modifier semantics")
    entity=(source.parents[1]/"java/net/povstalec/sgjourney/common/block_entities/stargate/AbstractStargateEntity.java").read_text()
    for field,method,constant in [("display_id","displayID","DISPLAY_ID"),("upgraded","upgraded","UPGRADED")]:
        if gate.get(field,False):
            if not re.search(rf"if\({method}\)\s*stargate\.{method}\(\);",base_class) or not re.search(rf"if\({method}\)\s*tag\.putBoolean\({constant}, true\);",entity):
                raise ValueError(f"{id}: unsupported original {field} modifier")
            key=re.search(rf'{constant}\s*=\s*"([^"]+)";',entity)[1]
            base["nbt"][key]=nbt.Byte(1)
    marker["primary"] = nbt.Byte(gate.get("primary",False))
    marker["protected"] = nbt.Byte(gate.get("protected",False))
    if "address" in gate:
        a = gate["address"]
        if set(a)-{"symbols","randomizable"} or len(a["symbols"])!=9 or a["symbols"][-1]!=0:
            raise ValueError(f"{id}: invalid original nine-chevron modifier")
        marker["requested_address"]=nbt.IntArray(a["symbols"])
        marker["randomizable"]=nbt.Byte(a.get("randomizable",False))
    if console:
        panel=console[0]
        facing=str(t["palette"][int(panel["state"])]["Properties"]["facing"])
        to_panel=offset(panel["pos"],base["pos"])
        to_gate=offset(base["pos"],panel["pos"])
        if (java_absolute_offset(frame["facing"],base["nbt"]["dhd_pos"])!=to_panel
                or java_absolute_offset(facing,panel["nbt"]["stargate_pos"])!=to_gate):
            raise ValueError(f"{id}: invalid station gate/DHD transforms")
        marker["dhd_offset"]=nbt.IntArray(to_panel)
        panel["nbt"][DHD_MARKER]=nbt.Compound({"structure":nbt.String(structure),"source_facing":nbt.String(facing),
                "gate_offset":nbt.IntArray(to_gate),"protected":nbt.Byte(definition.get("dhd_modifiers",{}).get("protected",False))})
    elif "dhd_pos" in base["nbt"]:
        raise ValueError(f"{id}: saved DHD offset without a DHD")
    base["nbt"][GATE_MARKER]=marker
    from stage_cartouches import steps
    phases=dict(steps(source.parents[1]/"java/net/povstalec/sgjourney/common"))
    for element in [base,*console]:
        if type(element["nbt"].get("generation_step")) is nbt.Byte and int(element["nbt"]["generation_step"])==phases["SETUP"]:
            element["nbt"]["generation_step"]=nbt.Byte(phases["READY"])
    for b in t["blocks"]:
        payload=b.get("nbt")
        if payload is None:
            continue
        block=str(t["palette"][int(b["state"])]["Name"])
        if payload.get("id")!=block or block not in {BASE,CONSOLE,"sgjourney:basic_interface","minecraft:comparator"}:
            raise ValueError(f"{id}: unsupported original block entity {block}")
    names=target_states(t,staged_data,prepared,id)
    if write_template:
        save_template(data/path,t)
    return id,t,names


def generate(source, data, prepared, staged_data, report, settings=None):
    java=source.parents[1]/"java/net/povstalec/sgjourney/common"
    try:
        import nbtlib as nbt
    except ImportError:
        nbt=None
    templates, pools, sites = [],[],[]
    root=source/"sgjourney/worldgen/structure_set"
    for set_path in sorted(root.rglob("*.json")) if nbt else []:
        original=read_json(set_path)
        placement=original["placement"]
        if placement["type"] not in ("sgjourney:unique_placement","sgjourney:stargate_placement"):
            continue
        enabled=[]
        for row in original["structures"]:
            name=row["structure"]
            relative=identifier_path(name,"worldgen/structure",".json")
            d=read_json(source/relative)
            outpost=d["type"]=="sgjourney:stargate_outpost" and placement["type"]=="sgjourney:stargate_placement"
            if not outpost and (placement["type"]!="sgjourney:unique_placement" or d["type"] not in {"sgjourney:stargate_pedestal","sgjourney:stargate_void_structure"}):
                continue
            if d["biomes"].lstrip("#") in report["deferred_biome_tags"]:
                continue
            if d["size"]<1 or d["use_expansion_hack"] or d.get("terrain_adaptation","none") not in {"none","beard_thin"}:
                raise ValueError(f"{name}: new original unique structure layout")
            allowed={"biomes","start_pool","obstructed_start_pool","type","size","max_distance_from_center","step","start_height",
                     "use_expansion_hack","terrain_adaptation","spawn_overrides","stargate_modifiers","dhd_modifiers","project_start_to_heightmap"}
            if set(d)-allowed:
                raise ValueError(f"{name}: unsupported unique site fields {set(d)-allowed}")
            pool_id=d["start_pool"]
            if "obstructed_start_pool" in d and obstructed_selection(java, settings)[1]:
                pool_id=d["obstructed_start_pool"]
            pool=read_json(source/identifier_path(pool_id,"worldgen/template_pool",".json"))
            entry,=pool["elements"]
            element=entry["element"]
            if pool["fallback"]!="minecraft:empty" or element.get("element_type")!="minecraft:single_pool_element" or element["projection"]!="rigid" or element["processors"]!="minecraft:empty":
                raise ValueError(f"{name}: changed source pool")
            cfg=d["start_height"]
            if set(cfg)=={"absolute"}:
                lo=hi=cfg["absolute"]
            elif cfg.get("type")=="minecraft:uniform" and set(cfg)=={"type","min_inclusive","max_inclusive"}:
                lo,hi=cfg["min_inclusive"]["absolute"],cfg["max_inclusive"]["absolute"]
            else:
                raise ValueError(f"{name}: unsupported height distribution")
            projected=d.get("project_start_to_heightmap")
            if projected not in (None,"OCEAN_FLOOR_WG","WORLD_SURFACE_WG"):
                raise ValueError(f"{name}: unsupported start heightmap")
            try:
                if outpost:
                    t,_,_,id=convert_gate_template(source,data,report,nbt,name,entry,staged_data=staged_data)
                    if (not any(s["Name"]==PEGASUS_BASE for s in t["palette"]) or t["entities"] or "palettes" in t
                            or any(s["Name"] in {"minecraft:jigsaw","minecraft:structure_block"} for s in t["palette"])):
                        raise ValueError(f"{name}: additional outpost pieces require a connector graph")
                    blocks=target_states(t,staged_data,prepared,id)
                else:
                    id,t,blocks=prepare_piece(source,data,prepared,staged_data,nbt,d,name,element)
            except (FileNotFoundError,ValueError) as error:
                report["deferred_structure_generation"][relative.as_posix()]=str(error)
                continue
            templates.append(render_pedestal(t,id,0,blocks,beard=d.get("terrain_adaptation")=="beard_thin"))
            pools.append(f'({json.dumps(name)},None,&[({json.dumps(id)},{entry["weight"]})]),')
            coords=[(None,offset,0,bound) for offset,bound in placement_defaults(source, settings)] if outpost else axes(java,placement)
            rust_axes=",".join(f"({'None' if f is None else 'Some('+str(f)+')'},{o},{low},{high})" for f,o,low,high in coords)
            heightmap={None:"None","OCEAN_FLOOR_WG":"Some(HeightmapType::OceanFloorWg)","WORLD_SURFACE_WG":"Some(HeightmapType::WorldSurfaceWg)"}[projected]
            sites.append(f'Site{{id:{json.dumps(name)},salt:{placement["salt"]},axes:[{rust_axes}],height:[{lo},{hi}],heightmap:{heightmap}}},')
            write_json(data/relative,{**{k:d[k] for k in ("biomes","step","spawn_overrides","terrain_adaptation") if k in d},"type":TYPE,"pedestal":name})
            report["deferred_structure_generation"].pop(relative.as_posix())
            report["automatic_gate_structures"].append(name)
            report.setdefault("unique_gate_sites",{})[name]={"selected_pool":pool_id,"template":id,"axes":coords,
                  "start_height":[lo,hi],"project_start_to_heightmap":projected,"original_ignored_codec_fields":sorted(set(placement)-{
                  "type","salt","locate_offset","x","z","x_chunk_offset","z_chunk_offset","x_bound_min","z_bound_min","x_bound_max","z_bound_max"})}
            enabled.append(row)
        if enabled:
            target=set_path.relative_to(source)
            write_json(data/target,{"structures":enabled,"placement":{"type":"minecraft:random_spread","spacing":1,"separation":0,
                "salt":placement["salt"],**({"locate_offset":placement["locate_offset"]} if "locate_offset" in placement else {})}})
            if enabled==original["structures"]:
                report["deferred_structure_generation"].pop(target.as_posix())
    return "\n".join(["pub(super) mod unique_sites {","use super::super::{Compound,Tag,Pedestal,Site,HeightmapType};",
                  "pub(in super::super) static PEDESTALS:&[Pedestal]=&[",*templates,"];",
                  "pub(in super::super) static POOLS:&[(&str,Option<usize>,&[(&str,i32)])]=&[",*pools,"];",
                  "pub(in super::super) static SITES:&[Site]=&[",*sites,"];","}",""])

