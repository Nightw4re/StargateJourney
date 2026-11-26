"""Stage single-piece and connected Goa'uld temples from their original rigid pools."""
import json
from stage_house_entities import migrate_house_entity
from stage_abydos import take_connectors
from stage_cartouches import advance_engraving_step, steps
from stage_assets import read_json, write_json
from stage_gate_structures import identifier_path, render_pedestal
from stage_gate_structures import supported_states
from stage_secret_switches import rules as switch_rules

SET = "sgjourney:goauld_temple"
TYPE = "stargatejourney_dev:goauld_temple"
HEADER = "use super::{Pedestal, Compound, Tag};\nuse super::super::abydos::{Temple,Template,Connector};\n"


def rigid_graph(nbt, source, definition, prepared, staged_data):
    """Follow reachable weighted pools. The root draws one template after its rotation."""
    pools, pieces, queue = {}, {}, [definition["start_pool"]]
    switches, *_ = switch_rules(source.parents[1] / "java/net/povstalec/sgjourney/common")
    engraving_steps = dict(steps(source.parents[1] / "java/net/povstalec/sgjourney/common"))
    registry = read_json(prepared / "registries.json") if definition["type"] == "sgjourney:jaffa_house" else None
    spawners = set()
    projections = {}
    while queue:
        pool_id = queue.pop(0)
        if pool_id in pools or pool_id == "minecraft:empty":
            continue
        pool = read_json(source / identifier_path(pool_id, "worldgen/template_pool", ".json"))
        if pool["fallback"] != "minecraft:empty":
            raise ValueError(f"{pool_id}: requires a fallback pool")
        members = []
        for entry in pool["elements"]:
            element = entry["element"]
            if (element.get("projection") not in ("rigid","terrain_matching") or element.get("element_type") != "minecraft:single_pool_element"
                    or element.get("processors") != "minecraft:empty" or not 1 <= entry["weight"] <= 150):
                raise ValueError(f"{pool_id}: unsupported element or processors")
            id = element["location"]
            members.extend([id] * entry["weight"])
            projection = element["projection"]
            if projection != projections.setdefault(id,projection):
                raise ValueError(f"{id}: multiple projections for the same template")
            if id in pieces:
                continue
            template = nbt.load(source / identifier_path(id,"structure",".nbt"))
            if template["entities"] or "palettes" in template:
                raise ValueError(f"{id}: requires template entities or random palette")
            connectors = take_connectors(nbt, id, template)
            mods = {str(s["Name"]) for s in template["palette"] if str(s["Name"]).startswith("sgjourney:")}
            supported = {"sgjourney:golden_idol","sgjourney:fire_pit","sgjourney:goauld_ring_panel","sgjourney:goauld_transport_rings",
                         "sgjourney:red_sandstone_symbol","sgjourney:red_sandstone_with_gold","sgjourney:red_sandstone_with_lapis",
                         "sgjourney:sandstone_hieroglyphs","sgjourney:sandstone_with_gold","sgjourney:sandstone_with_lapis"}
            supported.update(switches)
            if mods - supported:
                raise ValueError(f"{id}: requires block behavior {sorted(mods-supported)}")
            if definition["type"] == "sgjourney:jaffa_house":
                for block in template["blocks"]:
                    e = block.get("nbt")
                    if e is None:
                        continue
                    # Modern bed state encodes both parts and dye without a block entity.
                    if (str(e["id"]) == "minecraft:bed" and set(e) == {"id"}
                            and "minecraft:bed" not in registry["minecraft:block_entity_type"]["entries"]):
                        del block["nbt"]
                        continue
                    migrate_house_entity(e, nbt, registry)
            entities = [b["nbt"] for b in template["blocks"] if "nbt" in b]
            if definition["type"] != "sgjourney:jaffa_house" and any(e["id"] not in {"minecraft:chest","sgjourney:goauld_ring_panel","sgjourney:goauld_transport_rings",
                                   "sgjourney:red_sandstone_symbol","minecraft:mob_spawner"} for e in entities):
                raise ValueError(f"{id}: unsupported structure block entity")
            for e in entities:
                if str(e["id"]).endswith("_symbol"):
                    advance_engraving_step(e, engraving_steps, nbt)
                if e["id"] != "minecraft:mob_spawner":
                    continue
                if registry is None:
                    registry = read_json(prepared / "registries.json")
                if (str(e["id"]) not in registry["minecraft:block_entity_type"]["entries"]
                        or set(e) != {"id","SpawnData","SpawnPotentials","MaxNearbyEntities","RequiredPlayerRange",
                                      "SpawnCount","MaxSpawnDelay","SpawnRange","Delay","MinSpawnDelay"}
                        or set(e["SpawnData"]) != {"entity"} or set(e["SpawnData"]["entity"]) != {"id"}
                        or e["SpawnPotentials"] or any(type(e[k]) != nbt.Short for k in e if k not in {"id","SpawnData","SpawnPotentials"})):
                    raise ValueError(f"{id}: unsupported source spawner data")
                mob = str(e["SpawnData"]["entity"]["id"])
                if mob not in registry["minecraft:entity_type"]["entries"]:
                    raise ValueError(f"{id}: unavailable spawner mob {mob}")
                spawners.add(mob)
            loot = {str(e["LootTable"]) for e in entities if "LootTable" in e}
            if any(not (staged_data / identifier_path(t,"loot_table",".json")).is_file() for t in loot):
                raise ValueError(f"{id}: unavailable converted loot table")
            names = supported_states(template, prepared, id, mods)
            piece = render_pedestal(template, id, 0, names, terrain_matching=projection=="terrain_matching")
            pieces[id] = (piece, connectors, loot)
            queue.extend(row[-1] for row in connectors)
        pools[pool_id] = members
    roots = pools[definition["start_pool"]]
    if not roots or any(projections[root] != "rigid" for root in roots):
        raise ValueError("unsupported empty or terrain-matching start pool")
    ids = list(pieces)
    output = [f"Temple {{ roots: &{[ids.index(root) for root in roots]}, salt: 0, turns: 0, depth: {definition['size']},",
              f"radius: {definition['max_distance_from_center']}, start_height: {definition['start_height']['absolute']}, templates: &["]
    for piece, connectors, _ in pieces.values():
        output.extend(["Template { piece: " + piece.rstrip().rstrip(","), ", connectors: &["])
        for pos, front, name, target, pool in connectors:
            choices = [ids.index(id) for id in pools.get(pool, [])]
            output.append(f"Connector {{pos:{pos}, front:{front}, name:{json.dumps(name)}, target:{json.dumps(target)}, pool:&{choices}}},")
        output.append("]},")
    output.append("]}")
    details = {"templates": ids, "pool_weights": pools, "projections":projections, "depth":definition["size"], "spawner_mobs":sorted(spawners),
               "chest_loot":sorted(set().union(*(p[2] for p in pieces.values()))),
               "source_connector_count":sum(len(connectors) for _,connectors,_ in pieces.values())}
    # Beardifier.forStructuresInChunk ignores NONE. Without a first join from a
    # root, no generated graph can contain a junction of any later depth.
    if definition.get("terrain_adaptation","none") != "none" and definition["size"] > 0:
        for root in roots:
            for _, front, _, target, pool in pieces[root][1]:
                if any(child_name == target and child_front[1] == -front[1]
                       for child in pools.get(pool, [])
                       for _, child_front, child_name, _, _ in pieces[child][1]):
                    details["terrain_difference"] = "The pinned native piece API exposes bounding-box beard density, but no jigsaw-junction density."
                    break
            if "terrain_difference" in details:
                break
    return "\n".join(output), details


