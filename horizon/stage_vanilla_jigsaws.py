"""Route unassigned SGJourney temples to the engine's jigsaw codec when their contents are vanilla."""
from stage_assets import read_json, structure_source, write_json
from stage_gate_structures import identifier_path


def stage(source,data,prepared,report):
    try:
        import nbtlib as nbt
    except ImportError:
        return
    assigned={entry["structure"] for ns in ("sgjourney","common_stargates")
              for p in (source/ns/"worldgen/structure_set").glob("*.json") for entry in structure_source(p)["structures"]}
    for path in (source/"sgjourney/worldgen/structure").rglob("*.json"):
        definition=read_json(path)
        name="sgjourney:"+path.relative_to(source/"sgjourney/worldgen/structure").with_suffix("").as_posix()
        if name in assigned or definition["type"]!="sgjourney:stargate_temple":
            continue
        if set(definition)-{"type","start_pool","size","max_distance_from_center","biomes","step","start_height",
                           "project_start_to_heightmap","use_expansion_hack","spawn_overrides","terrain_adaptation"}:
            continue
        if definition["biomes"].lstrip("#") in report["deferred_biome_tags"]:
            continue
        # Only the generic JigsawPlacement path is valid here. SGJourney's fixed
        # root rotation, extra checks, and structure-initialized machines need adapters.
        java=source.parents[1]/"java/net/povstalec/sgjourney/common/structures"
        superclass="".join((java/"SGJourneyStructure.java").read_text(encoding="utf-8").split())
        temple=(java/"StargateTemple.java").read_text(encoding="utf-8")
        if ("this.rotation==null?JigsawPlacement.addPieces(" not in superclass
                or "extraSpawningChecks(" in temple or "findGenerationPoint(" in temple):
            raise ValueError("Original StargateTemple no longer delegates to vanilla jigsaw placement")
        catalog=read_json(prepared/"model-states.json")
        pools=set()
        missing=set()
        templates=set()
        stack=[definition["start_pool"]]
        while stack:
            key=stack.pop()
            if key=="minecraft:empty" or key in pools or key in missing:
                continue
            p=source/identifier_path(key,"worldgen/template_pool",".json")
            if not p.is_file():
                missing.add(key)
                continue
            pool=read_json(p)
            pools.add(key)
            stack.append(pool["fallback"])
            for row in pool["elements"]:
                element=row["element"]
                if element["element_type"]!="minecraft:single_pool_element" or element["processors"]!="minecraft:empty":
                    raise ValueError(f"{key}: unsupported original element or structure processors")
                id=element["location"]
                if id in templates:
                    continue
                t=nbt.load(source/identifier_path(id,"structure",".nbt"))
                if t["entities"] or "palettes" in t or any(not str(s["Name"]).startswith("minecraft:") for s in t["palette"]):
                    raise ValueError(f"{id}: native jigsaw needs an adapter for the template contents")
                for state in t["palette"]:
                    block=str(state["Name"])
                    props={str(k):str(v) for k,v in state.get("Properties",{}).items()}
                    schema=catalog.get(block,{}).get("schema")
                    if schema is None or set(props)!=set(schema):
                        raise ValueError(f"{id}: target schema changed for {block}")
                    for k,value in props.items():
                        domain=schema[k]
                        if "named" in domain:
                            valid=value in domain["named"]
                        else:
                            lo,hi=domain["integer"]
                            valid=value.isdigit() and lo<=int(value)<=hi
                        if not valid:
                            raise ValueError(f"{id}: invalid target state {block}[{k}={value}]")
                for b in t["blocks"]:
                    if "nbt" in b:
                        if b["nbt"]["id"]!="minecraft:jigsaw":
                            raise ValueError(f"{id}: original block entity requires structure initialization")
                        stack.append(str(b["nbt"]["pool"]))
                templates.add(id)
        if definition["start_pool"] not in pools:
            continue
        relative=path.relative_to(source)
        write_json(data/relative,{**definition,"type":"minecraft:jigsaw"})
        report["deferred_structure_generation"].pop(relative.as_posix())
        report.setdefault("vanilla_jigsaw_structures",{})[name]={"templates":sorted(templates),"resolved_pools":sorted(pools),
            "unresolved_original_child_pools":sorted(missing),"natural_set":None}

