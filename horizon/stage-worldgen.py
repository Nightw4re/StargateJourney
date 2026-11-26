"""Translate the Stargate Journey world data pack to Horizon's 26.3 codecs."""

import argparse
import copy
import json
import os
from pathlib import Path
import re
from shutil import copyfile
from time import sleep
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from stage_generation_config import load_generation_settings, stargate_axes

from prepare_worldgen_sources import discover as source_defaults, versions as source_releases
from stage_assets import read_json, structure_source, write_json
from stage_crystal_patch import convert as crystal_patch, original as crystal_rules
from stage_dimension_sky import apply_skies
from stage_abydos import ABYDOS_SET, NATIVE_SET as ABYDOS_NATIVE_SET, convert_abydos
from stage_gate_structures import PEDESTAL_SET, NATIVE_SET as PEDESTAL_NATIVE_SET, convert_abydos_gate, convert_pedestals, identifier_path, obstructed_selection
from stage_nether_temple import stage_nether_temple
from stage_cartouches import generate as generate_cartouches
from stage_buried_gates import generate as generate_buried_gates
from stage_common_gates import generate as generate_common_gates
from stage_vanilla_jigsaws import stage as stage_vanilla_jigsaws
from stage_universe_structures import generate as generate_unique_sites
from stage_goauld_temples import generate as generate_goauld_temples


NAMESPACE = "sgjourney"
DESCRIPTION = "Stargate Journey generated world generation for Horizon"
PACK_FORMAT = [121, 0]  # DATA_PACK_FORMAT in the pinned Horizon SDK.
LEGACY_TREE_FEATURE = "minecraft:trees_birch_and_oak"
LEGACY_SEAGRASS_FEATURE = "minecraft:seagrass_simple"


def resources(root):
    return {
        f"{NAMESPACE}:{path.relative_to(root).with_suffix('').as_posix()}": read_json(path)
        for path in sorted(root.rglob("*.json"))
    }


def registry(resources_path, name):
    return {
        key: json.loads(value) if isinstance(value, str) else value
        for key, value in read_json(resources_path / "worldgen" / f"{name}.json").items()
    }


def write_registry(data, kind, entries):
    for identifier, value in entries.items():
        namespace, name = identifier.split(":", 1)
        write_json(data / namespace / kind / f"{name}.json", value)


def archive_json(archive, path):
    return json.loads(archive.read(path))


def source_archive(explicit, environment, default):
    configured = explicit or os.environ.get(environment)
    if configured:
        path = Path(configured)
        if not path.is_file():
            raise FileNotFoundError(f"{environment} source archive is missing: {path}")
        return path
    return default if default and default.is_file() else None


def migrate_block_states(value):
    if isinstance(value, list):
        return [migrate_block_states(child) for child in value]
    if isinstance(value, dict):
        if "Name" in value and set(value) <= {"Name", "Properties"}:
            return {"id": value["Name"], "properties": value["Properties"]} if value.get("Properties") else value["Name"]
        return {key: migrate_block_states(child) for key, child in value.items()}
    return value


def constant_state_provider(provider):
    if provider.get("type") != "minecraft:simple_state_provider" or set(provider) != {"state", "type"}:
        raise ValueError(f"Unsupported constant block state provider: {provider}")
    state = migrate_block_states(provider["state"])
    # A bare ID in provider position refers to a provider registry entry.
    return {"id": state} if isinstance(state, str) else state


def legacy_tree(definition, dirt_blocks):
    tree = copy.deepcopy(definition["config"])
    old_provider = tree.pop("dirt_provider")
    if old_provider["type"] != "minecraft:simple_state_provider":
        raise ValueError("Old tree uses a non-constant dirt provider")
    soil = constant_state_provider(old_provider)
    if not tree.pop("force_dirt"):
        # Minecraft 1.21 TrunkPlacer.isDirt excludes grass and mycelium from
        # the release's DIRT block tag. Its provider runs only outside that set.
        soil = {"type": "minecraft:rule_based", "rules": [{
            "if_true": {"type": "minecraft:not", "predicate": {
                "type": "minecraft:matching_blocks",
                "blocks": dirt_blocks,
            }},
            "then": soil,
        }]}
    for key in ("trunk_provider", "foliage_provider"):
        provider = tree[key]
        if provider["type"] != "minecraft:simple_state_provider":
            raise ValueError(f"Old tree uses a non-constant {key}")
        tree[key] = constant_state_provider(provider)
    return {"type": "minecraft:tree", "below_trunk_provider": soil, **tree}


def empty_carving_mask_feature(placed, configured, biomes):
    """A leading mask without a source carver emits no positions and consumes no RNG."""
    first = next(iter(placed["placement"]), {})
    if (first != {"type": "minecraft:carving_mask", "step": "liquid"}
            or not biomes or any(biome["carvers"].get("liquid") for biome in biomes)):
        return None
    if configured["type"] != "minecraft:simple_block" or set(configured["config"]) != {"to_place"}:
        return None
    feature = {"type": configured["type"], "to_place": constant_state_provider(configured["config"]["to_place"])}
    return feature, [{"type": "minecraft:count", "count": 0}]


