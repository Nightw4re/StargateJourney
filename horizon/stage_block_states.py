"""Read state declarations for blocks whose Java models are already portable."""

import json
import re
from dataclasses import dataclass


@dataclass
class BlockStatePort:
    template: str
    model_values: dict
    definition: dict
    deferred_behavior: str


class UnsupportedBlockState(ValueError):
    """The Java declaration no longer matches a supported state conversion."""


def read_block_state_port(initializer, java_blocks):
    engraved = re.match(r"\s*\(\s*\)\s*->\s*new\s+(CartoucheBlock|SymbolBlock)\.(\w+)\s*\(", initializer)
    if engraved:
        return engraving_state_port(java_blocks, *engraved.groups())
    constructor = re.match(r"\s*\(\s*\)\s*->\s*new\s+(\w+)\s*\(", initializer)
    if not constructor:
        return None
    name = constructor[1]
    if name == "SecretSwitchBlock":
        source = (java_blocks / "SecretSwitchBlock.java").read_text(encoding="utf-8")
        flag = re.search(r'POWERED\s*=\s*BooleanProperty\.create\("(\w+)"\)', source)
        default = re.search(r'\.setValue\(AXIS,\s*Direction\.Axis\.(\w)\)\.setValue\(POWERED,\s*(true|false)\)', source)
        if not flag or not default:
            raise UnsupportedBlockState("Missing original secret switch defaults")
        axes = ["x","y","z"]
        return BlockStatePort("minecraft:stone", {"axis":set(axes), flag[1]:{"true","false"}},
                              {"state_properties":{"axis":{"type":"enum","values":axes}, flag[1]:{"type":"boolean"}},
                               "default_state":{"axis":default[1].lower(), flag[1]:default[2]}}, "")
    if name == "ChevronBlock":
        from stage_universe_chevron import state_port
        return state_port(java_blocks,initializer)
    if name == "GoldenIdolBlock":
        return golden_idol_state(java_blocks, initializer)
    if name == "NaquadriaOreBlock":
        return naquadria_state_port(java_blocks)
    if name in {"NaquadahOreBlock", "ExplosiveBlock"}:
        return explosive_state_port(java_blocks, name)
    if name in {"WeatheringPillarLampBlock", "WaxedPillarLampBlock"}:
        return pillar_lamp_state_port(name, initializer, java_blocks)
    if name == "FirePitBlock":
        return fire_pit_state_port(initializer, java_blocks)
    if name == "GoauldRingPanelBlock":
        return ring_panel_state_port(java_blocks)
    if name == "TransceiverBlock":
        from stage_transceiver import state_port
        return state_port(java_blocks, initializer)
    machine_source = java_blocks / "tech" / f"{name}.java"
    if machine_source.is_file():
        machine = machine_source.read_text(encoding="utf-8-sig")
        if re.search(rf"\bclass\s+{re.escape(name)}\s+extends\s+AbstractLiquidizerBlock\b", machine):
            return liquidizer_state_port(machine, machine_source.with_name("AbstractLiquidizerBlock.java"), initializer)
    return None


def directional_properties(initializer):
    # BlockProperties uses vanilla MapColor palette IDs and the ID of a block with the desired sound.
    properties = {"push_reaction":"PUSH_PULL"}
    color = re.search(r"\.mapColor\(MapColor\.(\w+)\)", initializer)
    if color:
        colors = {"GOLD":30, "METAL":6}
        if color[1] not in colors:
            raise UnsupportedBlockState(f"Unconverted MapColor.{color[1]}")
        properties["map_color"] = colors[color[1]]
    sound = re.search(r"\.sound\(SoundType\.(\w+)\)", initializer)
    sounds = {"METAL":"minecraft:gold_block", "STONE":"minecraft:stone"}
    if sound and sound[1] not in sounds:
        raise UnsupportedBlockState(f"Unconverted SoundType.{sound[1]}")
    properties["sounds"] = sounds[sound[1] if sound else "STONE"]
    if ".pushReaction(" in initializer:
        raise UnsupportedBlockState("Review the explicit Java piston reaction")
    return properties


