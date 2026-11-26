"""Convert Stargate Journey pack data for the pinned Horizon development build."""

import argparse
import json
import re
from collections import Counter
from math import prod
from pathlib import Path
from shutil import copyfile

from stage_assets import sound_registrations, stage_sound_catalog
from stage_armor import armor_model_bindings, stage_armor_model
import stage_unity_growth
from stage_fire_pits import audit_fire_pit_worldgen, stage_fire_pits
import stage_secret_switches
from stage_explosive_ores import stage_explosive_ores
from stage_item_hints import stage as stage_item_hints
from stage_kara_kesh import stage as stage_kara_kesh
from stage_trinium_arrow import stage as stage_trinium_arrow
from stage_goauld_item import stage as stage_goauld_item
from stage_ata import stage as stage_ata
from stage_universe_chevron import stage as stage_universe_chevron
import stage_banner_patterns
import stage_internal_gate_blocks
import stage_copper_tools
import stage_tiered_tools
from stage_foods import convert as convert_foods
from stage_cable_models import cable_model
import stage_conduit_energy
from stage_gate_models import gate_model, write_family_layout
from stage_living_entities import living_registrations, stage_goauld_mesh
from stage_model_states import property_defaults
from stage_block_states import UnsupportedBlockState, read_block_state_port, stage_pillar_lamp_items


VANILLA_RECIPES = {
    "minecraft:crafting_shaped", "minecraft:crafting_shapeless",
    "minecraft:stonecutting", "minecraft:smithing_transform",
    "minecraft:smelting", "minecraft:blasting", "minecraft:smoking",
    "minecraft:campfire_cooking",
}
LOOT_CONDITIONS = {
    "minecraft:all_of", "minecraft:any_of", "minecraft:inverted",
    "minecraft:survives_explosion", "minecraft:table_bonus",
}
LOOT_MODIFIERS = {
    "minecraft:apply_bonus", "minecraft:enchant_randomly", "minecraft:enchant_with_levels",
    "minecraft:explosion_decay", "minecraft:furnace_smelt", "minecraft:set_count", "minecraft:set_components",
}
MODEL_PARENTS = {
    "item/generated", "item/handheld", "block/block", "block/cross", "block/cube", "block/cube_all", "block/cube_bottom_top", "block/cube_column",
    "block/cube_column_horizontal", "block/cube_directional", "block/cube_mirrored",
    "block/cube_mirrored_all", "block/cube_top", "block/orientable",
    "block/orientable_with_bottom", "block/slab", "block/slab_top",
    "block/stairs", "block/inner_stairs", "block/outer_stairs",
}
CLUSTER_TEMPLATES = {
    (3, 4): "minecraft:small_amethyst_bud",
    (4, 3): "minecraft:medium_amethyst_bud",
    (5, 3): "minecraft:large_amethyst_bud",
    (7, 3): "minecraft:amethyst_cluster",
}
FACING = {"north", "south", "east", "west", "up", "down"}
HORIZONTAL_FACING = FACING - {"up", "down"}
SHAPES = {
    frozenset(): ("minecraft:stone", {}),
    frozenset({"axis"}): ("minecraft:quartz_pillar", {"axis": {"x", "y", "z"}}),
    frozenset({"type"}): ("minecraft:stone_slab", {"type": {"bottom", "double", "top"}}),
    frozenset({"facing", "half", "shape"}): (
        "minecraft:stone_stairs",
        {
            "facing": {"north", "east", "south", "west"},
            "half": {"bottom", "top"},
            "shape": {"straight", "inner_left", "inner_right", "outer_left", "outer_right"},
        },
    ),
}


class Unsupported(ValueError):
    """A source definition needs a port beyond this data conversion."""


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def files(root):
    return sorted(root.rglob("*.json"))


def namespace_path(identifier, default="minecraft"):
    namespace, separator, path = identifier.partition(":")
    if not separator:
        namespace, path = default, namespace
    if any(part in ("", ".", "..") for part in path.split("/")) or "\\" in path:
        raise Unsupported(f"invalid resource path {identifier}")
    return namespace, path


def resource_id(path, root, namespace):
    return f"{namespace}:{path.relative_to(root).with_suffix('').as_posix()}"


def registrations(path, call):
    source = re.sub(r"/\*.*?\*/|//[^\r\n]*", "", path.read_text(encoding="utf-8-sig"), flags=re.S)
    pattern = rf'{call}\(\s*"([a-z0-9_]+)"\s*,([^;]+);'
    return dict(re.findall(pattern, source))


def item_properties(initializer):
    properties = {}
    stack = re.search(r"\.stacksTo\((\d+)\)", initializer)
    rarity = re.search(r"\.rarity\(Rarity\.(COMMON|UNCOMMON|RARE|EPIC)\)", initializer)
    if stack:
        properties["max_stack_size"] = int(stack[1])
    if rarity:
        properties["rarity"] = rarity[1].lower()
    if ".fireResistant()" in initializer:
        properties["components"] = {"minecraft:damage_resistant": {"types": "#minecraft:is_fire"}}
    return properties


def armor_materials(path, items, sounds):
    source = path.read_text(encoding="utf-8-sig")
    pattern = (
        r'Holder<ArmorMaterial>\s+(\w+)\s*=\s*register\("([a-z0-9_]+)",.*?'
        r'\{([^}]+)\}\),\s*(\d+),\s*SoundInit\.(\w+),\s*([\d.]+)F,\s*([\d.]+)F,'
        r'\s*\(\)\s*->\s*Ingredient\.of\((?:ItemInit\.(\w+)\.get\(\))?\)\);'
    )
    item_ids = {
        constant: identifier for constant, identifier in re.findall(
            r'\b(\w+)\s*=\s*ITEMS\.register\("([a-z0-9_]+)"', items.read_text(encoding="utf-8-sig"),
        )
    }
    return {
        constant: (
            name, dict(re.findall(r"map\.put\(ArmorItem\.Type\.(\w+),\s*(\d+)\)", slots)),
            int(enchantability), float(toughness), float(knockback), item_ids.get(repair), sounds[sound],
        )
        for constant, name, slots, enchantability, sound, toughness, knockback, repair
        in re.findall(pattern, source, flags=re.S)
    }


def convert_armor(initializer, materials, assets, output, vanilla_items, custom_model):
    match = re.search(r"new (\w*ArmorItem|PersonalShieldItem)\(ArmorMaterialInit\.(\w+),\s*ArmorItem\.Type\.(\w+),", initializer)
    if not match:
        return {}
    armor_class, material, armor_type = match.groups()
    name, defense, enchantability, toughness, knockback, repair, sound = materials[material]
    vanilla_armor = vanilla_items[f"minecraft:iron_{armor_type.lower()}"]
    slot = vanilla_armor["minecraft:equippable"]["slot"]
    equippable = {"asset_id": f"sgjourney:{name}", "equip_sound": sound, "slot": slot}
    components = {"minecraft:equippable": equippable}
    if custom_model:
        if slot != "head":
            raise ValueError(f"Custom worn head rendering cannot be used in the {slot} equipment slot")
        # Without a texture-only asset, Horizon uses the item's Head display context.
        del equippable["asset_id"]
    else:
        layers = {}
        for index, layer in ((1, "humanoid"), (2, "humanoid_leggings")):
            texture = assets / f"textures/models/armor/{name}_layer_{index}.png"
            if texture.is_file():
                destination = output / "textures/entity/equipment" / layer / f"{name}.png"
                destination.parent.mkdir(parents=True, exist_ok=True)
                copyfile(texture, destination)
                layers[layer] = [{"texture": f"sgjourney:{name}"}]
        if layers:
            write_json(output / "equipment" / f"{name}.json", {"layers": layers})
        else:
            del equippable["asset_id"]
    # PersonalShieldItem inherits ArmorItem's passive attributes, even at zero charge.
    # The vanilla netherite row supplies the original per-type identity and equipment slot.
    values = {"minecraft:armor": int(defense[armor_type]), "minecraft:armor_toughness": toughness,
              "minecraft:knockback_resistance": knockback}
    templates = vanilla_items[f"minecraft:netherite_{armor_type.lower()}"]["minecraft:attribute_modifiers"]
    if {row["type"] for row in templates} != set(values):
        raise ValueError(f"Review pinned vanilla armor attribute templates for {armor_type}")
    components["minecraft:attribute_modifiers"] = [
        {**row, "amount": values[row["type"]]} for row in templates
        if row["type"] != "minecraft:knockback_resistance" or knockback > 0
    ]
    if armor_class != "PersonalShieldItem":
        components["minecraft:enchantable"] = {"value": enchantability}
        if repair:
            components["minecraft:repairable"] = {"items": f"sgjourney:{repair}"}
        durability = re.search(r"\.durability\(ArmorItem\.Type\.(\w+)\.getDurability\((\d+)\)\)", initializer)
        if durability:
            # The vanilla iron material has a durability multiplier of 15 on this API.
            base = vanilla_items[f"minecraft:iron_{durability[1].lower()}"]["minecraft:max_damage"] // 15
            components["minecraft:max_damage"] = base * int(durability[2])
            components["minecraft:damage"] = 0
        components["minecraft:break_sound"] = vanilla_armor["minecraft:break_sound"]
    return {"max_stack_size": 1, "components": components}