def restore_legacy_features(data, jar, version, report, source_biomes):
    report["restored_vanilla_features"] = {}
    gaps = report["deferred_vanilla_features"] = {}
    if not jar:
        gaps[LEGACY_TREE_FEATURE] = f"Minecraft {version} resource jar is unavailable"
        gaps[LEGACY_SEAGRASS_FEATURE] = f"Minecraft {version} resource jar is unavailable"
        return {}

    def compatibility_id(name):
        namespace, path = name.split(":", 1)
        if namespace != "minecraft":
            raise ValueError(f"Expected a vanilla feature reference, got {name}")
        return f"{NAMESPACE}:legacy_vanilla/{path}"

    with ZipFile(jar) as archive:
        if archive_json(archive, "version.json")["id"] != version:
            raise ValueError(f"Expected a Minecraft {version} client jar")

        def read_feature(kind, name):
            path = name.removeprefix("minecraft:")
            return archive_json(archive, f"data/minecraft/worldgen/{kind}/{path}.json")

        dirt = archive_json(archive, "data/minecraft/tags/block/dirt.json")["values"]
        if any(not isinstance(block, str) or block.startswith("#") for block in dirt):
            raise ValueError("Old DIRT tag uses unsupported nested entries")
        dirt = [block for block in dirt if block not in ("minecraft:grass_block", "minecraft:mycelium")]
        configured = {}
        placed = {}

        def convert_placed(name):
            alias = compatibility_id(name)
            if alias in placed:
                return alias
            definition = migrate_block_states(read_feature("placed_feature", name))
            if any(step["type"] not in {
                "minecraft:count", "minecraft:in_square", "minecraft:heightmap",
                "minecraft:surface_water_depth_filter", "minecraft:biome", "minecraft:block_predicate_filter",
            } for step in definition["placement"]):
                raise ValueError(f"Unsupported legacy tree placement chain in {name}")
            original_id = definition["feature"]
            new_id = compatibility_id(original_id)
            original = read_feature("configured_feature", original_id)
            if original["type"] == "minecraft:random_selector" and name == LEGACY_TREE_FEATURE:
                selector = original["config"]
                feature = {"type": original["type"], "default": convert_placed(selector["default"]), "features": [
                    {"feature": convert_placed(entry["feature"]), "chance": entry["chance"]}
                    for entry in selector["features"]
                ]}
            elif original["type"] == "minecraft:tree":
                feature = legacy_tree(original, dirt)
            else:
                raise ValueError(f"Unsupported legacy configured feature {original_id}")
            configured[new_id] = feature
            placed[alias] = {"feature": new_id, "placement": definition["placement"]}
            return alias

        aliases = {}
        seagrass = read_feature("placed_feature", LEGACY_SEAGRASS_FEATURE)
        biome_paths = sorted(p for p in archive.namelist() if p.startswith("data/minecraft/worldgen/biome/") and p.endswith(".json"))
        biomes = [archive_json(archive, path) for path in biome_paths] + list(source_biomes.values())
        empty = empty_carving_mask_feature(seagrass, read_feature("configured_feature", seagrass["feature"]), biomes)
        if empty is None:
            gaps[LEGACY_SEAGRASS_FEATURE] = "source liquid carving mask or changed feature requires its own placement worker"
        else:
            placed_id = compatibility_id(LEGACY_SEAGRASS_FEATURE)
            feature_id = compatibility_id(seagrass["feature"])
            configured[feature_id], modifiers = empty
            placed[placed_id] = {"feature": feature_id, "placement": modifiers}
            aliases[LEGACY_SEAGRASS_FEATURE] = placed_id
            report["restored_vanilla_features"][LEGACY_SEAGRASS_FEATURE] = {
                "id": placed_id, "minecraft_version": version,
                "placement": "empty liquid carving mask across the original Minecraft and SGJourney biomes",
            }
        alias = convert_placed(LEGACY_TREE_FEATURE)
        write_registry(data, "worldgen/feature", configured)
        write_registry(data, "worldgen/placed_feature", placed)
        report["restored_vanilla_features"][LEGACY_TREE_FEATURE] = {"id": alias, "minecraft_version": version}
        return {**aliases, LEGACY_TREE_FEATURE: alias}


def migrate_density(value, cell_size):
    if not isinstance(value, dict):
        return value
    output = {key: migrate_density(child, cell_size) for key, child in value.items()}
    kind = value["type"]
    if kind in ("minecraft:add", "minecraft:mul"):
        output["left"] = output.pop("argument1")
        output["right"] = output.pop("argument2")
    elif kind == "minecraft:constant":
        return output["argument"]
    elif kind == "minecraft:abs":
        output["input"] = output.pop("argument")
    elif kind == "minecraft:flat_cache":
        # The original flat cache evaluates its input at y=0.
        output = {"type": "minecraft:cache", "input": {
            "type": "minecraft:slice", "axis": "y", "coordinate": 0, "input": output["argument"],
        }}
    elif kind == "minecraft:interpolated":
        output.update(input=output.pop("argument"), cell_size_xz=cell_size[0], cell_size_y=cell_size[1])
    elif kind == "minecraft:shifted_noise":
        output["type"] = "minecraft:noise"
    elif kind == "minecraft:y_clamped_gradient":
        output.update(
            type="minecraft:gradient", axis="y",
            from_coordinate=output.pop("from_y"), to_coordinate=output.pop("to_y"),
        )
    elif kind not in ("minecraft:noise", "minecraft:range_choice"):
        raise ValueError(f"Unknown 1.21 density type {kind}")
    return output