def golden_idol_state(java_blocks, initializer):
    body = (java_blocks / "GoldenIdolBlock.java").read_text(encoding="utf-8")
    boxes = {name: [float(x.strip().rstrip("DdFf"))/16 for x in coords.split(",")] for name,coords in
             re.findall(r'VoxelShape\s+(\w+)\s*=\s*Block\.box\(([^)]+)\)', body)}
    shapes = {name: [boxes[x.strip()] for x in parts.split(",")] for name,parts in
              re.findall(r'VoxelShape\s+(\w+)\s*=\s*Shapes\.or\(([^)]+)\)', body)}
    match = re.search(r'return direction\.getAxis\(\) == Direction\.Axis\.X \? (\w+) : (\w+);', body)
    default = re.search(r'registerDefaultState\(this.stateDefinition.any\(\).setValue\(FACING, Direction\.(\w+)\)', body)
    if not match or not default or "context.getHorizontalDirection().getOpposite()" not in body:
        raise UnsupportedBlockState("Golden idol placement or voxel shape changed")
    if not re.search(r"boolean\s+propagatesSkylightDown\([^)]*\)\s*\{\s*return true;", body):
        raise UnsupportedBlockState("Golden idol no longer transmits skylight unconditionally")
    sides = {f:shapes[match[1] if f in {"east","west"} else match[2]] for f in ("north","south","east","west")}
    return BlockStatePort("minecraft:white_glazed_terracotta", {"facing":set(sides)},
                          {"default_state":{"facing":default[1].lower()},
                           "properties":{**directional_properties(initializer), "occludes":False},
                           "shapes":{"properties":["facing"], "values":sides}},
                          "Java uses shape-based face occlusion for rendering and bypasses shape checks for light. "
                          "Horizon uses one occludes flag: enabling it on a partial outline also enables directional "
                          "light occlusion. Disabling it keeps Java skylight and omits the partial face culling.")


def engraving_state_port(java_blocks, name, subclass):
    source = (java_blocks / f"{name}.java").read_text(encoding="utf-8-sig")
    orient = (java_blocks.parent / "blockstates/Orientation.java").read_text(encoding="utf-8-sig")
    values = re.findall(r'\b[A-Z]+\("([a-z]+)",\s*[\d-]+,\s*[\d-]+\)', orient)
    cartouche = name == "CartoucheBlock"
    facing = ["north", "east", "south", "west"] + ([] if cartouche else ["up", "down"])
    keys = {"facing": facing, "orientation": values}
    if cartouche:
        keys["half"] = ["lower", "upper"]
    builder = re.search(r"createBlockStateDefinition\([^{}]*\)\s*\{([^}]+)\}", source)
    if (not re.search(rf'class\s+{subclass}\s+extends\s+{name}\b', source) or not builder
            or set(re.findall(r"\.add\((\w+)\)", builder[1])) != {k.upper() for k in keys}
            or "setValue(FACING, Direction.NORTH)" not in source or not values
            or (cartouche and "setValue(HALF, DoubleBlockHalf.LOWER)" not in source)):
        raise UnsupportedBlockState(f"Unsupported {name} Java state schema")
    definition = {
        "state_properties": {key: {"type": "enum", "values": v} for key, v in keys.items()},
        "default_state": {key: v[0] for key, v in keys.items()},
    }
    reaction = re.search(r"getPistonPushReaction\([^)]*\)\s*\{\s*return PushReaction\.(\w+)\s*;", source)
    if reaction:
        if reaction[1] != "BLOCK":
            raise UnsupportedBlockState(f"Unsupported {name} piston reaction {reaction[1]}")
        definition["properties"] = {"push_reaction": "IMMOVEABLE"}
    return BlockStatePort("minecraft:stone", {key: set(v) for key, v in keys.items()},
                          definition, "")