def convert_fluids(java, definitions, item_initializers, block_initializers, registered):
    fluid_source = (java / "FluidInit.java").read_text(encoding="utf-8-sig")
    type_source = (java / "FluidTypeInit.java").read_text(encoding="utf-8-sig")
    client_source = (java.parent.parent / "StargateJourney.java").read_text(encoding="utf-8-sig")
    client_extensions = {
        constant: body
        for body, constant in re.findall(
            r"event\.registerFluidType\(new IClientFluidTypeExtensions\(\)(.*?)\},\s*FluidTypeInit\.(\w+)\.get\(\)\);",
            client_source, flags=re.S,
        )
    }
    fluid_ids = []
    for constant, identifier, properties in re.findall(
        r'(\w+)\s*=\s*FLUIDS\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*new BaseFlowingFluid\.Source\(FluidTypeInit\.(\w+)\)',
        fluid_source,
    ):
        bucket = identifier + "_bucket"
        bucket_path = definitions / "item" / f"{bucket}.json"
        if (
            not bucket_path.is_file()
            or f"new BucketItem(FluidInit.{constant}.get()" not in item_initializers.get(bucket, "")
            or f"new LiquidBlock(FluidInit.{constant}.get()" not in block_initializers.get(identifier, "")
        ):
            continue
        config = re.search(rf"\b{properties}\s*=\s*new BaseFlowingFluid\.Properties\(([^;]+);", type_source)[1]
        world = {}
        for method, key, limit in (
            ("tickRate", "tick_delay", None), ("slopeFindDistance", "slope_find_distance", 4),
            ("levelDecreasePerBlock", "drop_off", 7),
        ):
            value = re.search(rf"\.{method}\((\d+)\)", config)
            if value:
                number = int(value[1])
                if number >= 1 and (limit is None or number <= limit):
                    world[key] = number
        value = {"world": world}
        fluid_type = re.search(r"\bFluidTypeInit\.(\w+)", config)[1]
        extension = client_extensions.get(fluid_type, "")
        tint = re.search(r"getTintColor\(\)\s*\{\s*return (0x[\da-fA-F]+);", extension)
        if tint:
            value["tint"] = int(tint[1], 16)
        texture_class = re.search(r"getStillTexture\(\)\s*\{\s*return (\w+)\.STILL_TEXTURE;", extension)
        if texture_class:
            texture_java = java.parent / "fluids" / f"{texture_class[1]}.java"
            texture = re.search(
                r'STILL_TEXTURE\s*=\s*ResourceLocation\.withDefaultNamespace\("([^"]+)"\)',
                texture_java.read_text(encoding="utf-8-sig"),
            )
            if texture:
                value["sprite"] = f"minecraft:{texture[1]}"
        write_json(definitions / "fluid" / f"{identifier}.json", value)
        bucket_path.unlink()  # Horizon registers the filled bucket with the same ID.
        registered["block"].add(f"sgjourney:{identifier}")
        fluid_ids.append(identifier)
    return fluid_ids


def block_strength(initializer):
    number = r"(-?\d+(?:\.\d+)?)[Ff]?"
    strength = re.search(rf"\.strength\(\s*{number}(?:\s*,\s*{number})?\s*\)", initializer)
    if not strength:
        return {}
    hardness = float(strength[1])
    return {"hardness": hardness, "explosion_resistance": max(0, float(strength[2] or strength[1]))}


def read_tags(source, stage, registered, report, kinds):
    tagged = {}
    bundled_damage_types = set(report.get("damage_types", ()))
    for namespace in ("sgjourney", "minecraft", "c"):
        for kind in kinds:
            root = source / namespace / "tags" / kind
            for path in files(root):
                tagged[kind, resource_id(path, root, namespace)] = path, read_json(path)

    # Resolve anchored tags first. Optional absent references disappear, but a
    # missing required entry must not silently broaden or weaken a tag.
    pending = dict(tagged)
    while pending:
        changed = False
        for (kind, key), (path, tag) in list(pending.items()):
            values = []
            waiting = False
            missing = []
            for entry in tag.get("values", []):
                identifier = entry if isinstance(entry, str) else entry["id"]
                required = isinstance(entry, str) or entry.get("required", True)
                if kind in ("item", "block", "entity_type") and not required:
                    # Preserve the source datapack's optional integrations for the final loaded registry.
                    values.append(entry)
                    continue
                if identifier.startswith("#"):
                    tag_id = identifier[1:]
                    if (kind, tag_id) in pending and tag_id not in registered[kind + "_tags"]:
                        waiting |= required
                        continue
                    available = tag_id in registered[kind + "_tags"]
                else:
                    available = identifier in registered[kind]
                if available:
                    values.append(entry)
                elif required:
                    missing.append(identifier)
            if waiting and not missing:
                continue
            del pending[kind, key]
            changed = True
            if missing:
                report["skipped_tags"][path.relative_to(source).as_posix()] = f"missing {missing[0]}"
                continue
            namespace, name = namespace_path(key)
            output = stage / namespace / "tags" / kind / (name + ".json")
            if output.is_file() and not tag.get("replace"):
                values += [entry for entry in read_json(output)["values"] if entry not in values]
            if kind == "damage_type" and not tag.get("replace"):
                # The pinned Horizon build merges tag contributions into its startup
                # root, but makes the bundled definitions available only in the
                # world pack overlay. Keep additive vanilla tags valid in both loads.
                adjusted = []
                for index, entry in enumerate(values):
                    identifier = entry if isinstance(entry, str) else entry["id"]
                    required = isinstance(entry, str) or entry.get("required", True)
                    if identifier in bundled_damage_types and required:
                        adjusted.append(identifier)
                        values[index] = {"id": identifier, "required": False}
                if adjusted:
                    report.setdefault("damage_tag_preload_optional", {})[key] = adjusted
            write_json(output, {**tag, "values": values})
            registered[kind + "_tags"].add(key)
            report["tags"] += 1
        if not changed:
            for path, _ in pending.values():
                report["skipped_tags"][path.relative_to(source).as_posix()] = "unresolved tag chain"
            break


def ingredient(value, registered):
    if isinstance(value, list):
        return [ingredient(entry, registered) for entry in value]
    if isinstance(value, dict) and set(value) == {"item"}:
        value = value["item"]
    elif isinstance(value, dict) and set(value) == {"tag"}:
        value = "#" + value["tag"]
    if not isinstance(value, str):
        raise Unsupported("unsupported ingredient format")
    available = value[1:] in registered["item_tags"] if value.startswith("#") else value in registered["item"]
    if not available:
        raise Unsupported(f"missing ingredient {value}")
    return value