def migrate_noise(name, definition):
    noise = definition["noise"]
    cells = (4 * noise["size_horizontal"], 4 * noise["size_vertical"])
    old_router = definition["noise_router"]
    if definition["aquifers_enabled"] or definition["ore_veins_enabled"] or definition["spawn_target"]:
        raise ValueError(f"{name} needs migration of aquifers, ore veins or spawn targets")
    router = {
        key: migrate_density(old_router[key], cells)
        for key in ("temperature", "vegetation", "continents", "erosion", "depth", "ridges", "final_density")
    }
    router["chunk_surface_level"] = migrate_density(old_router["initial_density_without_jaggedness"], cells)
    settings = {
        **{key: migrate_block_states(definition[key]) for key in (
            "default_block", "default_fluid", "sea_level", "disable_mob_generation", "legacy_random_source",
        )},
        "noise": {key: noise[key] for key in ("min_y", "height")},
        "noise_router": router,
        "material_rule": name,
        "spawn_target": [],
    }
    return settings, migrate_block_states(definition["surface_rule"]), cells


def migrate_type(definition):
    old = definition
    new = {key: old[key] for key in (
        "min_y", "height", "logical_height", "has_skylight", "has_ceiling", "coordinate_scale",
        "ambient_light", "infiniburn", "monster_spawn_light_level", "monster_spawn_block_light_limit",
    )}
    warm = old["ultrawarm"]
    bed = "always" if old["bed_works"] else "never"
    new["attributes"] = {
        # NetherPortalBlock.randomTick in the upstream Minecraft checks DimensionType.natural().
        "minecraft:gameplay/nether_portal_spawns_piglin": old["natural"],
        "minecraft:gameplay/water_evaporates": warm,
        "minecraft:gameplay/fast_lava": warm,
        "minecraft:gameplay/piglins_zombify": not old["piglin_safe"],
        "minecraft:gameplay/snow_golem_melts": warm,
        "minecraft:gameplay/can_start_raid": old["has_raids"],
        "minecraft:gameplay/respawn_anchor_works": old["respawn_anchor_works"],
        "minecraft:gameplay/bed_rule": {
            "can_sleep": "when_dark" if old["bed_works"] else "never",
            "can_set_spawn": bed,
            "destroy_on_use": not old["bed_works"],
        },
    }
    if warm:
        new.update(skybox="none", cardinal_light="nether", timelines="#minecraft:in_nether")
    else:
        new.update(default_clock="minecraft:overworld", timelines="#minecraft:in_overworld")
    return new


def spawn_entry(entry):
    low, high = entry["minCount"], entry["maxCount"]
    count = low if low == high else {"type": "minecraft:uniform", "min_inclusive": low, "max_inclusive": high}
    return {"type": entry["type"], "weight": entry["weight"], "count": count}


def migrate_biome(name, definition, known_features, known_carvers, aliases, report):
    biome = copy.deepcopy(definition)
    effects = biome["effects"]
    attributes = {}
    for key in ("sky_color", "fog_color", "water_fog_color"):
        if key in effects:
            attributes[f"minecraft:visual/{key}"] = f"#{effects.pop(key):06x}"
    effects["water_color"] = f"#{effects['water_color']:06x}"
    if "mood_sound" in effects:
        attributes["minecraft:audio/ambient_sounds"] = {"mood": effects.pop("mood_sound")}
    if "particle" in effects:
        particle = effects.pop("particle")
        attributes["minecraft:visual/ambient_particles"] = {
            "modifier": "append",
            "argument": [{"particle": particle["options"], "probability": particle["probability"]}],
        }
    attributes["minecraft:gameplay/natural_mob_spawns"] = {
        "modifier": "overlay",
        "argument": {
            "spawn_costs": biome.pop("spawn_costs"),
            "spawns_by_category": {
                category: [spawn_entry(entry) for entry in entries]
                for category, entries in biome.pop("spawners").items() if entries
            },
        },
    }
    biome["attributes"] = attributes
    carvers = [value for group in biome["carvers"].values() for value in group]
    missing_carvers = sorted(set(carvers) - set(known_carvers))
    if missing_carvers:
        report.setdefault("deferred_biome_carvers", {})[name] = missing_carvers
    biome["carvers"] = [value for value in carvers if value in known_carvers]
    biome["features"] = [[aliases.get(value, value) for value in group] for group in biome["features"]]
    removed = sorted({value for group in biome["features"] for value in group if value not in known_features})
    if removed:
        report["deferred_biome_features"][name] = removed
    biome["features"] = [[value for value in group if value in known_features] for group in biome["features"]]
    return biome