def liquidizer_state_port(machine, parent_path, initializer):
    parent = parent_path.read_text(encoding="utf-8-sig")
    compact = re.sub(r"\s+", "", parent)
    if (
        "extendsHorizontalDirectionalBlock" not in compact
        or not re.search(r"createBlockStateDefinition\([^)]*\)\{\w+\.add\(FACING\);\}", compact)
        or not re.search(r"getStateForPlacement\(BlockPlaceContext(\w+)\)\{returnthis\.defaultBlockState\(\)"
                         r"\.setValue\(FACING,\1\.getHorizontalDirection\(\)\.getOpposite\(\)\);\}", compact)
        or re.search(r"\b(getStateForPlacement|createBlockStateDefinition|registerDefaultState)\s*\(", machine)
        or re.search(r"\b(getShape|getCollisionShape)\s*\(", machine + parent)
    ):
        raise UnsupportedBlockState("liquidizer placement or shape no longer matches a horizontal cube")
    default = re.search(r"registerDefaultState\(this\.stateDefinition\.any\(\)\.setValue\(FACING,"
                        r"Direction\.(NORTH|EAST|SOUTH|WEST)\)\)", compact)
    if not default:
        raise UnsupportedBlockState("liquidizer default facing changed in Java")
    return BlockStatePort(
        "minecraft:white_glazed_terracotta", {"facing": {"north", "east", "south", "west"}},
        {"state_properties": {}, "default_state": {"facing": default[1].lower()},
         "properties": directional_properties(initializer)},
        "",
    )


def uses_default_dispenser(java):
    registration = re.compile(r'\bregisterBehavior\s*\(|\bDISPENSER_REGISTRY\b')
    return not any(registration.search(path.read_text(encoding="utf-8-sig"))
                   for path in java.rglob("*.java"))


def ring_panel_state_port(java_blocks):
    directory = java_blocks / "transporter_controller"
    panel = (directory / "GoauldRingPanelBlock.java").read_text(encoding="utf-8-sig")
    parent = (directory / "TransporterControllerBlock.java").read_text(encoding="utf-8-sig")
    facing = {"east", "south", "west", "north"}
    shape_method = re.search(r"switch\s*\(state\.getValue\(FACING\)\)\s*\{([^}]+)\}", panel)
    if not shape_method or "state.add(FACING)" not in parent:
        raise UnsupportedBlockState("Ring panel facing no longer selects the original horizontal shape")
    boxes = {
        name: [float(value.strip().rstrip("dDfF")) / 16 for value in args.split(",")]
        for name, args in re.findall(r"VoxelShape\s+(\w+)\s*=\s*Block\.box\(([^)]+)\)", panel)
    }
    shapes = {name.lower(): [boxes[box]] for name, box in re.findall(
        r"case\s+(\w+)\s*->\s*(\w+)\s*;", shape_method[1],
    )}
    default = re.search(r"default\s*->\s*(\w+)\s*;", shape_method[1])
    rest = facing - shapes.keys()
    if len(rest) != 1 or default is None or shapes.keys() - facing:
        raise UnsupportedBlockState("Ring panel no longer has four horizontal shapes")
    shapes[rest.pop()] = [boxes[default[1]]]
    # With no mod dispenser registrations the panel follows vanilla item ejection.
    dispense_gap = ("" if uses_default_dispenser(java_blocks.parents[1])
                    else "Review the new Java dispenser registrations: Horizon only inherits default item ejection for the panel")
    return BlockStatePort(
        "minecraft:white_glazed_terracotta", {"facing": facing},
        {"state_properties": {}, "shapes": {"properties": ["facing"], "values": shapes}},
        dispense_gap,
    )