def convert_recipe(recipe, registered):
    kind = recipe["type"]
    if kind not in VANILLA_RECIPES:
        raise Unsupported(f"requires recipe type {kind}")
    if "neoforge:conditions" in recipe:
        raise Unsupported("requires NeoForge load conditions")
    for key in ("ingredient", "template", "base", "addition"):
        if key in recipe:
            recipe[key] = ingredient(recipe[key], registered)
    if "ingredients" in recipe:
        recipe["ingredients"] = [ingredient(value, registered) for value in recipe["ingredients"]]
    if "key" in recipe:
        recipe["key"] = {key: ingredient(value, registered) for key, value in recipe["key"].items()}
    result = recipe["result"]
    if isinstance(result, str):
        result = {"id": result}
    if result["id"] not in registered["item"]:
        raise Unsupported(f"missing result {result['id']}")
    if result.get("components"):
        raise Unsupported("result needs item component migration")
    if "count" in recipe:
        count = recipe.pop("count")
        if result.get("count", count) != count:
            raise Unsupported("conflicting recipe result counts")
        result["count"] = count
    recipe["result"] = result
    return recipe


def recipe_inputs(recipe):
    inputs = [recipe[key] for key in ("ingredient", "template", "base", "addition") if key in recipe]
    inputs.extend(recipe.get("ingredients", []))
    inputs.extend(recipe.get("key", {}).values())
    return inputs


def common_ingredient_tags(recipe):
    def collect(value):
        if isinstance(value, list):
            for child in value:
                yield from collect(child)
            return
        if isinstance(value, dict) and set(value) == {"tag"}:
            value = "#" + value["tag"]
        if isinstance(value, str) and re.fullmatch(r"#c:ingots/[a-z0-9_]+", value):
            yield value[1:]

    return {tag for value in recipe_inputs(recipe) for tag in collect(value)}


def stage_recipe(recipe, registered, stage, optional_tags):
    # Upstream references the common material tag without supplying its own ingot.
    # An empty, mergeable tag keeps the recipe unusable until a provider supplies it.
    optional = common_ingredient_tags(recipe)
    missing = optional - registered["item_tags"]
    supported = {**registered, "item_tags": registered["item_tags"] | optional}
    converted = convert_recipe(recipe, supported)
    for tag in sorted(missing - optional_tags):
        namespace, name = namespace_path(tag)
        write_json(stage / namespace / "tags/item" / (name + ".json"), {"replace": False, "values": []})
        optional_tags.add(tag)
    return converted, sorted(optional)


def original_model(identifier, assets, prepared, output, stack):
    namespace, name = namespace_path(identifier)
    if namespace == "minecraft":
        if name not in MODEL_PARENTS:
            raise Unsupported(f"unsupported model parent {identifier}")
        return
    if namespace != "sgjourney" or name in stack:
        raise Unsupported(f"external or cyclic model {identifier}")
    model_path = assets / "models" / (name + ".json")
    if not model_path.is_file():
        raise Unsupported(f"missing model {identifier}")
    model = read_json(model_path)
    if model.get("loader") == "neoforge:obj":
        if set(model) - {"loader","model","textures","flip_v","shade_quads","ambientocclusion"}:
            raise Unsupported(f"unsupported OBJ options in {identifier}")
        ns, relative_obj = namespace_path(model["model"])
        if ns != namespace or not relative_obj.startswith("models/") or not relative_obj.endswith(".obj"):
            raise Unsupported(f"external OBJ in {identifier}")
        obj = Path(relative_obj)
        geometry = (assets / obj).read_bytes()
        libraries = re.findall(r"^mtllib[ \t]+([^\r\n]+)",geometry.decode("utf-8"),re.M)
        if not libraries:
            raise Unsupported(f"OBJ has no material library in {identifier}")
        refs = []
        for library in libraries:
            if not re.fullmatch(r"[\w.-]+\.mtl",library.strip()):
                raise Unsupported(f"unsupported OBJ material path in {identifier}")
            mtl = obj.with_name(library.strip())
            material = (assets / mtl).read_bytes()
            refs.extend(re.findall(r"^map_Kd[ \t]+([^\s]+)",material.decode("utf-8"),re.M))
            output[mtl] = material
        output[obj] = geometry
    else:
        refs = []
    if model.get("loader") in {"sgjourney:symbol_block_loader","sgjourney:cartouche_loader"} and model.get("elements"):
        # These Java baked models add a data-dependent glyph pass to super.getQuads.
        # Keep the upstream static pass intact; the unresolved pass is reported separately.
        java = assets.parents[2] / "java/net/povstalec/sgjourney/client/models/block"
        implementation = (java / "SymbolBakedModel.java").read_text(encoding="utf-8")
        if not re.search(r"new ArrayList<>\(super\.getQuads\([^;]+;\s*addSymbolQuads\(quads,",implementation):
            raise Unsupported(f"changed Java symbol model geometry in {identifier}")
        model.pop("loader")
        model.pop("symbol_tint")
        if model.get("render_type") == "solid":
            model["render_type"] = "minecraft:solid"
    if model.get("elements"):
        # Blockbench editor metadata and deliberately untextured faces do not
        # belong to the runtime model.
        model.pop("credit", None)
        model.pop("groups", None)
        # These describe the Blockbench project. Minecraft faces already store
        # normalized model UVs, including for non-square source textures.
        model.pop("texture_size", None)
        if model.get("format_version") == "1.9.0":
            model.pop("format_version")
        for element in model["elements"]:
            element["faces"] = {
                side: face for side, face in element["faces"].items()
                if face["texture"] != "#missing" or "missing" in model.get("textures", {})
            }
    if model.get("loader") != "neoforge:obj" and set(model) - {"parent", "textures", "ambientocclusion", "display", "gui_light", "render_type", "elements"}:
        raise Unsupported(f"custom geometry or loader in {identifier}")
    if model.get("render_type") not in (None, "minecraft:cutout", "minecraft:cutout_mipped", "minecraft:solid"):
        raise Unsupported(f"unsupported render layer in {identifier}")
    if model.get("parent"):
        original_model(model["parent"], assets, prepared, output, (*stack, name))
    elif not model.get("elements") and model.get("loader") != "neoforge:obj":
        if model.get("textures", {}).get("particle"):
            raise Unsupported(f"{identifier} supplies only a particle texture and needs a renderer")
        raise Unsupported(f"no static parent in {identifier}")
    for reference in [*model.get("textures", {}).values(), *refs]:
        if reference.startswith("#"):
            continue
        texture_ns, texture = namespace_path(reference)
        relative = Path("textures") / (texture + ".png")
        if texture_ns == "minecraft" and (prepared / "assets/minecraft" / relative).is_file():
            continue
        if texture_ns != "sgjourney" or not (assets / relative).is_file():
            raise Unsupported(f"missing texture {reference}")
        output[relative] = (assets / relative).read_bytes()
        metadata = relative.with_suffix(".png.mcmeta")
        if (assets / metadata).is_file():
            output[metadata] = (assets / metadata).read_bytes()
    output[Path("models") / (name + ".json")] = model