def migrate_feature(definition, vanilla, rock_ground=None):
    kind = definition["type"]
    config = migrate_block_states(definition["config"])
    if kind in ("minecraft:ore", "minecraft:spring_feature"):
        return {"type": kind, **config}
    if kind == "minecraft:forest_rock":
        if rock_ground is None:
            return None
        native = vanilla["minecraft:forest_rock"]
        if native["type"] != "minecraft:block_blob":
            raise ValueError("Review the native forest rock feature codec")
        return {**native, **config, "can_place_on":{"type":"minecraft:matching_blocks","blocks":rock_ground}}
    if kind == "minecraft:lake":
        # 26.3's vanilla lake explicitly encodes the legacy lake's predicates.
        return {**vanilla["minecraft:lake_lava"], **{
            key: constant_state_provider(definition["config"][key]) for key in ("barrier", "fluid")
        }}
    return None


def list_references(value):
    if isinstance(value, str):
        if value.startswith(("minecraft:", "sgjourney:")):
            yield value
    elif isinstance(value, list):
        for child in value:
            yield from list_references(child)
    elif isinstance(value, dict):
        for child in value.values():
            yield from list_references(child)


def structure_gap(kind, definition):
    if kind == "structure_set":
        placement = definition["placement"]
        placement_type = placement["type"]
        if placement_type.startswith("sgjourney:"):
            return f"{placement_type}: Horizon's structure-set placement codec has no mod-defined strategy"
        if "exclusion_zone" in placement:
            other_set = placement["exclusion_zone"]["other_set"]
            return f"excludes {other_set}, which still requires Java structure placement"
        return "depends on unavailable Java structure types"

    structure_type = definition["type"]
    reasons = ["Java StructureGenEntity post-placement processing"]
    if definition.get("rotation"):
        reasons.append(f"fixed start rotation {definition['rotation']}")
    if definition.get("obstructed_start_pool"):
        reasons.append("obstructed start-pool selection")
    if structure_type in {"sgjourney:city", "sgjourney:goauld_temple", "sgjourney:jaffa_house"}:
        reasons.append("fluid check at the original chunk corner")
    if structure_type == "sgjourney:cartouche":
        reasons.append("cartouche address initialization")
    reasons.extend(key for key in (
        "common_stargates", "stargate_modifiers", "dhd_modifiers",
        "transporter_modifiers", "transporter_controller_modifiers",
    ) if key in definition)
    return f"{structure_type}: " + "; ".join(reasons)


def common_structure_field(java):
    selection = (java / "structures/SGJourneyStructure.java").read_text(encoding="utf-8-sig")
    field = re.search(r"if\s*\(\s*commonStargates\s*!=\s*CommonGenerationConfig\.(\w+)\.get\(\)\s*\)", selection)
    if not field or "return HolderSet.direct();" not in selection:
        raise ValueError("The original common Stargates biome filter changed")
    return field[1]


def common_structure_default(java):
    return load_generation_settings(java).fields[common_structure_field(java)].default


def configured_common_generation(java, settings=None):
    value = os.environ.get("SGJ_COMMON_STARGATE_GENERATION")
    if value is None:
        return (settings or load_generation_settings(java)).value(common_structure_field(java))
    if value.lower() not in ("true", "false"):
        raise ValueError("SGJ_COMMON_STARGATE_GENERATION expects true or false")
    return value.lower() == "true"


def classify_structure_gaps(source, report):
    default = common_structure_default(source.parents[1] / "java/net/povstalec/sgjourney/common")
    setting = report.get("common_stargate_generation", default)
    inactive, sets, ids = set(), {}, {}
    for namespace in ("common_stargates","sgjourney"):
        for kind in ("structure","structure_set"):
            directory = source/namespace/"worldgen"/kind
            for path in directory.rglob("*.json"):
                obj = structure_source(path)
                id = f"{namespace}:{path.relative_to(directory).with_suffix('').as_posix()}"
                key = path.relative_to(source).as_posix()
                if kind == "structure_set":
                    sets[key] = {row["structure"] for row in obj["structures"]}
                else:
                    ids[id] = key
                    if obj.get("common_stargates", setting) != setting:
                        inactive.add(id)
    inactive_resources = {ids[id] for id in inactive} | {key for key,values in sets.items() if values and values<=inactive}
    referenced = set().union(*sets.values())
    pending = report["deferred_structure_generation"]
    detail = {}
    for path in sorted(inactive_resources):
        if path in pending:
            detail[path] = pending[path]
            pending[path] = f"Inactive with common_stargate_generation={str(setting).lower()}; enabling it requires: {detail[path]}"
    unassigned = sorted(ids[id] for id in ids.keys() - referenced)
    for path in unassigned:
        if path in pending:
            pending[path] += "; not a member of any original natural structure set"
    report["original_structure_availability"] = {
        "common_stargate_generation_default": default,
        "common_stargate_generation": setting,
        "inactive_resources_requiring_conversion": sorted(detail),
        "definitions_without_natural_structure_set": unassigned,
    }