def explosive_state_port(java_blocks, class_name):
    parent = (java_blocks / "ExplosiveBlock.java").read_text(encoding="utf-8-sig")
    flag = re.search(r'(\w+)\s*=\s*BooleanProperty\.create\(\s*"(\w+)"\s*\)', parent)
    added = re.search(r'\bbuilder\.add\(\s*(\w+)\s*\)', parent)
    if not flag or not added or added[1] != flag[1]:
        raise UnsupportedBlockState("Unsupported explosive ore state declaration")
    child = (java_blocks / f"{class_name}.java").read_text(encoding="utf-8-sig")
    default = re.search(r'\bregisterDefaultState\(this\.stateDefinition\.any\(\)\.setValue\(\s*'
                        + re.escape(flag[1]) + r'\s*,\s*(true|false)\s*\)\s*\)\s*;', child)
    if not default or (class_name != "ExplosiveBlock" and "createBlockStateDefinition(" in child):
        raise UnsupportedBlockState("Unsupported explosive ore state override")
    return BlockStatePort(
        "minecraft:stone", {},
        {"state_properties": {flag[2]: {"type": "boolean"}}, "default_state": {flag[2]: default[1]}},
        "Java arms this cell from onBlockExploded in the block loop. The pinned Horizon callback always removes "
        "its cell, so keeping the fuse requires taking the cell out of the detonation list before that loop. "
        "Mixed explosions therefore cannot preserve Java's relative callback and random-draw order.",
    )


def naquadria_state_port(java_blocks):
    source = (java_blocks / "NaquadriaOreBlock.java").read_text(encoding="utf-8-sig")
    parent = (java_blocks / "ExplosiveBlock.java").read_text(encoding="utf-8-sig")
    bounds = re.search(
        r'\b(\w+)\s*=\s*IntegerProperty\.create\s*\(\s*"(\w+)"\s*,\s*(\w+)\s*,\s*(\w+)\s*\)',
        source,
    )
    flag = re.search(r'\b(\w+)\s*=\s*BooleanProperty\.create\s*\(\s*"(\w+)"\s*\)', parent)
    if not bounds or not flag:
        raise UnsupportedBlockState("Naquadria state properties changed in Java")
    number_constant, number_name, lower, upper = bounds.groups()
    flag_constant, flag_name = flag.groups()
    constants = {name: int(value) for name, value in re.findall(r"\bstatic final int (\w+)\s*=\s*(\d+)\s*;", source)}
    default_state = re.search(r"registerDefaultState\(([^;]+)\);", source)
    values = dict(re.findall(r"\.setValue\(\s*(\w+)\s*,\s*(\w+)\s*\)", default_state[1])) if default_state else {}
    minimum, maximum = constants.get(lower), constants.get(upper)
    initial = constants.get(values.get(number_constant))
    if (
        minimum is None or maximum is None or initial is None or not minimum <= initial <= maximum
        or values.get(flag_constant) not in {"false", "true"}
    ):
        raise UnsupportedBlockState("Naquadria state bounds or defaults changed in Java")
    stages = [str(value) for value in range(minimum, maximum + 1)]
    return BlockStatePort(
        "minecraft:stone", {number_name: set(stages)},
        {
            "state_properties": {
                number_name: {"type": "enum", "values": stages},
                flag_name: {"type": "boolean"},
            },
            "default_state": {number_name: str(initial), flag_name: values[flag_constant]},
        },
        "",
    )


def pillar_lamp_state_port(name, initializer, java_blocks):
    source = (java_blocks / f"{name}.java").read_text(encoding="utf-8-sig")
    light = re.search(r",\s*(\d+)\s*\)\s*\)\s*$", initializer)
    light_rule = re.search(
        rf"\.lightLevel\(\s*state\s*->\s*state\.getValue\({name}\.LIT\)\s*\?\s*lightLevel\s*:\s*(\d+)\s*\)",
        source,
    )
    if not light or not light_rule or max(int(light[1]), int(light_rule[1])) > 15:
        raise UnsupportedBlockState("pillar lamp state light changed in Java")
    if not re.search(r"\.setValue\(AXIS,\s*context\.getClickedFace\(\)\.getAxis\(\)\)", source):
        raise UnsupportedBlockState("pillar lamp placement axis changed in Java")
    if not matches_redstone_lamp(source):
        raise ValueError(f"{name} redstone behavior changed and no longer matches Horizon's redstone lamp")
    return BlockStatePort(
        "minecraft:redstone_lamp", {"axis": {"x", "y", "z"}, "lit": {"true", "false"}},
        {
            "state_properties": {"axis": {"type": "enum", "values": ["x", "y", "z"]}},
            "default_state": {"axis": "y", "lit": "false"},
            "state_light": {"property": "lit", "values": {"false": int(light_rule[1]), "true": int(light[1])}},
        },
        "",
    )