def convert_blockstates(path, assets, prepared, initializer, transporter_defaults=None, state_port=None, java_blocks=None):
    if not path.is_file():
        raise Unsupported("no original blockstate")
    if (gate := gate_model(path, assets, initializer)) is not None:
        return gate
    if (cable := cable_model(path,assets)) is not None:
        return cable
    data = read_json(path)
    if data.get("defaults") == {}:
        data.pop("defaults")
    if set(data) != {"variants"} or not data["variants"]:
        raise Unsupported("multipart or missing static variants")
    variants = data["variants"]
    for state, models in variants.items():
        if isinstance(models, list) and not models:
            raise Unsupported(f"empty model list for block state {state!r}")
    states = [dict(pair.split("=", 1) for pair in key.split(",") if pair) for key in variants]
    property_names = frozenset(states[0])
    if not all(set(state) == property_names for state in states):
        raise Unsupported("block states require a custom shape")
    cluster = re.search(r"\bnew UnityClusterBlock\(\s*(\d+)\s*,\s*(\d+)\s*,", initializer)
    custom_states = {}
    if state_port is not None:
        template, allowed = state_port.template, state_port.model_values
        if property_names != allowed.keys():
            raise Unsupported("block models and the Java state conversion disagree on properties")
        custom_states = state_port.definition
    elif cluster and property_names == {"facing"}:
        template = CLUSTER_TEMPLATES.get(tuple(map(int, cluster.groups())))
        if template is None:
            raise Unsupported("Unity cluster dimensions have no matching vanilla template")
        allowed = {"facing": FACING}
    elif property_names == {"facing"} and re.search(r"\bnew \w+DHDBlock\(", initializer):
        template = "minecraft:white_glazed_terracotta"
        allowed = {"facing": HORIZONTAL_FACING}
    elif transporter_defaults is not None and property_names == {"facing", "activated"}:
        template = "minecraft:stone"
        allowed = {"facing": {"up", "down"}, "activated": {"true", "false"}}
        custom_states = {
            "state_properties": {
                "facing": {"type": "enum", "values": ["up", "down"]},
                "activated": {"type": "boolean"},
            },
            "default_state": transporter_defaults,
        }
    elif (bound := property_defaults(initializer, java_blocks, states)) is not None and property_names not in SHAPES:
        template, allowed, custom_states = bound
    elif property_names in SHAPES:
        template, allowed = SHAPES[property_names]
    else:
        for value in variants.values():
            for variant in value if isinstance(value, list) else [value]:
                namespace, name = namespace_path(variant["model"])
                model_file = assets / "models" / (name + ".json")
                if namespace == "sgjourney" and model_file.is_file():
                    model = read_json(model_file)
                    if not (model.get("parent") or model.get("elements")) and model.get("textures", {}).get("particle"):
                        raise Unsupported("the Java renderer supplies the visible model")
        raise Unsupported("block states require a custom shape")
    if any(value not in allowed[key] for state in states for key, value in state.items()):
        raise Unsupported("block state values differ from the vanilla template")
    if len({tuple(sorted(state.items())) for state in states}) != prod(map(len, allowed.values())):
        raise Unsupported("incomplete vanilla block state coverage")
    output = {Path("blockstates") / path.name: data}
    for value in variants.values():
        for model in value if isinstance(value, list) else [value]:
            original_model(model["model"], assets, prepared, output, ())
    if state_port is not None:
        allowed = {
            **allowed,
            **{
                name: set(property.get("values", ("false", "true")))
                for name, property in custom_states.get("state_properties", {}).items()
            },
        }
    return template, allowed, output, bool(cluster), custom_states


def separate_display_item(name, assets, prepared, output):
    path = assets / "models/item" / (name + ".json")
    if not path.is_file():
        return False
    model = read_json(path)
    if model.get("loader") != "neoforge:separate_transforms" or "overrides" in model:
        return False
    if set(model) - {"loader", "base", "perspectives", "gui_light"} or not model.get("perspectives"):
        raise Unsupported(f"Unsupported separate transforms in item/{name}")
    converted = {}
    def leaf(part):
        if set(part) != {"parent"}:
            raise Unsupported(f"Unsupported nested perspective in item/{name}")
        key = part["parent"]
        original_model(key,assets,prepared,converted,())
        return {"type":"minecraft:model","model":key}
    base = leaf(model["base"])
    cases = [{"when":context,"model":leaf(part)} for context,part in model["perspectives"].items()]
    converted[Path("items") / (name + ".json")] = {"model":{
        "type":"minecraft:select","property":"minecraft:display_context","cases":cases,"fallback":base,
    }}
    for rel, value in converted.items():
        dest = output / rel
        if isinstance(value,bytes):
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(value)
        else:
            write_json(dest,value)
    return True


def convert_block_item(identifier, assets, prepared, output):
    namespace, name = namespace_path(identifier)
    item = assets / "models/item" / f"{name}.json"
    if not item.is_file() or not read_json(item).get("parent", "").startswith(f"{namespace}:block/"):
        return False
    models = {}
    try:
        original_model(f"{namespace}:item/{name}", assets, prepared, models, ())
    except Unsupported:
        return False
    output.update(models)
    output[Path("items") / f"{name}.json"] = {
        "model": {"type": "minecraft:model", "model": f"{namespace}:item/{name}"}
    }
    return True


def convert_loot(value, registered, states):
    if isinstance(value, list):
        return [convert_loot(child, registered, states) for child in value]
    if not isinstance(value, dict):
        return value
    if value.get("type") == "minecraft:item" and value["name"] not in registered["item"]:
        raise Unsupported(f"loot gives missing item {value['name']}")
    if value.get("type") in {"minecraft:loot_table", "minecraft:dynamic", "minecraft:tag"}:
        raise Unsupported(f"indirect loot entry {value['type']}")
    condition = value.get("condition")
    if isinstance(condition, str):
        if condition == "minecraft:block_state_property":
            block = value["block"]
            if block not in states or any(
                state not in states[block].get(name, ()) for name, state in value["properties"].items()
            ):
                raise Unsupported(f"loot requires unavailable block state for {block}")
            return {"type": "minecraft:match_block", "blocks": block, "state": value["properties"]}
        if condition == "minecraft:match_tool":
            predicate = value["predicate"]
            if predicate in SILK_TOUCH_PREDICATES:
                return "minecraft:tool/can_silk_touch"
            if set(predicate) != {"items"}:
                raise Unsupported("unsupported tool predicate")
            ingredient(predicate["items"], registered)
        elif condition == "minecraft:entity_properties":
            predicate = value.get("predicate", {})
            if set(predicate) != {"flags"} or set(predicate["flags"]) != {"is_on_fire"} or type(predicate["flags"]["is_on_fire"]) is not bool:
                raise Unsupported("unsupported entity loot predicate")
            value = {**value, "predicate": {"minecraft:flags": predicate["flags"]}}
        elif condition not in LOOT_CONDITIONS:
            raise Unsupported(f"loot condition {condition}")
        value = {**value, "type": condition}
        del value["condition"]
    if "function" in value:
        modifier = value["function"]
        if modifier not in LOOT_MODIFIERS:
            raise Unsupported(f"loot modifier {modifier}")
        value = {**value, "type": modifier}
        del value["function"]
        if modifier == "minecraft:enchant_randomly":
            value.setdefault("options", "#minecraft:on_random_loot")
        if modifier == "minecraft:enchant_with_levels" and "treasure" in value:
            value.setdefault("options", "#minecraft:on_random_loot" if value.pop("treasure") else "#minecraft:non_treasure")
    converted = {
        key: convert_loot(child, registered, states)
        for key, child in value.items() if key not in ("conditions", "functions", "components")
    }
    if "components" in value:
        if not isinstance(value["components"], dict):
            raise Unsupported("loot item components must be an object")
        # Component values are their own codec payloads, not nested loot entries.
        converted["components"] = value["components"]
    if value.get("conditions"):
        conditions = convert_loot(value["conditions"], registered, states)
        converted["condition"] = conditions[0] if len(conditions) == 1 else {
            "type": "minecraft:all_of", "terms": conditions,
        }
    if value.get("functions"):
        converted["modifier"] = convert_loot(value["functions"], registered, states)
    if set(converted) == {"min", "max"}:
        converted["type"] = "minecraft:uniform"
    for key in ("rolls", "count", "levels", "min", "max"):
        number = converted.get(key)
        if isinstance(number, float) and number.is_integer():
            converted[key] = int(number)
    return converted