def stage_structure_tags(source, data, prepared, report):
    """Keep locator/map tags linked to the structures that are actually registered."""
    tags = {}
    for namespace in ("sgjourney", "common_stargates", "minecraft"):
        root = source / namespace / "tags/worldgen/structure"
        for path in root.rglob("*.json"):
            tag = structure_source(path)
            tag.pop("_comment", None)
            tags[namespace + ":" + path.relative_to(root).with_suffix("").as_posix()] = tag
    known = set(registry(prepared, "structures"))
    for namespace in ("sgjourney", "common_stargates"):
        root = data / namespace / "worldgen/structure"
        known.update(namespace + ":" + path.relative_to(root).with_suffix("").as_posix() for path in root.rglob("*.json"))
    vanilla_root = prepared / "data/minecraft/tags/worldgen/structure"
    nested = tags.keys() | {"minecraft:" + path.relative_to(vanilla_root).with_suffix("").as_posix() for path in vanilla_root.rglob("*.json")}
    pending = {}
    for tag_id, value in tags.items():
        rows = []
        for entry in value["values"]:
            key = entry if isinstance(entry,str) else entry["id"]
            member = key.lstrip("#")
            member = member if ":" in member else "minecraft:" + member
            if member in (nested if key.startswith("#") else known) or isinstance(entry,dict) and not entry.get("required",True):
                rows.append(entry)
            else:
                pending.setdefault(tag_id, []).append(key)
        write_json(data / identifier_path(tag_id,"tags/worldgen/structure",".json"), {**value,"values":rows})
    report["structure_tags"] = sorted(tags)
    report["unavailable_structure_tag_members"] = pending


def check_natural_sets(source, data, report):
    """Verify each staged natural member has its definition, original weight and relative order."""
    gaps = report["deferred_structure_generation"]
    emitted_sets = {}
    aliases = {PEDESTAL_SET: PEDESTAL_NATIVE_SET, ABYDOS_SET: ABYDOS_NATIVE_SET}
    for namespace in ("common_stargates", "sgjourney"):
        root = source / namespace / "worldgen/structure_set"
        for path in sorted(root.rglob("*.json")):
            name = namespace + ":" + path.relative_to(root).with_suffix("").as_posix()
            target = aliases.get(name, name)
            set_file = data / identifier_path(target, "worldgen/structure_set", ".json")
            rows = structure_source(path)["structures"]
            live = read_json(set_file)["structures"] if set_file.exists() else []
            registered = [r for r in rows if (data / identifier_path(r["structure"], "worldgen/structure", ".json")).is_file()]
            if live != registered:
                raise ValueError(f"{name}: staged natural members differ from registered source definitions, order or weights")
            excluded = [r["structure"] for r in rows if r not in live]
            if excluded and path.relative_to(source).as_posix() not in gaps:
                raise ValueError(f"{name}: incomplete natural set lacks a conversion diagnostic")
            for id in excluded:
                if identifier_path(id, "worldgen/structure", ".json").as_posix() not in gaps:
                    raise ValueError(f"{name}: missing structure {id} lacks a conversion diagnostic")
            emitted_sets[name] = {"target_set": target if set_file.exists() else None,
                                  "registered": [r["structure"] for r in live], "unavailable": excluded}
    report["natural_structure_sets"] = emitted_sets


def stage_structures(source, data, report):
    for namespace in ("sgjourney", "common_stargates"):
        original = source / namespace
        for path in sorted((original / "structure").rglob("*.nbt")):
            target = data / namespace / path.relative_to(original)
            target.parent.mkdir(parents=True, exist_ok=True)
            copyfile(path, target)
            report["structure_templates"] += 1
        for path in sorted((original / "worldgen/template_pool").rglob("*.json")):
            pool = read_json(path)
            pool.pop("name", None)  # 26.3 gets the pool identity from the registry path.
            write_json(data / namespace / path.relative_to(original), pool)
            report["template_pools"] += 1
        for kind in ("structure", "structure_set"):
            for path in sorted((original / "worldgen" / kind).rglob("*.json")):
                try:
                    reason = structure_gap(kind, structure_source(path))
                except json.JSONDecodeError:
                    reason = "original definition uses non-JSON syntax"
                relative = path.relative_to(source).as_posix()
                report["deferred_structure_generation"][relative] = reason


def required_tag_members(tag):
    for entry in tag["values"]:
        if isinstance(entry, dict) and not entry.get("required", True):
            continue
        yield entry["id"] if isinstance(entry, dict) else entry


def read_neoforge_biome_tags(jar, version, roots):
    result = {}
    pending = set(roots)
    with ZipFile(jar) as archive:
        manifest = archive.read("META-INF/neoforge.mods.toml").decode()
        packaged_version = re.search(r'^\s*version\s*=\s*"([^"]+)"', manifest, re.M)
        if not packaged_version or packaged_version[1] != version:
            raise ValueError(f"Expected a NeoForge {version} universal jar")
        while pending:
            name = pending.pop()
            if name in result:
                continue
            file = f"data/c/tags/worldgen/biome/{name.removeprefix('c:')}.json"
            try:
                tag = archive_json(archive, file)
            except KeyError:
                continue
            result[name] = tag
            pending.update(entry[1:] for entry in required_tag_members(tag) if entry.startswith("#c:"))
    return result