def matches_redstone_lamp(source):
    # Shared by both original Java subclasses and Horizon's pinned RedstoneLamp template.
    # Refuse a changed method rather than silently retaining the old redstone timing.
    source = re.sub(r"/\*.*?\*/|//[^\r\n]*", "", source, flags=re.S)
    source = re.sub(r"\s+", "", source)
    return all(
        re.search(rf"{method}\([^)]*\)\{{{re.escape(body)}\}}", source) is not None
        for method, body in {
            "getStateForPlacement": (
                "returnthis.defaultBlockState().setValue(AXIS,context.getClickedFace().getAxis())"
                ".setValue(LIT,Boolean.valueOf(context.getLevel().hasNeighborSignal(context.getClickedPos())));"
            ),
            "neighborChanged": (
                "if(!level.isClientSide()){booleanflag=state.getValue(LIT);if(flag!=level.hasNeighborSignal(pos))"
                "{if(flag)level.scheduleTick(pos,this,4);elselevel.setBlock(pos,state.cycle(LIT),2);}}"
            ),
            "tick": "if(state.getValue(LIT)&&!level.hasNeighborSignal(pos))level.setBlock(pos,state.cycle(LIT),2);",
        }.items()
    )


def fire_pit_state_port(initializer, java_blocks):
    source = (java_blocks / "FirePitBlock.java").read_text(encoding="utf-8-sig")
    flag = re.search(r'\b(\w+)\s*=\s*BooleanProperty\.create\(\s*"(\w+)"\s*\)', source)
    light = re.search(r",\s*(\d+)\s*,\s*ParticleTypes\.\w+\s*\)\s*\)\s*$", initializer)
    if not flag or not light:
        raise UnsupportedBlockState("Fire pit state or light changed in Java")
    light_rule = re.search(
        rf"\.lightLevel\(\s*\(state\)\s*->\s*state\.getValue\(FirePitBlock\.{flag[1]}\)"
        r"\s*\?\s*lightLevel\s*:\s*(\d+)\s*\)", source,
    )
    default = re.search(rf"return this\.defaultBlockState\(\)\.setValue\({flag[1]},\s*(true|false)\)", source)
    boxes = {
        key: [float(value.strip().rstrip("Dd")) / 16 for value in args.split(",")]
        for key, args in re.findall(r"\b(\w+)\s*=\s*Block\.box\(([^)]+)\)", source)
    }
    combined = re.search(r"\bFIRE_PIT\s*=\s*Shapes\.or\(([^)]+)\)", source)
    if not light_rule or not default or not combined or max(int(light[1]), int(light_rule[1])) > 15:
        raise UnsupportedBlockState("Fire pit shape, placement or emission changed in Java")
    parts = [name.strip() for name in combined[1].split(",")]
    if any(name not in boxes or len(boxes[name]) != 6 for name in parts):
        raise UnsupportedBlockState("Fire pit collision boxes changed in Java")
    shape = [boxes[name] for name in parts]
    return BlockStatePort(
        "minecraft:stone", {flag[2]: {"true", "false"}},
        {
            "state_properties": {flag[2]: {"type": "boolean"}},
            "default_state": {flag[2]: default[1]},
            "state_light": {"property": flag[2], "values": {"false": int(light_rule[1]), "true": int(light[1])}},
            "shapes": {"properties": [flag[2]], "values": {"true": shape, "false": shape}},
        },
        "Fire pit particles use the client animate-tick resource-pack emitters. Pinned WorldgenHost has no centered sturdy-face support test for Java canSurvive during world generation.",
    )


def stage_pillar_lamp_items(stage, identifiers):
    path = stage / "src/pillar_lamps_generated.rs"
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = "".join(f"    {json.dumps(identifier)},\n" for identifier in sorted(identifiers))
    path.write_text(
        "// Generated from the Java pillar lamp registrations by stage-data.py.\n"
        f"pub(super) const ITEMS: &[&str] = &[\n{entries}];\n",
        encoding="utf-8",
    )