SILK_TOUCH_PREDICATES = (
    {"predicates": {"minecraft:enchantments": [
        {"enchantments": "minecraft:silk_touch", "levels": {"min": 1}},
    ]}},
    {"enchantments": [{"enchantment": "minecraft:silk_touch", "levels": {"min": 1}}]},
)


def advancement_triggers(java, output):
    registrations = java / "AdvancementInit.java"
    trigger = re.search(r'\bWORMHOLE_CRITERION_TRIGGER\s*=\s*TRIGGER_TYPES\.register\("([a-z0-9_]+)"',
                        registrations.read_text(encoding="utf-8-sig"))
    connection = (java.parent / "sgjourney/StargateConnection.java").read_text(encoding="utf-8-sig")
    kinds = dict(re.findall(r'\b(SYSTEM_WIDE|INTERSTELLAR|INTERGALACTIC)\("([a-z_]+)"', connection))
    if trigger is None or len(kinds) != 3:
        raise ValueError("Unsupported Java wormhole criterion or connection-type registration")
    identifier = f"sgjourney:{trigger[1]}"
    output.parent.mkdir(parents=True, exist_ok=True)
    constants = {"TRIGGER": identifier, **kinds}
    output.write_text(
        "// Generated from AdvancementInit and StargateConnection.Type.\n"
        + "".join(f"pub(super) const {key}: &str = {json.dumps(value)};\n" for key, value in constants.items()),
        encoding="utf-8",
    )
    from stage_wormhole_travelers import ring_trigger
    ring,ring_kinds=ring_trigger(java.parents[1])
    return identifier, set(kinds.values()), {ring:set(ring_kinds.values())}


def convert_advancement(value, registered, recipes, travel_trigger, connection_types, other_travel=None,
                        *, source_recipes=None, dangling_recipes=None):
    def check_recipe(recipe, role):
        if not isinstance(recipe, str) or not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", recipe):
            raise Unsupported(f"invalid {role} {recipe}")
        if recipe in recipes:
            return
        # Both engines load advancements referring to a removed recipe. They grant
        # its independent criteria and ignore the unknown recipe at reward time.
        if source_recipes is None or not recipe.startswith("sgjourney:") or recipe in source_recipes:
            raise Unsupported(f"missing {role} {recipe}")
        if dangling_recipes is not None:
            dangling_recipes.add(recipe)

    if "neoforge:conditions" in value:
        raise Unsupported("requires NeoForge load conditions")
    for criterion in value["criteria"].values():
        trigger = criterion["trigger"]
        conditions = criterion.get("conditions", {})
        if not isinstance(conditions, dict):
            raise Unsupported("advancement conditions must be an object")
        if trigger == "minecraft:inventory_changed" and set(conditions) == {"items"}:
            for predicate in conditions["items"]:
                if set(predicate) != {"items"}:
                    raise Unsupported("unsupported inventory item predicate")
                ingredient(predicate["items"], registered)
        elif trigger == "minecraft:recipe_unlocked" and set(conditions) in ({"recipe"}, {"recipes"}):
            recipe = conditions.get("recipe", conditions.get("recipes"))
            if not isinstance(recipe, str):
                raise Unsupported("recipe unlock must name a single recipe")
            check_recipe(recipe, "recipe")
            # Horizon 26.3 indexes this trigger by the current plural field name.
            criterion["conditions"] = {"recipes": recipe}
        elif trigger == "minecraft:changed_dimension" and set(conditions) <= {"from", "to"}:
            if any(not isinstance(dimension, str) for dimension in conditions.values()):
                raise Unsupported("dimension transition conditions must name dimensions")
        elif trigger == travel_trigger or (other_travel and trigger in other_travel):
            allowed_connections=connection_types if trigger==travel_trigger else other_travel[trigger]
            locations = {
                "from_dimension", "to_dimension", "from_address_region", "to_address_region",
                "from_galaxy", "to_galaxy",
            }
            if set(conditions) - locations - {"connection_type", "distance"}:
                raise Unsupported("unsupported wormhole travel criterion conditions")
            if any(key in conditions and not isinstance(conditions[key], str) for key in locations):
                raise Unsupported("wormhole travel conditions must name dimensions, regions or galaxies")
            kind = conditions.get("connection_type")
            if "connection_type" in conditions and (not isinstance(kind, str) or kind not in allowed_connections):
                raise Unsupported("unknown wormhole connection type")
            if "distance" in conditions and type(conditions["distance"]) is not int:
                raise Unsupported("wormhole travel distance must be an integer")
        else:
            raise Unsupported(f"requires advancement trigger or conditions for {trigger}")
    rewards = value.get("rewards", {})
    if set(rewards) - {"recipes", "experience"}:
        raise Unsupported("requires advancement loot or function rewards")
    for recipe in rewards.get("recipes", []):
        check_recipe(recipe, "rewarded recipe")
    icon = value.get("display", {}).get("icon")
    if icon is not None and (set(icon) - {"id", "count"} or icon["id"] not in registered["item"]):
        raise Unsupported("missing advancement icon item or unsupported icon components")
    return value


def repair_unambiguous_recipe_unlock(value, recipes, by_result, relative=None):
    # Legacy recipe-book entries sometimes refer to a recipe by the output ID.
    # Require the original inventory unlock item to remain an actual ingredient.
    if value.get("parent") != "minecraft:recipes/root":
        return None
    rewards = value.get("rewards", {}).get("recipes", [])
    criteria = list(value.get("criteria", {}).values())
    if len(rewards) != 1 or len(criteria) != 2 or rewards[0] in recipes:
        return None
    old = rewards[0]
    triggers = {criterion["trigger"]: criterion.get("conditions", {}) for criterion in criteria}
    unlocked = triggers.get("minecraft:recipe_unlocked")
    if unlocked not in ({"recipe": old}, {"recipes": old}):
        return None
    inventory = triggers.get("minecraft:inventory_changed", {}).get("items", [])
    if len(inventory) != 1 or set(inventory[0]) != {"items"}:
        return None
    items = inventory[0]["items"]
    items = [items] if isinstance(items, str) else items
    if len(items) != 1 or not isinstance(items[0], str) or items[0].startswith("#"):
        return None
    matching = [identifier for identifier, inputs in by_result.get(old, ()) if items[0] in inputs]
    if not matching and relative is not None:
        # Legacy folder-prefixed IDs also occur on recipes since moved to the root.
        # The recipe ID and the result must both match the original advancement leaf.
        namespace, name = namespace_path(old)
        current = f"{namespace}:{relative.stem}"
        if name == f"{relative.parent.name}_{relative.stem}":
            matching = [identifier for identifier, _ in by_result.get(current, ()) if identifier == current]
    if len(matching) != 1:
        return None
    new = matching[0]
    unlocked.clear()
    unlocked["recipes"] = new
    rewards[0] = new
    return old, new


def recipe_unlock_index(recipes, staged):
    by_result = {}
    for path in files(staged):
        definition = read_json(path)
        result = definition.get("result", {})
        if not isinstance(result, dict) or "id" not in result:
            continue
        inputs = set()
        for ingredient in recipe_inputs(definition):
            inputs.update(entry for entry in (ingredient if isinstance(ingredient, list) else [ingredient])
                          if isinstance(entry, str) and not entry.startswith("#"))
        identifier = resource_id(path, staged, "sgjourney")
        if identifier in recipes:
            by_result.setdefault(result["id"], []).append((identifier, inputs))
    return by_result