def stage_biome_tags(source, data, prepared, known_biomes, neo_jar, neo_version, report):
    tags = {}
    for namespace in ("minecraft", NAMESPACE, "common_stargates"):
        root = source / namespace / "tags/worldgen/biome"
        for path in sorted(root.rglob("*.json")):
            tag = read_json(path)
            tag.pop("_comment", None)
            tags[f"{namespace}:{path.relative_to(root).with_suffix('').as_posix()}"] = tag

    imported = {}
    if neo_jar:
        roots = {
            entry[1:] for tag in tags.values() for entry in required_tag_members(tag)
            if entry.startswith("#c:")
        }
        imported = read_neoforge_biome_tags(neo_jar, neo_version, roots)
        tags.update(imported)

    vanilla = registry(prepared, "biome_tags").keys()
    # Remove the whole tag when any required dependency is unavailable. Iterate so
    # a tag referring to a deferred tag cannot leave a dangling required reference.
    while True:
        available = tags.keys() | vanilla
        unusable = {}
        for name, tag in tags.items():
            missing = []
            for identifier in required_tag_members(tag):
                nested = identifier.startswith("#")
                member = identifier[1:] if nested else identifier
                member = member if ":" in member else f"minecraft:{member}"
                if member not in (available if nested else known_biomes):
                    missing.append(identifier)
            if missing:
                unusable[name] = sorted(set(missing))
        if not unusable:
            break
        report["deferred_biome_tags"].update(unusable)
        for name in unusable:
            del tags[name]
    report["restored_neoforge_biome_tags"] = sorted(tags.keys() & imported.keys())
    write_registry(data, "tags/worldgen/biome", tags)


