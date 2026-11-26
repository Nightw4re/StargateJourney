"""Stage the Java machine recipe catalog for future Horizon machine adapters."""

import argparse
import json
import re
from pathlib import Path
from shutil import copyfile

from stage_assets import read_json, stage_translations, write_json


ROOT = Path(__file__).resolve().parent.parent
JAVA = ROOT / "src/main/java/net/povstalec/sgjourney"
FAMILIES = ("CrystallizingRecipe", "LiquidizingRecipe")
MACHINE_MENU_NUMBERS = 5
MAX_TANK_FLUID_ID_BYTES = 240
# Two shorts per number, then two name lengths and two packed name payloads.
MACHINE_MENU_DATA_SLOTS = 2 * MACHINE_MENU_NUMBERS + 2 + 2 * ((MAX_TANK_FLUID_ID_BYTES + 1) // 2)


def java_source(path):
    text = path.read_text(encoding="utf-8-sig")
    return re.sub(r"//[^\r\n]*|/\*[\s\S]*?\*/", "", text)


def match_one(pattern, text, context):
    matches = re.findall(pattern, text, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"{context}: expected one Java declaration, found {len(matches)}")
    return matches[0]


def registrations(text, table, family):
    pattern = (
        rf'\b(\w+)\s*=\s*{table}\.register\("([a-z0-9_./-]+)",\s*'
        rf"\(\)\s*->\s*{family}\.(\w+)\.(?:TYPE|INSTANCE)\s*\);"
    )
    found = re.findall(pattern, text)
    if not found:
        raise ValueError(f"No {table} bindings found for {family}")
    if len({name for _, _, name in found}) != len(found):
        raise ValueError(f"Duplicate {table} binding for {family}")
    return {name: (field, key) for field, key, name in found}


def codec_default(expression, fluid_ids, context):
    if expression in {"true", "false"}:
        return expression == "true"
    if re.fullmatch(r"-?[\d_]+", expression):
        return int(expression.replace("_", ""))
    fluid = re.fullmatch(
        r"new\s+FluidStack\(\s*(Fluids\.(\w+)|FluidInit\.(\w+)\.get\(\))\s*,\s*([\d_]+)\s*\)",
        expression,
    )
    if fluid:
        fluid_id = f"minecraft:{fluid[2].lower()}" if fluid[2] else fluid_ids[fluid[3]]
        return {"id": fluid_id, "amount": int(fluid[4].replace("_", ""))}
    raise ValueError(f"{context}: unsupported Java codec default {expression}")


def codec_fields(group, fluid_ids, context):
    fields = {}
    pattern = re.compile(
        r'(?P<codec>[\w.]+(?:\([^()]*\))?)\.(?P<kind>fieldOf|optionalFieldOf)'
        r'\(\s*"(?P<name>[\w-]+)"\s*'
        r'(?:,\s*(?P<default>new\s+FluidStack\([^\n]+?\)|-?[\d_]+|true|false))?\)'
        r'\s*\.forGetter',
    )
    # Match the optional FluidStack default through its closing constructor call,
    # including the get() nested inside it.
    for entry in pattern.finditer(group):
        name = entry["name"]
        required = entry["kind"] == "fieldOf"
        if name in fields or required != (entry["default"] is None):
            raise ValueError(f"{context}: inconsistent Java codec field {name}")
        field = {"codec": entry["codec"], "required": required}
        if not required:
            field["default"] = codec_default(entry["default"], fluid_ids, f"{context}.{name}")
        fields[name] = field
    if not fields or len(fields) != len(re.findall(r"\.(?:fieldOf|optionalFieldOf)\s*\(", group)):
        raise ValueError(f"{context}: could not extract every Java codec field")
    return fields


def java_types(java, namespace):
    common = java / "common"
    registration_source = java_source(common / "init/RecipeTypeInit.java")
    fluid_source = java_source(common / "init/FluidInit.java")
    fluid_ids = {
        field: f"{namespace}:{key}"
        for field, key in re.findall(
            r'\b(\w+)\s*=\s*FLUIDS\.register\("([a-z0-9_./-]+)",\s*\(\)\s*->\s*new BaseFlowingFluid\.Source\(',
            fluid_source,
        )
    }
    types = {}
    serializers = set()
    for family in FAMILIES:
        recipes = java_source(common / "recipe" / f"{family}.java")
        type_bindings = registrations(registration_source, "TYPES", family)
        serializer_bindings = registrations(registration_source, "SERIALIZERS", family)
        matched = set()
        for serializer, (serializer_field, serializer_path) in serializer_bindings.items():
            recipe, group = match_one(
                rf"\bclass\s+{serializer}\s+implements\s+RecipeSerializer<(\w+)>\s*\{{"
                r"[\s\S]*?RecordCodecBuilder\.mapCodec\s*\(\s*\(\w+\)\s*->\s*"
                r"\w+\.group\(([\s\S]+?)\)\s*\.apply\(",
                recipes,
                serializer,
            )
            if recipe not in type_bindings or recipe in matched:
                raise ValueError(f"{family}.{serializer}: cannot pair serializer with {recipe} type")
            matched.add(recipe)
            type_field, type_path = type_bindings[recipe]
            serializer_id = f"{namespace}:{serializer_path}"
            type_id = f"{namespace}:{type_path}"
            if type_id in types or serializer_id in serializers:
                raise ValueError(f"Duplicate machine recipe type/serializer {type_id}/{serializer_id}")
            serializers.add(serializer_id)
            types[type_id] = {
                "serializer": serializer_id,
                "java_type_registration": f"RecipeTypeInit.{type_field}",
                "java_serializer_registration": f"RecipeTypeInit.{serializer_field}",
                "java_recipe": f"{family}.{recipe}",
                "java_serializer": f"{family}.{serializer}",
                "fields": codec_fields(group, fluid_ids, f"{family}.{serializer}"),
            }
        if matched != type_bindings.keys():
            raise ValueError(f"{family}: some recipe types have no serializer")
    ingredient = java_source(common / "recipe/CrystallizingIngredient.java")
    ingredient_codecs = {}
    for codec in ("CODEC", "DEPLETABLE_CODEC"):
        group = match_one(
            rf"\b{codec}\s*=\s*RecordCodecBuilder\.mapCodec\([\s\S]+?\.group\(([\s\S]+?)\)\s*\.apply\(",
            ingredient,
            f"CrystallizingIngredient.{codec}",
        )
        ingredient_codecs[f"CrystallizingIngredient.{codec}"] = codec_fields(group, fluid_ids, codec)
    return types, ingredient_codecs


def require_fields(recipe_id, payload, fields, ingredient_codecs):
    if not isinstance(payload, dict):
        raise ValueError(f"{recipe_id}: expected a JSON object")
    for name, field in fields.items():
        if name not in payload:
            if field["required"]:
                raise ValueError(f"{recipe_id}: missing Java codec field {name}")
            continue
        if field["codec"] in ingredient_codecs:
            require_fields(
                f"{recipe_id}.{name}", payload[name], ingredient_codecs[field["codec"]], ingredient_codecs,
            )


def generate(java, source, stage):
    namespace = match_one(r'\bMODID\s*=\s*"([a-z0-9_]+)"', java_source(java / "StargateJourney.java"), "mod ID")
    types, ingredient_codecs = java_types(java, namespace)
    by_serializer = {value["serializer"]: (key, value) for key, value in types.items()}
    paths = source / "data"
    counts = dict.fromkeys(types, 0)
    recipes = {}
    for root in sorted(paths.glob("*/recipe")):
        for path in sorted(root.rglob("*.json")):
            payload = read_json(path)
            if not isinstance(payload, dict) or payload.get("type") not in by_serializer:
                continue
            identifier = f"{root.parent.name}:{path.relative_to(root).with_suffix('').as_posix()}"
            type_id, definition = by_serializer[payload["type"]]
            require_fields(identifier, payload, definition["fields"], ingredient_codecs)
            counts[type_id] += 1
            recipes[identifier] = {"recipe_type": type_id, "data": payload}
    if not recipes:
        raise ValueError(f"No registered Java machine recipes found under {paths}")
    asset = Path("assets") / namespace / "machine_recipes.json"
    write_json(stage / asset, {
        "format_version": 1,
        "types": types,
        "ingredient_codecs": ingredient_codecs,
        "recipes": recipes,
    })
    return {
        "catalog": asset.as_posix(),
        "runtime_available": False,
        "recipes": len(recipes),
        "recipe_types": counts,
    }


def stage_tank_gui(java, source, stage, report, namespace, screen, family):
    renderer = java_source(java / "client/render/FluidTankRenderer.java")
    button = java_source(java / "client/widgets/DumpTankButton.java")
    frame = java_source(java / "client/widgets/SGJourneyButton.java")
    sprite, width, height, button_text = match_one(
        r'super\(StargateJourney\.sgjourneyLocation\("textures/([^"]+)"\), x, y, (\d+), (\d+),'
        r'\s*Component\.empty\(\),\s*Component\.translatable\("([^"]+)"\)',
        button, "dump button sprite and tooltip",
    )
    hover_frame, normal_frame = match_one(r"return isHovered \? (\d+) : (\d+);", frame, "dump button frames")
    tile = int(match_one(r"\bTEXTURE_SIZE\s*=\s*(\d+);", renderer, "tank fluid sprite tile"))
    minimum = int(match_one(r"\bMIN_FLUID_HEIGHT\s*=\s*(\d+);", renderer, "minimum visible fluid level"))
    if "scaledAmount = (amount * height) / capacity;" not in renderer:
        raise ValueError("Java fluid gauge scaling changed")
    renderer_sizes = re.findall(r"new FluidTankRenderer\(menu\.blockEntity\.\w+\(\),\s*true,\s*(\d+),\s*(\d+)\)", screen)
    render_origins = re.findall(r"\.render\(graphics, x \+ (\d+), y \+ (\d+), menu\.get(?:Input|Output)?FluidStack\(\)\)", screen)
    tooltips = re.findall(r"this\.isHovering\((\d+),\s*(\d+),\s*(\d+),\s*(\d+), mouseX, mouseY\)", screen)
    buttons = re.findall(r"new DumpTankButton\(x \+ (\d+), y \+ (\d+), button -> menu\.pressDumpButton\((true|false)?\)\)", screen)
    expected = ("true", "false") if family == "liquidizers" else ("",)
    if tuple(action for _, _, action in buttons) != expected:
        raise ValueError(f"{family}: original tank-dump dispatch changed")
    if any(len(entries) != len(expected) for entries in (renderer_sizes, render_origins, tooltips, buttons)):
        raise ValueError(f"{family}: inconsistent Java tank GUI layout")
    empty = match_one(r'fluidStack\.isEmpty\(\) \? "([^"]+)" : fluidStack\.getFluidType\(', screen, "empty tank tooltip") if len(expected) == 1 else None
    if empty is None:
        translations = set(re.findall(r'fluidStack\.isEmpty\(\) \? "([^"]+)" : fluidStack\.getFluidType\(', screen))
        if len(translations) != 1:
            raise ValueError(f"{family}: missing shared empty-tank tooltip")
        empty = translations.pop()
    assets = source / "assets" / namespace
    pack = stage / "assets" / namespace
    destination = pack / "textures" / sprite
    destination.parent.mkdir(parents=True, exist_ok=True)
    copyfile(assets / "textures" / sprite, destination)
    stage_translations(assets, pack, [empty, button_text])

    def rect(values):
        return list(map(int, values))

    widgets = [
        {
            "tank": role, "button_id": index, "fluid_rect": rect(origin + size),
            "tooltip_rect": rect(tooltip), "button_rect": rect(button_pos[:2] + (width, height)),
        }
        for index, (origin, size, tooltip, button_pos, role) in enumerate(
            zip(render_origins, renderer_sizes, tooltips, buttons, ("input", "output"))
        )
    ]
    report["machine_recipes"].setdefault("tank_controls", {})[family] = widgets
    protocol = stage / "src/machine_tank_protocol_generated.rs"
    protocol.parent.mkdir(parents=True, exist_ok=True)
    protocol.write_text(
        "// Generated together with the machine menu data-slot declarations.\n"
        f"pub(super) const NUMERIC_FIELDS: usize = {MACHINE_MENU_NUMBERS};\n"
        f"pub(super) const MAX_ID_BYTES: usize = {MAX_TANK_FLUID_ID_BYTES};\n"
        f"pub(super) const DATA_SLOTS: usize = {MACHINE_MENU_DATA_SLOTS};\n",
        encoding="utf-8",
    )
    declaration = ["pub(super) const TANK_GUI: TankGui = TankGui {", "    tanks: &["]
    for widget in widgets:
        fields = ", ".join(
            f"{key}: [{', '.join(f'{coord}.0' for coord in widget[key])}]"
            for key in ("fluid_rect", "tooltip_rect", "button_rect")
        )
        role = widget["tank"].capitalize()
        declaration.append(f"        TankWidget {{ tank: Tank::{role}, button_id: {widget['button_id']}, {fields} }},")
    declaration.extend([
        "    ],",
        f'    button_sprite: "{namespace}:{Path(sprite).with_suffix("").as_posix()}", button_tip: "{button_text}", empty_tip: "{empty}",',
        f"    tile_size: {tile}.0, min_height: {minimum}.0, hover_frame: {hover_frame}.0, normal_frame: {normal_frame}.0,",
        "};",
    ])
    return "\n".join(declaration)


def java_body(text, signature):
    found = re.search(signature + r"\s*\{", text)
    if not found:
        raise ValueError(f"Missing Java method {signature}")
    depth = 1
    for pos in range(found.end(), len(text)):
        depth += (text[pos] == "{") - (text[pos] == "}")
        if not depth:
            return text[found.end():pos]
    raise ValueError(f"Unclosed Java method {signature}")


def automation_layout(entity, menu, roles):
    # Native slot indices follow the same role order as the generated screen.
    handlers = {}
    for index, role in enumerate(roles):
        handler, local = match_one(
            rf"this\.{role}\s*=\s*this\.addBlockEntitySlot\(new SlotItemHandler\(this\.blockEntity\.(\w+),\s*(\d+),",
            menu, role,
        )
        handlers.setdefault(handler, {})[int(local)] = index
    lazy = dict(re.findall(r"Lazy<IItemHandler>\s+(\w+)\s*=\s*Lazy.of\(\(\)\s*->\s*(\w+)\);", entity))
    faces = {}
    constraints = {}
    body = java_body(entity, r"IItemHandler\s+getItemHandler\(Direction side\)").strip()
    pattern = re.compile(r"(?:else\s+)?(?:if\s*\(side\s*==\s*(.*?)\)\s*)?return\s+(\w+)\.get\(\);", re.S)
    directions = {"Direction.UP": "up", "Direction.DOWN": "down", "getDirection().getClockWise()": "cw",
                  "getDirection().getCounterClockWise()": "ccw", None: "default"}
    while body:
        branch = pattern.match(body)
        if not branch or branch[1] not in directions or branch[2] not in lazy:
            raise ValueError(f"Unsupported Java machine capability branch: {body[:120]}")
        body = body[branch.end():].strip()
        face = directions[branch[1]]
        if face in faces or ("default" in faces) or (face == "default" and body):
            raise ValueError("Ambiguous Java machine capability branch order")
        handler = lazy[branch[2]]
        factory, argument = match_one(rf"ItemStackHandler\s+{handler}\s*=\s*(\w+)\((true|false)?\);", entity, handler)
        method = java_body(entity, rf"ItemStackHandler\s+{factory}\((?:boolean \w+)?\)")
        count = int(match_one(r"new ItemStackHandler\((\d+)\)", method, factory))
        slots = handlers[handler]
        if set(slots) != set(range(count)):
            raise ValueError(f"Java handler {handler} has slots missing from its menu")
        restricted = "isItemValid(" in method
        if restricted:
            match_one(r"isItemValid\([^)]*\)\s*\{\s*return (stack.getCapability\(Capabilities.FluidHandler.ITEM\) != null);"
                      r"\s*\}", method, factory)
        if "insertItem(" in method:
            insert = java_body(method, r"ItemStack\s+insertItem\([^)]*\)")
            if not restricted or not re.fullmatch(
                r"\s*if\s*\(!isItemValid\(slot,\s*stack\)\)\s*return stack;\s*"
                r"return super\.insertItem\(slot,\s*stack,\s*simulate\);\s*", insert,
            ):
                raise ValueError(f"Unsupported Java insertion rule for {factory}")
        if "extractItem(" in method:
            raise ValueError(f"Unsupported Java extraction rule for {factory}")
        limit = 64  # NeoForge ItemStackHandler.getSlotLimit
        if "getSlotLimit(" in method:
            value = match_one(r"getSlotLimit\(int slot\)\s*\{\s*return ([^;]+);\s*\}", method, factory)
            if value.isdecimal():
                limit = int(value)
            else:
                choices = re.fullmatch(r"input\s*\?\s*(\d+)\s*:\s*(\d+)", value)
                if not choices or not argument:
                    raise ValueError(f"Unknown slot limit for {factory}: {value}")
                limit = int(choices[1 if argument == "true" else 2])
        faces[face] = [slots[i] for i in range(count)]
        constraints.update({index: (limit, restricted) for index in slots.values()})
    if "default" not in faces:
        raise ValueError("Java machine has no default automation face")
    return faces, constraints


def automation_rust(java, menu, roles, entity):
    faces, constraints = automation_layout(java_source(java / f"common/block_entities/tech/{entity}.java"), menu, roles)
    ordered = [faces.get(face, faces["default"]) for face in ("down", "up", "cw", "ccw", "default")]
    limits = [constraints.get(index, (0, False)) for index in range(len(roles))]
    return (
        "pub(super) const AUTOMATION_FACES: [&[u32]; 5] = [" + ", ".join(f"&{face}" for face in ordered) + "];\n"
        "pub(super) const AUTOMATION_LIMITS: &[(u32, bool)] = &[" +
        ", ".join(f"({limit}, {str(fluid).lower()})" for limit, fluid in limits) + "];\n"
    )


def stage_liquidizers(java, source, stage, report):
    catalog = read_json(stage / report["machine_recipes"]["catalog"])
    common = java / "common"
    configs = java_source(common / "config/CommonTechConfig.java")
    entities = java_source(common / "init/BlockEntityInit.java")
    menu = java_source(common / "menu/LiquidizerMenu.java")
    screen = java_source(java / "client/screens/LiquidizerScreen.java")
    namespace = match_one(r'\bMODID\s*=\s*"([a-z0-9_]+)"', java_source(java / "StargateJourney.java"), "mod ID")
    roles = ("itemInputSlotIndex", "fluidItemInputSlotIndex", "fluidItemOutputSlotIndex",
             "fluidItemOutputDumpSlotIndex", "fluidItemInputDumpSlotIndex", "energySlotIndex")
    slots = [
        match_one(
            rf"\bthis\.{role}\s*=\s*this\.addBlockEntitySlot\(new SlotItemHandler\(this\.blockEntity\.\w+,\s*\d+,\s*(\d+),\s*(\d+)\)\)",
            menu, role,
        )
        for role in roles
    ]
    inventory = match_one(r"addPlayerInventory\(inventory,\s*(\d+),\s*(\d+)\)", menu, "inventory")
    layout = [
        f"pub(super) const SLOT_POSITIONS: [[f32; 2]; {len(slots)}] = ["
        + ", ".join(f"[{x}.0, {y}.0]" for x, y in slots) + "];",
        f"pub(super) const INVENTORY_ORIGIN: [f32; 2] = [{inventory[0]}.0, {inventory[1]}.0];",
    ]
    for entity, fields in (
        ("EnergyBlockEntity", ("ENERGY",)),
        ("ProgressRecipeEnergyBlockEntity", ("PROGRESS",)),
        ("AbstractLiquidizerEntity", ("FLUID_TANK_1", "FLUID_TANK_2")),
    ):
        text = java_source(common / "block_entities/tech" / f"{entity}.java")
        for field in fields:
            key = match_one(rf'\bString\s+{field}\s*=\s*"([^"]+)"', text, field)
            layout.append(f"pub(super) const {field}: &str = {json.dumps(key)};")
    settings = {
        "capacity": "getEnergyCapacity", "energy_receive": "getMaxEnergyReceive",
        "energy_per_tick": "energyPerProgressTick", "input_capacity": "inputFluidTankCapacity",
        "output_capacity": "outputFluidTankCapacity", "fluid_receive": "maxFluidReceive",
        "fluid_extract": "maxFluidExtract",
    }
    rows = []
    runtime = set()
    for entity, screen_class in (
        ("NaquadahLiquidizerEntity", "LiquidNaquadah"),
        ("HeavyNaquadahLiquidizerEntity", "HeavyLiquidNaquadah"),
    ):
        block = match_one(
            rf'\bBLOCK_ENTITIES\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*BlockEntityType\.Builder\.of\({entity}::new,',
            entities, entity,
        )
        machine = java_source(common / "block_entities/tech" / f"{entity}.java")
        kind = match_one(r"return\s+(LiquidizingRecipe\.\w+)\.TYPE;", machine, f"{entity} recipe type")
        kind_id = next(key for key, recipe in catalog["types"].items() if recipe["java_recipe"] == kind)
        runtime.add(kind_id)
        recipe_codec = catalog["types"][kind_id]
        texture = match_one(rf'\bclass {screen_class}\b[\s\S]*?sgjourneyLocation\("textures/([^"]+)"\)',
                            screen, screen_class)
        original = source / "assets" / namespace / "textures" / texture
        output = stage / "assets" / namespace / "textures" / texture
        output.parent.mkdir(parents=True, exist_ok=True)
        copyfile(original, output)
        write_json(stage / "data" / namespace / "horizon/menu" / (block + ".json"), {
            "slots": len(slots), "data_slots": MACHINE_MENU_DATA_SLOTS,
        })
        fields = {
            "block": f"{namespace}:{block}", "recipe_type": kind_id,
            "serializer": recipe_codec["serializer"], "texture": f"{namespace}:{Path(texture).with_suffix('').as_posix()}",
        }
        for name, method in settings.items():
            config = match_one(
                rf"\b{method}\(\)\s*\{{\s*return (?:CommonTechConfig|SyncedConfig)\.(\w+)\.get\(\);",
                machine, method,
            )
            value = match_one(rf'\.defineInRange\("server\.{config}",\s*([\d_]+)L?,', configs, config)
            fields[name] = int(value.replace("_", ""))
            if not 0 <= fields[name] <= 2**31 - 1:
                raise ValueError(f"{config} exceeds the pinned machine UI/capability range")
        for fluid in ("input_fluid", "output_fluid"):
            default = recipe_codec["fields"][fluid]["default"]
            fields[f"default_{fluid}"] = (default["id"], default["amount"])
        fields["default_progress"] = recipe_codec["fields"]["progress"]["default"]
        row = ", ".join(
            f"{name}: ({json.dumps(value[0])}, {value[1]})" if isinstance(value, tuple)
            else f"{name}: {json.dumps(value)}"
            for name, value in fields.items()
        )
        rows.append(f"    MachineConfig {{ {row} }},")
    fluids = dict(re.findall(
        r'\b(\w+)\s*=\s*FLUIDS\.register\("([a-z0-9_./-]+)",\s*\(\)\s*->\s*new BaseFlowingFluid\.Source\(',
        java_source(common / "init/FluidInit.java"),
    ))
    buckets = re.findall(
        r'ITEMS\.register\("([a-z0-9_./-]+)",\s*\(\)\s*->\s*new BucketItem\(FluidInit\.(\w+)\.get\(\)',
        java_source(common / "init/ItemInit.java"),
    )
    if not buckets:
        raise ValueError("Could not find the original mod's filled buckets")
    bucket_rows = [f'    ("{namespace}:{bucket}", "{namespace}:{fluids[fluid]}"),' for bucket, fluid in buckets]
    generated = stage / "src/machines_generated.rs"
    generated.parent.mkdir(parents=True, exist_ok=True)
    from stage_machine_dump import generate as generate_dump
    dump_rules = generate_dump(common)
    gui = stage_tank_gui(java, source, stage, report, namespace, screen, "liquidizers")
    report["machine_recipes"].setdefault("tank_control_anchors", {})["liquidizers"] = list(map(int, slots[0]))
    generated.write_text(
        "// Generated from Java liquidizer entities, menus, recipe codecs and configuration.\n"
        "use super::{MachineConfig, Tank, TankGui, TankWidget};\n" + "\n".join(layout) + "\n" + gui + "\n" + automation_rust(java, menu, roles, "AbstractLiquidizerEntity") + dump_rules
        + "pub(super) const MACHINES: &[MachineConfig] = &[\n" + "\n".join(rows) + "\n];\n"
        "pub(super) const BUCKETS: &[(&str, &str)] = &[\n" + "\n".join(bucket_rows) + "\n];\n",
        encoding="utf-8",
    )
    published = []
    for identifier, recipe in catalog["recipes"].items():
        if recipe["recipe_type"] not in runtime:
            continue
        pack_namespace, name = identifier.split(":", 1)
        path = f"{name}.json"
        write_json(stage / "data" / pack_namespace / "recipe" / path, recipe["data"])
        if pack_namespace == namespace and report.get("skipped_recipes", {}).pop(path, None) is not None:
            report["recipes"] = report.get("recipes", 0) + 1
        published.append(identifier)
    report["machine_recipes"].update(
        runtime_available=True, runtime_recipe_types=sorted(runtime), runtime_recipes=published,
        deferred_recipe_types=sorted(set(catalog["types"]) - runtime),
    )


def stage_crystallizers(java, source, stage, report):
    from stage_model_states import HORIZONTAL_FACING_TEMPLATE

    catalog = read_json(stage / report["machine_recipes"]["catalog"])
    common = java / "common"
    config_source = java_source(common / "config/CommonTechConfig.java")
    entities = java_source(common / "init/BlockEntityInit.java")
    menu = java_source(common / "menu/CrystallizerMenu.java")
    screen = java_source(java / "client/screens/CrystallizerScreen.java")
    block_source = java_source(common / "blocks/tech/AbstractCrystallizerBlock.java")
    default_facing = match_one(r"registerDefaultState\(this\.stateDefinition\.any\(\)\.setValue\(FACING, Direction\.(\w+)\)\)",
                               block_source, "crystallizer facing default").lower()
    match_one(r"setValue\(FACING, (context\.getHorizontalDirection\(\)\.getOpposite\(\))\)",
              block_source, "crystallizer placement facing")
    namespace = match_one(r'\bMODID\s*=\s*"([a-z0-9_]+)"', java_source(java / "StargateJourney.java"), "mod ID")
    roles = ("crystalBaseSlotIndex", "leftIngredientSlotIndex", "rightIngredientSlotIndex",
             "outputSlotIndex", "liquidContainerDumpSlotIndex", "liquidContainerInputSlotIndex", "energySlotIndex")
    slots = [
        match_one(
            rf"\bthis\.{role}\s*=\s*this\.addBlockEntitySlot\(new SlotItemHandler\(this\.blockEntity\.\w+,\s*\d+,\s*(\d+),\s*(\d+)\)\)",
            menu, role,
        )
        for role in roles
    ]
    inventory = match_one(r"addPlayerInventory\(inventory,\s*(\d+),\s*(\d+)\)", menu, "inventory origin")
    items = dict(re.findall(
        r'\b(\w+)\s*=\s*ITEMS\.register\("([a-z0-9_./-]+)"',
        java_source(common / "init/ItemInit.java"),
    ))
    components = java_source(common / "init/DataComponentInit.java")
    energy_component = match_one(
        r'\bENERGY\s*=\s*register\("([a-z0-9_./-]+)",\s*builder\s*->\s*builder\.persistent\(Codec\.LONG\)',
        components, "energy component",
    )
    extra_components = []
    for field in ("STARGATE_VARIANT", "STARGATE_UPGRADE"):
        identifier = match_one(
            rf'\b{field}\s*=\s*register\("([a-z0-9_./-]+)",\s*builder\s*->\s*builder\.persistent\(ResourceLocation\.CODEC\)',
            components, field,
        )
        extra_components.append(f"{namespace}:{identifier}")
    item_config = java_source(common / "config/CommonCrystalConfig.java")
    crystal_rows = []
    for field, capacity in (
        ("ENERGY_CRYSTAL", "energy_crystal_capacity"),
        ("ADVANCED_ENERGY_CRYSTAL", "advanced_energy_crystal_capacity"),
    ):
        value = match_one(rf'\b{capacity}\s*=\s*server\b[^;]*?\.defineInRange\("server\.[^"]+",\s*([\d_]+)L?,', item_config, capacity)
        crystal_rows.append(f'    ("{namespace}:{items[field]}", {int(value.replace("_", ""))}),')
    output_fields = {
        "capacity": "getEnergyCapacity", "energy_receive": "getMaxEnergyReceive",
        "energy_per_tick": "energyPerProgressTick", "input_capacity": "inputFluidTankCapacity",
        "fluid_receive": "maxFluidReceive",
    }
    rows = []
    runtime = set()
    for entity, screen_class in (("CrystallizerEntity", "Crystallizer"),
                                 ("AdvancedCrystallizerEntity", "AdvancedCrystallizer")):
        block = match_one(
            rf'\bBLOCK_ENTITIES\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*BlockEntityType\.Builder\.of\({entity}::new,',
            entities, entity,
        )
        machine = java_source(common / "block_entities/tech" / f"{entity}.java")
        kind = match_one(r"return\s+(CrystallizingRecipe\.\w+)\.TYPE;", machine, entity)
        kind_id = next(key for key, definition in catalog["types"].items() if definition["java_recipe"] == kind)
        runtime.add(kind_id)
        recipe_codec = catalog["types"][kind_id]
        texture = match_one(rf'\bstatic class {screen_class}\b[\s\S]*?sgjourneyLocation\("textures/([^"]+)"\)',
                            screen, screen_class)
        output = stage / "assets" / namespace / "textures" / texture
        output.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source / "assets" / namespace / "textures" / texture, output)
        write_json(stage / "data" / namespace / "horizon/menu" / (block + ".json"), {
            "slots": len(slots), "data_slots": MACHINE_MENU_DATA_SLOTS,
        })
        definition = stage / "data" / namespace / "horizon/block" / (block + ".json")
        if definition.is_file():
            states = read_json(source / "assets" / namespace / "blockstates" / (block + ".json"))
            facings = [match_one(r"^facing=(north|east|south|west)$", state, block) for state in states["variants"]]
            if set(facings) != {"north", "east", "south", "west"} or len(facings) != 4:
                raise ValueError(f"{block}: expected all four Java model facings")
            existing = read_json(definition)
            properties = existing.setdefault("state_properties", {})
            if existing["template"] == HORIZONTAL_FACING_TEMPLATE:
                properties.pop("facing", None)
            else:
                properties["facing"] = {"type": "enum", "values": facings}
            existing.setdefault("default_state", {})["facing"] = default_facing
            write_json(definition, existing)
            write_json(stage / "assets" / namespace / "blockstates" / (block + ".json"), states)
            if report.get("fallback_models", {}).pop(f"{namespace}:{block}", None) is not None:
                report["original_block_models"] = report.get("original_block_models", 0) + 1
        fields = {
            "block": f"{namespace}:{block}", "recipe_type": kind_id,
            "serializer": recipe_codec["serializer"], "texture": f"{namespace}:{Path(texture).with_suffix('').as_posix()}",
            "output_capacity": 0, "fluid_extract": 0, "default_progress": recipe_codec["fields"]["progress"]["default"],
        }
        for name, method in output_fields.items():
            config = match_one(
                rf"\b{method}\(\)\s*\{{\s*return (?:CommonTechConfig|SyncedConfig)\.(\w+)\.get\(\);",
                machine, method,
            )
            value = match_one(rf'\.defineInRange\("server\.{config}",\s*([\d_]+)L?,', config_source, config)
            fields[name] = int(value.replace("_", ""))
            if not 0 <= fields[name] <= 2**31 - 1:
                raise ValueError(f"{config} exceeds the pinned machine UI/capability range")
        default_fluid = recipe_codec["fields"]["input_fluid"]["default"]
        row = ", ".join(f"{key}: {json.dumps(value)}" for key, value in fields.items())
        rows.append(f'    MachineConfig {{ {row}, default_input_fluid: ({json.dumps(default_fluid["id"])}, '
                    f'{default_fluid["amount"]}), default_output_fluid: ("minecraft:empty", 0) }},')
    output = stage / "src/crystallizers_generated.rs"
    output.parent.mkdir(parents=True, exist_ok=True)
    gui = stage_tank_gui(java, source, stage, report, namespace, screen, "crystallizers")
    report["machine_recipes"].setdefault("tank_control_anchors", {})["crystallizers"] = list(map(int, slots[0]))
    output.write_text(
        "// Generated from Java crystallizer entities, menus, recipe codecs and configuration.\n"
        "use super::{MachineConfig, Tank, TankGui, TankWidget};\n"
        + gui + "\n" + automation_rust(java, menu, roles, "AbstractCrystallizerEntity")
        + f"pub(super) const CRYSTAL_SLOTS: [[f32; 2]; {len(slots)}] = ["
        + ", ".join(f"[{x}.0, {y}.0]" for x, y in slots) + "];\n"
        f"pub(super) const INVENTORY_ORIGIN: [f32; 2] = [{inventory[0]}.0, {inventory[1]}.0];\n"
        f'pub(super) const ENERGY_COMPONENT: &str = "{namespace}:{energy_component}";\n'
        f'pub(super) const POWER_CELL: &str = "{namespace}:{items["NAQUADAH_POWER_CELL"]}";\n'
        f'pub(super) const UPGRADE_CRYSTAL: &str = "{namespace}:{items["STARGATE_UPGRADE_CRYSTAL"]}";\n'
        f"pub(super) const CRYSTAL_COMPONENTS: &[&str] = &{json.dumps(extra_components)};\n"
        "pub(super) const ENERGY_CRYSTALS: &[(&str, i64)] = &[\n" + "\n".join(crystal_rows) + "\n];\n"
        "pub(super) const CRYSTALLIZERS: &[MachineConfig] = &[\n" + "\n".join(rows) + "\n];\n",
        encoding="utf-8",
    )
    published = []
    for identifier, recipe in catalog["recipes"].items():
        if recipe["recipe_type"] not in runtime:
            continue
        pack_namespace, name = identifier.split(":", 1)
        path = f"{name}.json"
        write_json(stage / "data" / pack_namespace / "recipe" / path, recipe["data"])
        if pack_namespace == namespace and report.get("skipped_recipes", {}).pop(path, None) is not None:
            report["recipes"] = report.get("recipes", 0) + 1
        published.append(identifier)
    state = report["machine_recipes"]
    state.update(
        runtime_available=True,
        runtime_recipe_types=sorted(runtime.union(state.get("runtime_recipe_types", []))),
        runtime_recipes=sorted(published + state.get("runtime_recipes", [])),
        deferred_recipe_types=sorted(set(catalog["types"]) - runtime - set(state.get("runtime_recipe_types", []))),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT / "src/main/resources")
    parser.add_argument("--java", type=Path, default=JAVA)
    parser.add_argument("--liquidizers", action="store_true", help="stage liquidizer runtime data and original UI")
    parser.add_argument("--crystallizers", action="store_true", help="stage crystallizer runtime data and original UI")
    args = parser.parse_args()
    report = read_json(args.report) if args.report.is_file() else {}
    machine_recipes = generate(args.java, args.source, args.stage)
    report["machine_recipes"] = machine_recipes
    if args.liquidizers:
        stage_liquidizers(args.java, args.source, args.stage, report)
    if args.crystallizers:
        stage_crystallizers(args.java, args.source, args.stage, report)
    if args.liquidizers and args.crystallizers:
        from stage_machine_harvest import stage as stage_harvest
        report["machine_harvest"] = stage_harvest(args.java, args.source, args.stage)
        from stage_transceiver import stage as stage_transceiver
        report["transceiver"] = stage_transceiver(args.java, args.source, args.stage)
        from stage_gdo import stage as stage_gdo
        report["gdo"] = stage_gdo(args.java, args.source, args.stage)
        from stage_auto_dialer import stage as stage_auto_dialer
        report["auto_dialer"] = stage_auto_dialer(args.java, args.source, args.stage)
    write_json(args.report, report)
    active = len(machine_recipes.get("runtime_recipes", []))
    print(f"Machine recipes: {machine_recipes['recipes']} original recipes, {active} published for native machines.")


if __name__ == "__main__":
    main()