def stage_advancements(source, stage, prepared, assets, output_assets, registered, report, travel):
    root = source / "sgjourney/advancement"
    vanilla_data = prepared / "data/minecraft"
    vanilla_advancements = vanilla_data / "advancement"
    vanilla = {resource_id(path, vanilla_advancements, "minecraft") for path in files(vanilla_advancements)}
    recipes = {
        resource_id(path, folder, namespace)
        for folder, namespace in ((vanilla_data / "recipe", "minecraft"), (stage / "sgjourney/recipe", "sgjourney"))
        for path in files(folder)
    }
    by_result = recipe_unlock_index(recipes, stage / "sgjourney/recipe")
    java_recipes = source / "sgjourney/recipe"
    source_recipes = {resource_id(path, java_recipes, "sgjourney") for path in files(java_recipes)}
    pending = {}
    skipped = report["skipped_advancements"] = {}
    repairs = report["recipe_unlock_repairs"] = {}
    dangling = report["preserved_dangling_recipe_references"] = {}
    for path in files(root):
        relative = path.relative_to(root)
        try:
            value = read_json(path)
            recipe_references = set()
            repair = repair_unambiguous_recipe_unlock(value, recipes, by_result, relative)
            value = convert_advancement(value, registered, recipes, *travel,
                                        source_recipes=source_recipes, dangling_recipes=recipe_references)
            background = value.get("display", {}).get("background")
            if background and background.startswith("sgjourney:"):
                namespace, name = namespace_path(background)
                name = name.removeprefix("textures/").removesuffix(".png")
                texture = Path("textures") / (name + ".png")
                if not (assets / texture).is_file():
                    raise Unsupported(f"missing advancement background {background}")
                value["display"]["background"] = f"{namespace}:{name}"
            else:
                texture = None
        except Unsupported as error:
            skipped[relative.as_posix()] = str(error)
            continue
        pending[resource_id(path, root, "sgjourney")] = relative, value, texture
        if repair is not None:
            repairs[relative.as_posix()] = {"previous": repair[0], "current": repair[1]}
        if recipe_references:
            dangling[relative.as_posix()] = sorted(recipe_references)

    converted = set()
    while pending:
        before = len(pending)
        for key, (relative, value, texture) in list(pending.items()):
            parent = value.get("parent")
            if parent in pending:
                continue
            if parent is not None and parent not in vanilla and parent not in converted:
                skipped[relative.as_posix()] = f"missing advancement parent {parent}"
            else:
                if texture is not None:
                    destination = output_assets / texture
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    copyfile(assets / texture, destination)
                write_json(stage / "sgjourney/advancement" / relative, value)
                converted.add(key)
            del pending[key]
        if len(pending) == before:
            for relative, _, _ in pending.values():
                skipped[relative.as_posix()] = "cyclic advancement parent chain"
            break
    report["advancements"] = len(converted)
    if converted:
        stage_translations(assets, output_assets, "advancements.sgjourney.")


def stage_translations(assets, output_assets, prefix):
    for path in files(assets / "lang"):
        translations = {key: message for key, message in read_json(path).items() if key.startswith(prefix)}
        if translations:
            destination = output_assets / "lang" / path.name
            existing = read_json(destination) if destination.is_file() else {}
            write_json(destination, {**existing, **translations})


def stage_damage_types(source, stage, prepared, registered, report):
    root = source / "sgjourney/damage_type"
    vanilla = prepared / "data/minecraft/damage_type"
    vanilla_tags = prepared / "data/minecraft/tags/damage_type"
    registered["damage_type"] = {resource_id(path, vanilla, "minecraft") for path in files(vanilla)}
    registered["damage_type_tags"] = {resource_id(path, vanilla_tags, "minecraft") for path in files(vanilla_tags)}
    damage_types = report["damage_types"] = []
    for path in files(root):
        identifier = resource_id(path, root, "sgjourney")
        registered["damage_type"].add(identifier)
        damage_types.append(identifier)
        write_json(stage / "sgjourney/damage_type" / path.relative_to(root), read_json(path))