def generate(source, prepared, output, minecraft_jar, minecraft_version, neo_jar, neo_version, staged_data, config_file=None):
    java = source.parents[1] / "java/net/povstalec/sgjourney/common"
    settings = load_generation_settings(java, config_file)
    data = output / "data"
    original = source / NAMESPACE
    world = original / "worldgen"
    report = {
        "dimensions": [],
        "deferred_sky_renderers": {},
        "deferred_features": {},
        "deferred_biome_features": {},
        "deferred_biome_tags": {},
        "structure_templates": 0,
        "template_pools": 0,
        "deferred_structure_generation": {},
        "deferred_structure_templates": {},
        "converted_gate_templates": {},
        "automatic_gate_structures": [],
    }
    definitions = resources(world / "noise_settings")
    converted = {name: migrate_noise(name, definition) for name, definition in definitions.items()}
    noise = {name: values[0] for name, values in converted.items()}
    write_registry(data, "worldgen/noise_settings", noise)
    write_registry(data, "worldgen/material_rule", {name: values[1] for name, values in converted.items()})
    densities = {}
    for name, definition in resources(world / "density_function").items():
        cell_sizes = {converted[key][2] for key, settings in definitions.items() if name in set(list_references(settings))}
        if len(cell_sizes) > 1:
            raise ValueError(f"{name} is used at incompatible cell sizes")
        densities[name] = migrate_density(definition, next(iter(cell_sizes), (4, 4)))
    write_registry(data, "worldgen/density_function", densities)
    dimension_types = resources(original / "dimension_type")
    converted_types = {name: migrate_type(d) for name, d in dimension_types.items()}
    apply_skies(source, prepared, data, dimension_types, converted_types, report)
    write_registry(data, "dimension_type", converted_types)
    stems = resources(original / "dimension")
    biomes = resources(world / "biome")
    for name, stem in stems.items():
        dimension = dimension_types[stem["type"]]
        generator = stem["generator"]
        if generator["type"] != "minecraft:noise":
            raise ValueError(f"{name} has an unsupported chunk generator")
        noise_range = noise[generator["settings"]]["noise"]
        if (noise_range["min_y"] < dimension["min_y"] or
                noise_range["min_y"] + noise_range["height"] > dimension["min_y"] + dimension["height"]):
            raise ValueError(f"{name} has noise range outside its dimension")
        source_type = generator["biome_source"]
        if source_type["type"] == "minecraft:fixed":
            ids = [source_type["biome"]]
        elif source_type["type"] == "minecraft:multi_noise":
            ids = [entry["biome"] for entry in source_type["biomes"]]
        else:
            raise ValueError(f"{name} has an unsupported biome source")
        if not set(ids) <= biomes.keys():
            raise ValueError(f"{name} refers to a missing SGJourney biome")
        report["dimensions"].append(name)
        sky = report.get("dimension_sky_effects", {}).get(stem["type"])
        if sky:
            report["deferred_sky_renderers"][name] = {
                "renderer": sky["celestial"]["renderer"],
                "reason": "The pinned client builds its fixed sun, moon and star geometry in frame_geometry.rs. "
                          "RenderLevelStage::AfterSky can add drawing but cannot replace that sky pass or its fog. "
                          "See celestial_renderer_api for the supported dimension and resource-pack alternatives.",
            }
    write_registry(data, "dimension", stems)

    vanilla_features = registry(prepared, "features")
    features = {}
    crystal = crystal_rules(java)
    configured = resources(world / "configured_feature")
    rock_ground = None
    if minecraft_jar and any(d["type"] == "minecraft:forest_rock" for d in configured.values()):
        from stage_legacy_rock import legacy_rock_ground
        rock_ground = legacy_rock_ground(source, minecraft_jar, minecraft_version)
        report["forest_rock_footing"] = {"source_minecraft":minecraft_version, "source_tags":["minecraft:dirt","minecraft:base_stone_overworld"],
                                         "blocks":rock_ground}
    for name, definition in configured.items():
        if definition["type"] == f"{NAMESPACE}:{crystal[0]}":
            feature = crystal_patch(java, definition, constant_state_provider, crystal)
            report.setdefault("generated_feature_graphs", {})[name] = "CrystalPatchFeature.place"
        else:
            feature = migrate_feature(definition, vanilla_features, rock_ground)
        if feature is None:
            reason = {
                "minecraft:forest_rock": f"Minecraft {minecraft_version} source block tags are unavailable for the BlockBlobFeature footing predicate",
                "sgjourney:ore_spire": "SpireFeature.place searches downward, accumulates random per-level radii and samples each interior voxel in order. The pinned configured-feature graph has no variable-radius voxel loop or public custom worker registration in biome decoration. Structure callbacks run in a different generation step.",
            }.get(definition["type"], "no matching configured feature codec")
            report["deferred_features"][f"configured_feature/{name}"] = f"{definition['type']}: {reason}"
        else:
            features[name] = feature
    write_registry(data, "worldgen/feature", features)
    compiled_placed = {}
    for name, definition in resources(world / "placed_feature").items():
        feature = definition["feature"]
        if feature in features or feature in vanilla_features:
            compiled_placed[name] = definition
        else:
            report["deferred_features"][f"placed_feature/{name}"] = f"configured feature {feature} is unavailable"
    write_registry(data, "worldgen/placed_feature", compiled_placed)
    legacy_aliases = restore_legacy_features(data, minecraft_jar, minecraft_version, report, biomes)
    known_placed = set(compiled_placed) | registry(prepared, "placed_features").keys() | set(legacy_aliases.values())
    known_carvers = registry(prepared, "carvers").keys()
    converted_biomes = {
        name: migrate_biome(name, definition, known_placed, known_carvers, legacy_aliases, report)
        for name, definition in biomes.items()
    }
    write_registry(data, "worldgen/biome", converted_biomes)
    known_biomes = biomes.keys() | registry(prepared, "biomes").keys()
    stage_biome_tags(source, data, prepared, known_biomes, neo_jar, neo_version, report)
    stage_structures(source, data, report)
    convert_abydos_gate(source, data, report)
    pedestals_rust = convert_pedestals(source, data, report, prepared, staged_data, settings)
    pedestals_rust += generate_buried_gates(source, data, prepared, report, settings)
    goauld_rust = generate_goauld_temples(source, data, prepared, staged_data, report)
    goauld_rust += generate_goauld_temples(source, data, prepared, staged_data, report, set_id="sgjourney:city")
    goauld_rust += generate_goauld_temples(source, data, prepared, staged_data, report, set_id="sgjourney:jaffa_house")
    cartouche_rust = generate_cartouches(source, data, prepared, report, staged_data.parent / "assets/sgjourney")
    common = configured_common_generation(java, settings)
    cartouche_rust += generate_cartouches(source, data, prepared, report, common_generation=common)
    pedestals_rust += generate_common_gates(source, data, prepared, report, common, staged_data)
    report["common_stargate_generation"] = common
    report["generation_settings"] = {
        "imported": settings.overrides,
        "surface_chunk_axes": stargate_axes(java, settings),
        "buried_chunk_axes": stargate_axes(java, settings, buried=True),
        "obstructed_gates": obstructed_selection(java, settings)[1],
    }
    pedestals_rust += generate_unique_sites(source, data, prepared, staged_data, report, settings)
    nether_rust = stage_nether_temple(source, data, prepared, report)
    abydos_rust = convert_abydos(source, data, report)
    stage_vanilla_jigsaws(source, data, prepared, report)
    classify_structure_gaps(source, report)
    check_natural_sets(source, data, report)
    stage_structure_tags(source, data, prepared, report)
    report.update(dimension_types=len(dimension_types), biomes=len(converted_biomes),
                  density_functions=len(densities), noise_settings=len(noise),
                  configured_features=len(features), placed_features=len(compiled_placed))
    write_json(output / "pack.mcmeta", {"pack": {
        "description": DESCRIPTION, "min_format": PACK_FORMAT, "max_format": PACK_FORMAT,
    }})
    return report, pedestals_rust, abydos_rust, nether_rust, cartouche_rust, goauld_rust


def worldgen_source_reason(worldgen, source_path):
    path = source_path.as_posix()
    if source_path.parts[1:2] != ("worldgen",):
        return None
    kind = source_path.parts[2]
    if kind in ("configured_feature", "placed_feature"):
        resource_id = source_path.parts[0] + ":" + Path(*source_path.parts[3:]).with_suffix("").as_posix()
        return worldgen.get("deferred_features", {}).get(f"{kind}/{resource_id}")
    if kind in ("structure", "structure_set"):
        return worldgen.get("deferred_structure_generation", {}).get(path)
    return None