def spawn_overrides(original, prepared, staged_data, report, structure):
    overrides = {}
    for category, rule in original.items():
        spawns = []
        for spawn in rule["spawns"]:
            mob = spawn["type"]
            registry = read_json(prepared / "registries.json")["minecraft:entity_type"]["entries"]
            if mob not in registry and not (staged_data / identifier_path(mob, "horizon/entity_type", ".json")).is_file():
                report.setdefault("deferred_structure_spawns", {}).setdefault(structure, []).append(
                    {"category": category, "bounding_box": rule["bounding_box"], **spawn,
                     "reason": "The target has no registered living entity for this source species."})
                continue
            low, high = spawn["minCount"], spawn["maxCount"]
            count = low if low == high else {"type": "minecraft:uniform", "min_inclusive": low, "max_inclusive": high}
            spawns.append({"type": mob, "weight": spawn["weight"], "count": count})
        overrides[category] = {"bounding_box": rule["bounding_box"], "spawns": spawns}
    return overrides


def generate(source, data, prepared, staged_data, report, set_id=SET):
    if set_id == SET:
        class_name, stats, prefix, native_type = "GoauldTemple", "goauld_temples", "", TYPE
    elif set_id == "sgjourney:city":
        class_name, stats, prefix, native_type = "City", "cities", "CITY_", "stargatejourney_dev:city"
    elif set_id == "sgjourney:jaffa_house":
        class_name, stats, prefix, native_type = "JaffaHouse", "jaffa_houses", "JAFFA_", "stargatejourney_dev:jaffa_house"
    else:
        raise ValueError(f"Unsupported original structure set {set_id}")
    original_path = identifier_path(set_id, "worldgen/structure_set", ".json")
    original = read_json(source / original_path)
    placement = dict(original["placement"])
    exclusion = placement.pop("exclusion_zone", None)
    target = read_json(source / identifier_path(exclusion["other_set"],"worldgen/structure_set",".json")) if exclusion else None
    java = source.parents[1] / f"java/net/povstalec/sgjourney/common/structures/{class_name}.java"
    source_method = "".join(java.read_text(encoding="utf-8").split())
    if ((target and (set(target["placement"]) != {"type","salt"} or target["placement"]["type"] != "sgjourney:stargate_placement"))
            or (exclusion is None) != (set_id == "sgjourney:jaffa_house") or placement["type"] != "minecraft:random_spread" or
            "context.chunkGenerator().getFirstOccupiedHeight(chunkpos.getMinBlockX(),chunkpos.getMinBlockZ(),Heightmap.Types.WORLD_SURFACE," not in source_method
            or "returncolumnOfBlocks.getBlock(landHeight).getFluidState().isEmpty();" not in source_method):
        raise ValueError("Unsupported original Goa'uld terrain or exclusion rule")
    exclusion_const = f"pub(super) const {prefix}EXCLUSION:(i32,i32)=({target['placement']['salt']},{exclusion['chunk_count']});" if exclusion else ""
    lines = [HEADER if not prefix else "", exclusion_const,
             f"pub(super) static {prefix}PIECES:&[Pedestal]=&["]
    try:
        import nbtlib as nbt
    except ImportError:
        return "\n".join([*lines,"];", f"pub(super) static {prefix}GRAPHS:&[(&str,Temple)] = &[];",""])
    enabled, graphs = [], []
    for member in original["structures"]:
        name = member["structure"]
        relative = identifier_path(name,"worldgen/structure",".json")
        d = read_json(source / relative)
        if (d["type"] != set_id or d["use_expansion_hack"] or
                d["project_start_to_heightmap"] != "WORLD_SURFACE_WG" or set(d["start_height"]) != {"absolute"} or
                d["terrain_adaptation"] != "beard_thin" or d["biomes"].lstrip("#") in report["deferred_biome_tags"] or
                set(d) - {"type","start_pool","size","max_distance_from_center","biomes","step","start_height","project_start_to_heightmap",
                           "use_expansion_hack","spawn_overrides","terrain_adaptation"}):
            continue
        if d["size"] > 1:
            try:
                graph, details = rigid_graph(nbt, source, d, prepared, staged_data)
            except ValueError as error:
                report["deferred_structure_generation"][relative.as_posix()] = str(error)
                continue
            graphs.append(f"({json.dumps(name)}, {graph}),")
            output = {k:d[k] for k in ("biomes","step","terrain_adaptation","spawn_overrides")}
            output["spawn_overrides"] = spawn_overrides(d["spawn_overrides"], prepared, staged_data, report, name)
            write_json(data/relative,{**output,"type":native_type,"monument":name})
            report["deferred_structure_generation"].pop(relative.as_posix())
            enabled.append(member)
            report.setdefault(stats,{})[name] = details
            continue
        pool = read_json(source / identifier_path(d["start_pool"], "worldgen/template_pool", ".json"))
        if len(pool["elements"]) != 1 or pool["fallback"] != "minecraft:empty":
            continue
        entry, = pool["elements"]
        element = entry["element"]
        if entry["weight"] != 1 or element != {"location":element["location"], "processors":"minecraft:empty",
                "projection":"rigid","element_type":"minecraft:single_pool_element"}:
            continue
        template = nbt.load(source / identifier_path(element["location"], "structure", ".nbt"))
        if template["entities"] or "palettes" in template or any(s["Name"] in ("minecraft:jigsaw","minecraft:structure_block") for s in template["palette"]):
            continue
        mods = {str(s["Name"]) for s in template["palette"] if str(s["Name"]).startswith("sgjourney:")}
        if not mods <= {"sgjourney:golden_idol","sgjourney:fire_pit","sgjourney:goauld_ring_panel","sgjourney:goauld_transport_rings"}:
            continue
        entities = [b['nbt'] for b in template['blocks'] if 'nbt' in b]
        if any(e['id'] not in {"minecraft:chest","sgjourney:goauld_ring_panel","sgjourney:goauld_transport_rings"} for e in entities):
            continue
        loot = {str(e["LootTable"]) for e in entities if "LootTable" in e}
        missing = [table for table in loot if not (staged_data / identifier_path(table,"loot_table",".json")).is_file()]
        if missing:
            report["deferred_structure_generation"][relative.as_posix()] += f"; unavailable converted chest loot {missing}"
            continue
        names = supported_states(template, prepared, name, mods)
        lines.append(render_pedestal(template,name,d["start_height"]["absolute"],names))
        output={k:d[k] for k in ("biomes","step","terrain_adaptation","spawn_overrides")}
        write_json(data/relative,{**output,"type":native_type,"monument":name})
        report["deferred_structure_generation"].pop(relative.as_posix())
        enabled.append(member)
        report.setdefault(stats,{})[name]={"template":element["location"],"chest_loot":sorted(loot),
            "chests":sum(e["id"]=="minecraft:chest" for e in entities),"size":list(map(int,template["size"]))}
    if enabled:
        write_json(data / original_path, {"structures":enabled,"placement":placement})
        report["deferred_structure_generation"][original_path.as_posix()] = (
            f"{len(enabled)} of {len(original['structures'])} {set_id} members run; see individual definitions for missing block or entity behavior")
        if len(enabled)==len(original["structures"]):
            report["deferred_structure_generation"].pop(original_path.as_posix())
    return "\n".join([*lines,"];", f"pub(super) static {prefix}GRAPHS:&[(&str,Temple)] = &[", *graphs, "];",""])