def finish_block_tags(source, package, resources, report):
    registries = read_json(resources / "registries.json")
    vanilla = registries["minecraft:block"]["entries"]
    registered = {"block": set(vanilla), "block_tags": set()}
    poi = "point_of_interest_type"
    registered[poi] = set(registries.get("minecraft:" + poi, {}).get("entries", {}))
    registered[poi].update(report.get("villager_professions", {}).get("registered_poi", ()))
    poi_tags = resources / "data/minecraft/tags" / poi
    registered[poi + "_tags"] = {resource_id(path, poi_tags, "minecraft") for path in files(poi_tags)}
    vanilla_tags = resources / "data/minecraft/tags/block"
    registered["block_tags"].update(resource_id(path, vanilla_tags, "minecraft") for path in files(vanilla_tags))
    for namespace in (package / "data").iterdir():
        blocks = namespace / "horizon/block"
        registered["block"].update(resource_id(path, blocks, namespace.name) for path in files(blocks))
    fluid_blocks = {"sgjourney:" + name for name in report.get("world_fluids", ())}
    registered["block"].update(fluid_blocks)
    report["blocks"] = len(registered["block"] - set(vanilla))
    # Start from the counts before this pass, including when explicitly restaging the tags.
    before = report["tags"] - report.get("final_registry_tags", 0)
    report["tags"] = before
    report["skipped_tags"] = {path: why for path, why in report["skipped_tags"].items() if not any("/tags/" + kind + "/" in path for kind in ("block", poi))}
    read_tags(source / "data", package / "data", registered, report, ("block", poi))
    report["final_registry_tags"] = report["tags"] - before


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--final-tags-only", dest="final_tags_only", action="store_true")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parent.parent / "src/main/resources")
    args = parser.parse_args()
    if args.final_tags_only:
        from stage_block_admission import check_block_templates

        checked = check_block_templates(args.stage, read_json(args.resources / "facts.json"))
        print(f"Horizon template state check passed for {checked} blocks.")
        report = read_json(args.report)
        finish_block_tags(args.source, args.stage, args.resources, report)
        write_json(args.report, report)
        return
    source, stage = args.source / "data", args.stage / "data"
    assets = args.source / "assets/sgjourney"
    output_assets = args.stage / "assets/sgjourney"
    definitions = stage / "sgjourney/horizon"
    vanilla = read_json(args.resources / "registries.json")
    registered = {kind: set(vanilla[f"minecraft:{kind}"]["entries"]) for kind in ("item", "block")}
    states = {}
    report = {
        "items": 0, "blocks": 0, "original_block_models": 0, "fallback_models": {}, "deferred_model_overlays": {},
        "original_block_item_models": 0, "equippable_items": [], "custom_worn_armor_models": {}, "world_fluids": [],
        "item_properties": 0, "block_strengths": 0, "deferred_block_behavior": {},
        "recipes": 0, "skipped_recipes": {}, "tags": 0, "skipped_tags": {},
        "loot_tables": 0, "skipped_loot_tables": {},
    }
    java = args.source.parent / "java/net/povstalec/sgjourney/common/init"
    report["living_entity_sources"] = living_registrations(java.parents[1], source)
    for registration in report["living_entity_sources"].values():
        if registration["renderer"] == "GoauldRenderer":
            registration["model"] = stage_goauld_mesh(java.parents[1], assets, output_assets, registration)
    report["deferred_living_entity_types"] = {identifier: "The original living superclass has no matching registered type to extend in the prepared registry. The pinned SDK exposes goals, attributes, spawn placement and rendering for registered types, but newly declared general types expose only Misc." for identifier in report["living_entity_sources"]}
    item_initializers = registrations(java / "ItemInit.java", r"\bITEMS\.register")
    block_initializers = registrations(java / "BlockInit.java", r"=\s*(?:register\w+|BLOCKS\.register)")
    ring_platforms = {
        key for key, initializer in block_initializers.items()
        if re.search(r"\bnew (Ancient|Goauld)TransportRingsBlock\(", initializer)
    }
    transporter_defaults = None
    if ring_platforms:
        rings = (java.parent / "blocks/transporter/AbstractTransportRingsBlock.java").read_text(encoding="utf-8-sig")
        default = re.search(r"\.setValue\(FACING,\s*Direction\.(UP|DOWN)\)\.setValue\(ACTIVATED,\s*(true|false)\)", rings)
        if default is None:
            raise ValueError("Transport ring defaults no longer match the Horizon platform conversion")
        transporter_defaults = {"facing": default[1].lower(), "activated": default[2]}
    sounds = sound_registrations(java / "SoundInit.java")
    report["sound_catalog"] = stage_sound_catalog(assets, output_assets, sounds)
    materials = armor_materials(java / "ArmorMaterialInit.java", java / "ItemInit.java", sounds)
    vanilla_items = read_json(args.resources / "items.json")
    foods, report["skipped_foods"] = convert_foods(java, item_initializers, vanilla_items)
    report["food_items"] = sorted(foods)
    report["separate_display_items"] = [name for name in sorted(item_initializers) if separate_display_item(name,assets,args.resources,output_assets)]
    tiers = stage_tiered_tools.index(java)
    report["tiered_tools"] = []
    java_root = java.parent.parent
    custom_armor = armor_model_bindings(java_root)
    vanilla_head = read_json(args.resources / "entity-models.json")["minecraft:player#main"] if custom_armor else None
    for kind in ("block", "item"):
        root = definitions / kind
        staged = files(root)
        report[kind + "s"] = len(staged)
        registered[kind].update(resource_id(path, root, "sgjourney") for path in staged)
        tag_root = args.resources / "data/minecraft/tags" / kind
        registered[kind + "_tags"] = {resource_id(path, tag_root, "minecraft") for path in files(tag_root)}
    for path in files(definitions / "item"):
        initializer = item_initializers.get(path.stem, "")
        properties = item_properties(initializer)
        tool = stage_tiered_tools.convert(initializer, tiers, vanilla_items)
        if tool:
            template, components = tool
            if template:
                properties["template"] = template
            properties["max_stack_size"] = 1
            properties.setdefault("components", {}).update(components)
            report["tiered_tools"].append(path.stem)
        if path.stem in foods:
            properties.setdefault("components", {}).update(foods[path.stem])
        model = custom_armor.get(path.stem)
        armor = convert_armor(initializer, materials, assets, output_assets, vanilla_items, model is not None)
        if armor:
            properties["max_stack_size"] = armor["max_stack_size"]
            properties.setdefault("components", {}).update(armor["components"])
            report["equippable_items"].append(path.stem)
        if model is not None:
            if not armor:
                raise ValueError(f"The custom Java armor item {path.stem} did not convert as an equippable item")
            report["custom_worn_armor_models"][path.stem] = stage_armor_model(
                path.stem, initializer, model, java_root, assets, output_assets, vanilla_head, write_json,
            )
        if properties:
            write_json(path, {**read_json(path), **properties})
            report["item_properties"] += 1
    if unconverted_armor := custom_armor.keys() - report["custom_worn_armor_models"].keys():
        raise ValueError(f"Custom Java armor items were not staged: {', '.join(sorted(unconverted_armor))}")
    report["world_fluids"] = convert_fluids(java, definitions, item_initializers, block_initializers, registered)
    report["blocks"] += len(report["world_fluids"])
    report["deferred_block_ids"] = sorted(
        key for key in block_initializers if f"sgjourney:{key}" not in registered["block"]
    )
    cables = []
    fire_pits = []
    pillar_lamps = []
    for path in files(definitions / "block"):
        key = resource_id(path, definitions / "block", "sgjourney")
        block = read_json(path)
        initializer = block_initializers.get(path.stem, "")
        strength = block_strength(initializer)
        if strength:
            block["properties"].update(strength)
            write_json(path, block)
            report["block_strengths"] += 1
        if block.get("item", True):
            registered["item"].add(key)
        states[key] = {}
        try:
            state_port = read_block_state_port(initializer, java.parent / "blocks")
            template, states[key], output, cluster, custom_states = convert_blockstates(
                assets / "blockstates" / path.name, assets, args.resources, initializer,
                transporter_defaults if path.stem in ring_platforms else None, state_port, java.parent / "blocks",
            )
        except (Unsupported, UnsupportedBlockState) as error:
            report["fallback_models"][key] = str(error)
            output = {}
        else:
            if "new CableBlock." in initializer and set(states[key]) == {"north","south","east","west","up","down"}:
                cables.append(key)
                block["properties"]["occludes"] = False
            if "orientation" in states[key] and path.stem.endswith("_stargate"):
                block["properties"]["occludes"] = False
            block["template"] = template
            if "properties" in custom_states:
                custom_states = {**custom_states, "properties": {**block["properties"], **custom_states["properties"]}}
            block.update(custom_states)
            if state_port is not None:
                block["properties"]["requires_tool"] = ".requiresCorrectToolForDrops()" in initializer
                if ".sound(SoundType.COPPER)" in initializer:
                    block["properties"]["sounds"] = "minecraft:copper_block"
                if state_port.deferred_behavior:
                    report["deferred_block_behavior"][key] = state_port.deferred_behavior
                if re.search(r"\bnew\s+FirePitBlock\s*\(", initializer):
                    fire_pits.append(key)
                if template == "minecraft:redstone_lamp" and "axis" in state_port.model_values and block.get("item", True):
                    pillar_lamps.append(key)
            if cluster:
                block["properties"]["light"] = 0
                block["properties"]["requires_tool"] = True
            if template == "minecraft:white_glazed_terracotta":
                if "default_state" not in custom_states:
                    block["default_state"] = {"facing": "north"}
                if ".noOcclusion()" in initializer:
                    block["properties"]["occludes"] = False
            write_json(path, block)
            if any(relative.suffix == ".obj" and relative.stem == path.stem and path.stem.endswith("_stargate") for relative in output):
                from stage_stock_glyphs import remaining
                report["deferred_model_overlays"][key] = remaining(path.stem)
            report["original_block_models"] += 1
            for relative in output:
                if relative.parts[0] == "models" and relative.suffix == ".json" and (assets / relative).is_file():
                    loader = read_json(assets / relative).get("loader")
                    if loader in ("sgjourney:cartouche_loader","sgjourney:symbol_block_loader"):
                        report["deferred_model_overlays"][key] = f"{loader}: per-block glyph texture, position and tint"
                        break
        # An inventory model can be static even if placed variants need a Java block property.
        if block.get("item", True) and convert_block_item(key, assets, args.resources, output):
            report["original_block_item_models"] += 1
        for relative, payload in output.items():
            destination = output_assets / relative
            if isinstance(payload, bytes):
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(payload)
            else:
                write_json(destination, payload)
    (args.stage / "src").mkdir(parents=True,exist_ok=True)
    shells = write_family_layout(java.parents[1], args.stage, block_initializers)
    from stage_gate_variants import catalog
    report["gate_variant_registry"]={"converted_registry_sources":[
        name.split(":")[0]+"/sgjourney/stargate_variant/"+name.split(":")[1]+".json"
        for name,(_,_,family,_) in catalog(java.parents[1]).items() if family in ("classic","pegasus")]}
    report["gate_shells"] = shells
    report["tollan_gate_shell"] = shells["tollan_stargate"]
    for shell in shells.values():
        for kind in ("base","ring"):
            name = shell[kind]
            pools = [{"rolls":1,"entries":[{"type":"minecraft:item","name":"sgjourney:"+name}]}] if kind=="base" else []
            write_json(stage/("sgjourney/loot_table/blocks/"+name+".json"), {"type":"minecraft:block","pools":pools})
    connector_class = (java.parent / "blocks/tech/CableBlock.java").read_text(encoding="utf-8")
    connector_names = re.findall(r'\b(BLOCK|CABLE|NONE)\("([^"]+)",', connector_class)
    if len(connector_names) != 3:
        raise ValueError("Unknown cable connector states")
    cable_rules = ["pub(super) const CABLES: &[&str] = &"+json.dumps(sorted(cables))+";"]
    cable_rules.extend(f"pub(super) const {name}: &str = {json.dumps(value)};" for name,value in connector_names)
    (args.stage / "src/cable_blocks_generated.rs").write_text("\n".join(cable_rules)+"\n",encoding="utf-8")
    report["cable_models"] = sorted(cables)
    report["cable_energy"] = stage_conduit_energy.stage(java.parent, args.stage, cables)
    report["unity_crystal_growth"] = stage_unity_growth.stage(java.parent, args.stage, block_initializers)
    stage_fire_pits(args.stage, fire_pits, java.parent / "blocks")
    if fire_pits:
        report["fire_pit_worldgen"] = audit_fire_pit_worldgen(source, fire_pits)
        if not report["fire_pit_worldgen"]["deferred_support"]:
            for id in fire_pits:
                report["deferred_block_behavior"].pop(id, None)
    report["secret_switches"] = stage_secret_switches.stage(java.parent, args.stage)
    for id in report["secret_switches"]:
        report["deferred_block_behavior"].pop(id, None)
    report["interactive_fire_pits"] = sorted(fire_pits)
    report["ore_explosion_loot"] = stage_explosive_ores(
        args.stage, block_initializers, java.parent / "blocks", registered["block"]
    )
    report["static_item_hints"] = stage_item_hints(java.parent.parent, assets, args.stage)
    report["hand_devices"] = stage_kara_kesh(java.parent.parent, assets, args.stage)
    report["trinium_arrow"] = stage_trinium_arrow(java.parent.parent, args.source, args.stage)
    report["goauld_item"] = stage_goauld_item(java.parent.parent, args.stage)
    report["ata"] = stage_ata(java_root, args.source, args.stage)
    report["universe_chevron"] = stage_universe_chevron(java_root,args.stage)
    internal = stage_internal_gate_blocks.stage(args.source.resolve().parents[2], args.stage)
    report["internal_gate_blocks"] = internal
    registered["block"].update(internal["shapeVariants"])
    report["deferred_block_ids"] = [name for name in report["deferred_block_ids"]
                                    if "sgjourney:" + name not in registered["block"]]
    report["copper_tool_interactions"] = stage_copper_tools.stage(java_root, args.stage, registered["block"])
    stage_pillar_lamp_items(args.stage, pillar_lamps)
    report["pillar_lamp_redstone"] = sorted(pillar_lamps)
    report["banner_patterns"] = stage_banner_patterns.stage(args.source, args.stage)
    stage_damage_types(source, stage, args.resources, registered, report)
    registered["entity_type"] = set(vanilla["minecraft:entity_type"]["entries"])
    entity_tags = args.resources / "data/minecraft/tags/entity_type"
    registered["entity_type_tags"] = {resource_id(path, entity_tags, "minecraft") for path in files(entity_tags)}
    read_tags(source, stage, registered, report, ("item", "entity_type", "damage_type"))
    if report["damage_types"]:
        stage_translations(assets, output_assets, "death.attack.sgjourney.")
    optional_tags = set()
    conditional_recipes = report["external_recipe_ingredients"] = {}
    for category in ("recipe", "loot_table"):
        root = source / "sgjourney" / category
        for path in files(root):
            relative = path.relative_to(root)
            try:
                value = read_json(path)
                if category == "recipe":
                    value, external = stage_recipe(value, registered, stage, optional_tags)
                    if external:
                        conditional_recipes[resource_id(path, root, "sgjourney")] = external
                else:
                    if relative.parts[0] not in {"blocks", "chests", "entities"}:
                        raise Unsupported("loot owner requires a game port")
                    if relative.parts[0] == "blocks" and f"sgjourney:{path.stem}" not in registered["block"]:
                        raise Unsupported("block is not registered")
                    value = convert_loot(value, registered, states)
                    if value.get("type") not in {"minecraft:block", "minecraft:chest", "minecraft:entity"}:
                        raise Unsupported("unsupported loot context")
            except Unsupported as error:
                report["skipped_" + ("recipes" if category == "recipe" else "loot_tables")][relative.as_posix()] = str(error)
                continue
            if category == "loot_table" and relative.parts[0] == "entities":
                report.setdefault("entity_loot_tables", []).append(relative.as_posix())
                report.setdefault("deferred_entity_loot_owners", []).append("sgjourney:" + relative.with_suffix("").relative_to("entities").as_posix())
            write_json(stage / "sgjourney" / category / relative, value)
            report["recipes" if category == "recipe" else "loot_tables"] += 1
    travel = advancement_triggers(java, args.stage / "src/advancement_triggers_generated.rs")
    stage_advancements(source, stage, args.resources, assets, output_assets, registered, report, travel)
    report["deferred_data"] = dict(Counter(
        path.relative_to(source / "sgjourney").parts[0]
        for path in (source / "sgjourney").rglob("*")
        if path.is_file()
        and path.relative_to(source / "sgjourney").parts[0] not in {"advancement", "banner_pattern", "damage_type", "recipe", "loot_table", "tags"}
    ))
    from stage_gene_detector import stage as stage_gene_detector
    report["ata_gene_detector"] = stage_gene_detector(args.source, args.stage)
    from stage_pda import stage as stage_pda
    report["pda"] = stage_pda(args.source, args.stage)
    from stage_archeology_table import stage as stage_archeology_table
    report['archeology_table'] = stage_archeology_table(java_root,args.stage)
    from stage_fluid_models import stage as stage_fluid_models
    report['fluid_item_models'] = stage_fluid_models(java_root,assets,args.stage)
    from stage_protected_commands import stage as stage_protected_commands
    report["protection_commands"] = stage_protected_commands(java_root,assets,args.stage)
    from stage_gate_admin import stage as stage_gate_admin
    report["stargate_admin_commands"] = stage_gate_admin(java_root,assets,args.stage)
    from stage_protected_explosions import stage as stage_protected_explosions
    report["protected_explosions"] = stage_protected_explosions(java_root,args.stage)
    from stage_notebook import stage as stage_notebook
    report["archaeologist_notebook"] = stage_notebook(java_root,args.stage)
    from stage_memory_styles import stage as stage_memory_styles
    report["memory_screen_styles"] = stage_memory_styles(java_root, args.stage)
    from stage_crystal_settings import stage as stage_crystal_settings
    report["crystal_settings"] = stage_crystal_settings(java_root, args.stage)
    from stage_crystal_display import generate as stage_crystal_display
    report["crystal_settings"]["item_display"] = stage_crystal_display(java_root, args.stage)
    for name in ("EnergyCrystalItem", "EnergyCrystalItem.Advanced", "TransferCrystalItem", "TransferCrystalItem.Advanced"):
        report["static_item_hints"]["specialized_classes"].pop(name, None)
    from stage_creative_tabs import stage as stage_creative_tabs
    report["creative_tabs"] = stage_creative_tabs(java_root, args.stage)
    from stage_guidebook import stage as stage_guidebook
    guidebooks=stage_guidebook(args.source,args.stage)
    report["guidebooks"]=guidebooks
    manifests = list((source / "sgjourney/patchouli_books").glob("*/book.json"))
    if manifests and len(manifests) == report["deferred_data"].get("patchouli_books") and not guidebooks["deferred"]:
        report["deferred_data"].pop("patchouli_books", None)
    write_json(args.report, report)
    print(
        f"Converted {report['original_block_models']} block models, {report['recipes']} recipes, "
        f"{report['loot_tables']} loot tables, {report['tags']} tags, and {report['advancements']} advancements. "
        f"Report: {args.report}"
    )


if __name__ == "__main__":
    main()