def refresh_deferred_data(document, source, pack):
    """Attach existing converter reasons to every source file missing from the world pack."""
    deferred = document.get("deferred_data", {})
    worldgen = document.setdefault("worldgen", {})
    converted_sets = worldgen.get("converted_structure_sets", {})
    missing = {}
    unclassified = {}
    for category in ("dimension", "dimension_type", "structure", "worldgen"):
        pending = 0
        for file in sorted((source / NAMESPACE / category).rglob("*")):
            if not file.is_file():
                continue
            original = file.relative_to(source)
            relative = original
            if relative.parts[1:3] == ("worldgen", "configured_feature"):
                relative = Path(NAMESPACE, "worldgen", "feature", *relative.parts[3:])
            if relative.parts[1:3] == ("worldgen", "structure_set"):
                original_id = NAMESPACE + ":" + Path(*relative.parts[3:]).with_suffix("").as_posix()
                if original_id in converted_sets:
                    namespace, path = converted_sets[original_id].split(":", 1)
                    relative = Path(namespace, "worldgen", "structure_set", path + ".json")
            if not (pack / "data" / relative).is_file():
                pending += 1
                key = original.as_posix()
                reason = worldgen_source_reason(worldgen, original)
                missing[key] = {"target": relative.as_posix(), "reason": reason}
                if reason is None:
                    unclassified[key] = "No generated file or existing conversion reason for this source"
        if pending:
            deferred[category] = pending
        else:
            deferred.pop(category, None)
    document["deferred_data"] = deferred
    worldgen["missing_source_files"] = missing
    worldgen["deferred_unclassified_source_files"] = unclassified


def rename_pack(source, target):
    # A Windows scanner can briefly hold files in a freshly generated pack.
    for delay in (0.05, 0.15, 0.45, 1.35, 2.0, None):
        try:
            source.rename(target)
            return
        except OSError as error:
            if delay is None or getattr(error, "winerror", None) not in (5, 32, 33):
                raise
            sleep(delay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--datapack", type=Path, required=True)
    parser.add_argument("--minecraft-jar", type=Path, help="Original Minecraft client resource jar")
    parser.add_argument("--neoforge-jar", type=Path, help="Original NeoForge universal resource jar")
    parser.add_argument("--generation-config", type=Path, help="Optional NeoForge sgjourney-common.toml")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    root = project / "src/main/resources/data"
    minecraft_version, neo_version = source_releases(project)
    gradle_cache = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle")) / "caches"
    minecraft_default, neo_default = source_defaults(project, gradle_cache, minecraft_version, neo_version)
    minecraft_jar = source_archive(args.minecraft_jar, "SGJ_MINECRAFT_JAR", minecraft_default)
    neo_jar = source_archive(args.neoforge_jar, "SGJ_NEOFORGE_JAR", neo_default)
    stage = args.stage.resolve()
    pack = args.datapack.absolute()
    if pack.resolve() != pack or pack == stage or not pack.is_relative_to(stage):
        raise ValueError("Worldgen data pack must be a regular directory within the mod stage")
    pack.parent.mkdir(parents=True, exist_ok=True)
    if pack.exists() and read_json(pack / "pack.mcmeta")["pack"]["description"] != DESCRIPTION:
        raise ValueError(f"Refusing to replace unrelated data pack {pack}")
    with TemporaryDirectory(dir=pack.parent, prefix=".worldgen-") as temporary:
        scratch = Path(temporary)
        fresh = scratch / "fresh"
        report, pedestals_rust, abydos_rust, nether_rust, cartouche_rust, goauld_rust = generate(
            root, args.resources, fresh, minecraft_jar, minecraft_version, neo_jar, neo_version, stage / "data", args.generation_config,
        )
        previous = scratch / "previous"
        if pack.exists():
            rename_pack(pack, previous)
        try:
            rename_pack(fresh, pack)
        except OSError:
            if previous.exists():
                rename_pack(previous, pack)
            raise
    report_document = read_json(args.report)
    report_document["worldgen"] = report
    refresh_deferred_data(report_document, root, pack)
    write_json(args.report, report_document)
    generated = stage / "src/worldgen_generated.rs"
    generated.parent.mkdir(parents=True, exist_ok=True)
    generated.with_name("gate_pedestals_generated.rs").write_text(pedestals_rust, encoding="utf-8")
    generated.with_name("abydos_generated.rs").write_text(abydos_rust, encoding="utf-8")
    generated.with_name("nether_temple_generated.rs").write_text(nether_rust, encoding="utf-8")
    generated.with_name("cartouches_generated.rs").write_text(cartouche_rust, encoding="utf-8")
    generated.with_name("goauld_temples_generated.rs").write_text(goauld_rust, encoding="utf-8")
    literals = "\n".join(f"    {json.dumps(name)}," for name in report["dimensions"])
    generated.write_text(
        "// Generated from Stargate Journey dimension stems.\n"
        f"pub(crate) const PACK_DIMENSIONS: &[&str] = &[\n{literals}\n];\n",
        encoding="utf-8",
    )
    print(f"Worldgen: {len(report['dimensions'])} dimensions, {report['biomes']} biomes, "
          f"{report['structure_templates']} original structure templates, "
          f"{len(report['automatic_gate_structures'])} automatic gate structures.")


if __name__ == "__main__":
    main()
