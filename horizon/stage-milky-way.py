"""Bake the original idle Milky Way ring and its upright block layout for Horizon."""

import argparse
import json
import math
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

from stage_gate_frames import native_frames
from stage_gate_placement import generate as gate_placement_policy
from stage_render_light import from_java_light
from stage_assets import stage_sounds
from stage_gate_recovery import generate as stage_recovery
from stage_gate_obstruction import stage_obstruction
from stage_mesh import arguments, bake, bake_sprite, body, expression, methods, source


GATE = "milky_way_stargate"
RING = "milky_way_ring"
FACING = ("north", "east", "south", "west")


def quads(text, values, angle, lift=0):
    for call in re.findall(r"SGJourneyModel\.createQuad\(([^;]+)\);", text):
        args = list(arguments(call))
        if len(args) != 27:
            raise ValueError(f"Unexpected createQuad overload: {len(args)} arguments")
        yield face(args[7:], values, angle, lift)


def face(coordinates, values, angle, lift=0, depth_offset=0):
    cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    coordinates = [expression(arg, values) for arg in coordinates]
    corners, uv = [], []
    for index in range(0, len(coordinates), 5):
        x, y, z, u, v = coordinates[index:index + 5]
        y += lift
        corners.append((x * cosine - y * sine, x * sine + y * cosine, z + depth_offset))
        uv.extend((u, v))
    return corners, tuple(uv)


def rotating_quads(method, constants):
    loops = re.finditer(r"for\(int j = 0; j < ([^;]+); j\+\+\)\s*{", method)
    for loop in loops:
        section, _ = body(method, loop.end() - 1)
        angle_source = re.search(r"Axis\.ZP\.rotationDegrees\(([^)]+)\)", section)[1]
        count = int(expression(loop[1], constants))
        for step in range(count):
            values = {**constants, "j": step}
            yield from quads(section, values, expression(angle_source, values))


def closed_chevrons(text, values, lift):
    names = (
        "renderChevronLightFront", "renderChevronLightCenter", "renderChevronLightBack",
        "renderCenterOuterChevron", "renderLeftOuterChevron", "renderRightOuterChevron",
        "renderBackCenterOuterChevron",
    )
    pieces = []
    for name in names:
        for method in methods(text, name):
            # The idle gate does not raise or open any chevrons. The guarded
            # extra faces and their offsets therefore have no effect.
            while condition := re.search(r"if\s*\((is(?:FrontRaised|BackRaised|Raised|Open))\)\s*{", method):
                _, end = body(method, condition.end() - 1)
                method = method[:condition.start()] + method[end:]
            if re.search(r"\b(?:if|for)\s*\(|\belse\b", method):
                raise ValueError(f"Unsupported control flow in idle chevron {name}")
            pieces.append(method)
    for piece in pieces:
        yield from quads(piece, {**values, "yOffset": 0}, 0, lift)


def chevron_mesh(model, values, lift, *, raised, back, lowered, movie):
    def visit(name, params):
        candidates=re.finditer(r"static void "+name+r"\(([^)]+)\)\s*\{",model)
        for signature in candidates:
            formals=[arg.split()[-1] for arg in signature[1].split(",")][4:]
            if len(formals)!=len(params):continue
            selected,_=body(model,signature.end()-1)
            data=dict(values,**dict(zip(formals,params)))
            for var,flag,yes,no in re.findall(r"float (\w+) = (\w+) \? ([^:]+) : ([^;]+);",selected):
                data[var]=expression(yes if data[flag] else no,data)
            while test:=re.search(r"if\((\w+)\)\s*\{",selected):
                inside,end=body(selected,test.end()-1)
                selected=selected[:test.start()]+(inside if data[test[1]] else "")+selected[end:]
            if re.search(r"\b(?:if|else|for)\b",selected):raise ValueError(f"Changed open chevron branch in {name}")
            yield from quads(selected,data,0,lift)
            for child,argv in re.findall(r"\b(render\w+)\(([^;]+)\);",selected):
                yield from visit(child,[data[x.strip()] for x in argv.split(",")[4:]])
            return
        raise ValueError(f"Missing open chevron overload {name}")
    yield from visit("renderChevronLight",[raised,back])
    if movie:
        yield from visit("renderMovieChevronFront",[])
    else:
        yield from visit("renderOuterChevronFront",[lowered])
    yield from visit("renderOuterChevronBack",[])


def open_chevron_mesh(model, values, lift, variant):
    return chevron_mesh(model,values,lift,raised=True,back=variant["stargate_model"]["raise_back_chevrons"],lowered=True,movie=False)

def original_parts(java):
    text = source(java / "common/blockstates/StargatePart.java")
    coordinates = {name: (label, int(x), int(y)) for name, label, x, y in re.findall(
        r'([A-Z0-9_]+)\("([a-z0-9_]+)",\s*(-?\d+),\s*(-?\d+)\)', text)}
    method = re.search(r"getParts\(boolean smaller, boolean shielded\)\s*{", text)
    layout, _ = body(text, method.end() - 1)
    reduced = re.search(r"if\(smaller\)\s*{[^}]+}\s*else\s*{([^}]+)}", layout)
    layout = layout[:reduced.start()] + reduced[1] + layout[reduced.end():]
    names = re.findall(r"parts\.add\((?:shielded\s*\?\s*\w+\s*:\s*)?(\w+)\);", layout)
    parts = [coordinates[name] for name in names]
    if not parts or parts[0] != ("base", 0, 0) or len({(x, y) for _, x, y in parts}) != len(parts):
        raise ValueError("Invalid original gate layout")
    return parts


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def collision_shapes(java, parts, width):
    from stage_internal_gate_blocks import families, geometry
    block = java/"common/blocks/stargate"
    ring = source(block/"AbstractStargateRingBlock.java")
    args = re.search(r"super\(properties, ([\d.]+)D, ([\d.]+)D\)", source(block/"MilkyWayStargateRingBlock.java"))
    profiles = geometry(source(java/"common/misc/VoxelShapeProvider.java"), *map(float,args.groups()))
    choices = families(ring,{})
    orientations = re.findall(r'\w+\("(\w+)", (\d+),',source(java/"common/blockstates/Orientation.java"))
    order = ["south","west","north","east"]
    bases, slices = {}, {}
    for orientation, index in orientations:
        for facing in order:
            def shape(group):
                variants = profiles[group][int(index)]
                return variants[order.index(facing)%len(variants)]
            key = f"{facing},{orientation}"
            bases[key] = shape("FULL")
            for label,_,_ in parts[1:]:
                slices[key+","+label] = shape(choices.get(label.upper(),choices["default"]))
    return bases, slices


def definitions(stage, parts, base_shapes, ring_shapes, water_default):
    path = stage / "data/sgjourney/horizon/block"
    gate = json.loads((path / f"{GATE}.json").read_text(encoding="utf-8"))
    common = {
        "state_properties": {"facing": {"type": "enum", "values": FACING}, "orientation": {"type":"enum","values":["regular","upward","downward"]}},
        "properties": {
            **gate["properties"], "push_reaction": "IMMOVEABLE", "occludes": False,
        },
    }
    gate.update(common)
    gate["properties"] = {**common["properties"], "render_shape": "ENTITYBLOCK_ANIMATED"}
    gate["state_properties"] = {
        **common["state_properties"], "assembled": {"type": "boolean"}, "connected": {"type": "boolean"},
    }
    gate["state_properties"]["waterlogged"]={"type":"boolean"}
    gate["shapes"] = {"properties": ["facing","orientation"], "values": base_shapes}
    gate["default_state"] = {"assembled": "false", "connected": "false", "facing": "north", "orientation": "regular"}
    gate["default_state"]["waterlogged"]=water_default
    write_json(path / f"{GATE}.json", gate)
    ring = {
        **common, "template": "minecraft:stone", "item": False,
        "properties": {**common["properties"], "render_shape": "INVISIBLE"},
    }
    ring["state_properties"] = {
        **common["state_properties"],
        "stargate_part": {"type": "enum", "values": [part[0] for part in parts[1:]]},
    }
    ring["state_properties"]["waterlogged"]={"type":"boolean"}
    ring["default_state"]={"waterlogged":water_default}
    ring["shapes"] = {"properties": ["facing","orientation","stargate_part"], "values": ring_shapes}
    write_json(path / f"{RING}.json", ring)
    write_json(stage / f"data/sgjourney/loot_table/blocks/{GATE}.json", {
        "type": "minecraft:block", "pools": [{"rolls": 1, "entries": [
            {"type": "minecraft:item", "name": f"sgjourney:{GATE}"}
        ]}],
    })
    write_json(stage / f"data/sgjourney/loot_table/blocks/{RING}.json", {
        "type": "minecraft:block", "pools": [],
    })


def symbol_textures(assets):
    symbols = assets / "sgjourney"
    default_set = json.loads((symbols / "symbols/galaxy_milky_way.json").read_text(encoding="utf-8"))
    origin = json.loads((symbols / "point_of_origin/tauri.json").read_text(encoding="utf-8"))
    return [origin["texture"], *default_set["textures"]]


def dialling_data(java, assets, variant, output, stage):
    button = source(java / "client/widgets/dhd/MilkyWayDHDSymbolButton.java")
    canon = re.search(r"CANON_SYMBOLS\s*=\s*\{([^}]+)\}", button)[1]
    symbols = sorted(map(int, canon.split(",")))  # Java's default is the numbered layout.
    textures = symbol_textures(assets)
    if symbols != list(range(len(symbols))) or len(textures) < len(symbols):
        raise ValueError("Incomplete Milky Way DHD symbols")

    pack = stage / "assets/sgjourney"
    for index in symbols:
        model = f"dhd/glyph_{index}"
        texture_id = textures[index].split(":", 1)[1]
        relative = Path("textures") / (texture_id + ".png")
        texture = pack / relative
        texture.parent.mkdir(parents=True, exist_ok=True)
        texture.write_bytes((assets / relative).read_bytes())
        write_json(pack / f"models/item/{model}.json", {
            "parent": "minecraft:item/generated", "textures": {"layer0": textures[index]},
        })
        write_json(pack / f"items/{model}.json", {
            "model": {"type": "minecraft:model", "model": f"sgjourney:item/{model}"},
        })

    dhd = source(java / "common/block_entities/dhd/AbstractDHDEntity.java")
    stargate_entity = source(java / "common/block_entities/stargate/AbstractStargateEntity.java")
    block_list = source(java / "common/data/BlockEntityList.java")
    address = source(java / "common/sgjourney/Address.java")
    wormhole = source(java / "client/models/block_entity/WormholeModel.java")
    radius = re.search(r"outerCircle\s*=\s*coordinates\(DEFAULT_SIDES,\s*([\d.]+)F", wormhole)[1]

    view = variant["wormhole"]["event_horizon"]["front"]
    with Image.open(assets / view["texture"].split(":", 1)[1]) as atlas:
        width, height = atlas.width // view["columns"], atlas.height // view["rows"]
        frame = atlas.crop((0, 0, width, height)).convert("RGBA")
        circle = Image.new("L", frame.size)
        ImageDraw.Draw(circle).ellipse((0, 0, width - 1, height - 1), fill=255)
        frame.putalpha(ImageChops.multiply(frame.getchannel("A"), circle))
        frame.save(output / "event_horizon.png")

    return {
        "DHD_SYMBOL_COUNT": ("usize", len(symbols)),
        "DHD_LINK_DISTANCE": ("i32", int(re.search(r"DEFAULT_CONNECTION_DISTANCE\s*=\s*(\d+)", dhd)[1])),
        "GATE_ADDRESS_LENGTH": ("usize", int(re.search(r"randomAddress\((\d+),\s*Address\.ADDRESS_GENERATION_SYMBOLS", block_list)[1])),
        "GATE_ADDRESS_LIMIT": ("u64", int(re.search(r"ADDRESS_GENERATION_SYMBOLS\s*=\s*(\d+)", address)[1])),
        "GATE_ADDRESS_TAG": ("&str", json.dumps(re.search(r'\bID_9_CHEVRON_ADDRESS\s*=\s*"([a-z0-9_]+)"', stargate_entity)[1])),
        "GATE_ENCODED_TAG": ("&str", json.dumps(re.search(r'\bADDRESS\s*=\s*"([a-z0-9_]+)"', stargate_entity)[1])),
        "GATE_TIMES_OPENED_TAG": ("&str", json.dumps(re.search(r'\bTIMES_OPENED\s*=\s*"([a-z0-9_]+)"', stargate_entity)[1])),
        "WORMHOLE_RADIUS": ("f32", float(radius)),
    }


def travel_data(java):
    from stage_wormhole_travelers import travel_options

    rules = source(java / "common/sgjourney/WormholeRules.java")
    radius = float(re.search(r"INNER_RADIUS\s*=\s*([\d.]+);", rules)[1])
    (_, mode, _), _ = travel_options(java / "common")
    return radius, mode


def gate_chunk_policy(java):
    gate = source(java / "common/block_entities/stargate/AbstractStargateEntity.java")
    config = source(java / "common/config/CommonStargateConfig.java")
    field = re.search(r"FORCE_LOAD_CHUNK\s*=\s*CommonStargateConfig\.(\w+)\.get\(\)", gate)
    if not field:
        raise ValueError("Unrecognized Java gate chunk-loading configuration")
    body = next(methods(gate, "setConnected"), "")
    if not re.search(r"if\(FORCE_LOAD_CHUNK\)\s*\{\s*if\(connectionState != StargateConnection\.State\.IDLE\)", body):
        raise ValueError("Unrecognized Java gate chunk-loading lifecycle")
    calls = re.findall(r"setChunkForced\(SectionPos\.blockToSectionCoord\(this\.getBlockPos\(\)\.getX\(\)\),\s*SectionPos\.blockToSectionCoord\(this\.getBlockPos\(\)\.getZ\(\)\), (true|false)\)", body)
    setting = re.search(r'\.define\("server\.' + re.escape(field[1]) + r'",\s*(true|false)\)', config)
    if calls != ["true", "false"] or not setting:
        raise ValueError("Unsupported Java gate chunk-loading flags")
    return f"pub const FORCE_CONNECTED_CHUNKS: bool = {setting[1]};\n"


def animation_data(java, assets, variant, values, output):
    config = source(java / "common/config/CommonStargateConfig.java")
    info = source(java / "common/sgjourney/StargateInfo.java")
    order = source(java / "common/sgjourney/Dialing.java")
    connection = source(java / "common/sgjourney/StargateConnection.java")
    entities = java / "common/block_entities/stargate"
    milky_way = source(entities / "MilkyWayStargateEntity.java")
    rotating = source(entities / "RotatingStargateEntity.java")
    gate = source(entities / "AbstractStargateEntity.java")
    wormhole = source(java / "client/models/block_entity/WormholeModel.java")
    speed = re.search(r'"server.milky_way_chevron_lock_speed",\s*ChevronLockSpeed\.(\w+)', config)[1]
    multiplier = int(re.search(rf"\b{speed}\((\d+)\)", info)[1])
    wait = multiplier * int(re.search(r"return this.multiplier\s*\*\s*(\d+);", info)[1])
    rotation = int(re.search(r"MAX_ROTATION\s*=\s*(\d+)", milky_way)[1])
    step = int(re.search(r"rotationStep\(\)\s*\{\s*return (\d+);", rotating)[1])
    duration = int(re.search(r"KAWOOSH_DURATION\s*=\s*(\d+)", connection)[1])
    amplitude = float(re.search(r"return ([\d.]+)\s*\*\s*Math.sin\(Math.PI", gate)[1])
    sides = int(re.search(r"DEFAULT_SIDES\s*=\s*(\d+);", wormhole)[1])
    default_radius = float(re.search(r"DEFAULT_RADIUS\s*=\s*([\d.]+)F", wormhole)[1])
    width = expression(re.search(r"float baseWidth\s*=\s*([^;]+);", wormhole)[1], {})
    bulge = float(re.search(r"r \*= \(1F \+ ([\d.]+)F", wormhole)[1])
    depth = float(re.search(r"\(float\) \(([\d.]+) \* AbstractStargateEntity.kawooshFunction", wormhole)[1])
    model = source(java / "client/models/block_entity/AbstractStargateModel.java")
    gate_light = int(re.search(r"MAX_LIGHT\s*=\s*(\d+);", model)[1])
    light = int(re.search(r"MAX_LIGHT\s*=\s*(\d+);", wormhole)[1])
    rings = []
    for index, (radius, offset) in enumerate(re.findall(
        r"= coordinates\(DEFAULT_SIDES,\s*([\d.]+)F,\s*(-?[\d.]+),\s*-?\d+\);", wormhole,
    )):
        # SGJourneyModel.circumcircleRadius for each ring's original chord.
        radius = float(radius) / default_radius * width / (2 * math.sin(math.pi / sides))
        rings.append((radius, math.radians(float(offset)), bulge * math.sin(index / 3) ** 4,
                      depth * math.sin(index / 4) ** 2))
    if len(rings) < 2 or rings[-1][0] != 0:
        raise ValueError("Incomplete Java kawoosh profile")

    from stage_kawoosh_sheets import opening_sheets
    opening, frame_count = opening_sheets(java, assets, variant["wormhole"], output, "entity/stargate/milky_way/baked", texture_frames)

    orders = []
    for count in (7, 8, 9):
        numbers = re.search(rf"DIALED_{count}_CHEVRON_CONFIGURATION\s*=\s*[^{{]+\{{([^}}]+)\}}", order)[1]
        indices = list(map(int, numbers.split(",")))[:count - 1] + [0]
        if len(indices) != count or len(set(indices)) != count:
            raise ValueError(f"Invalid {count}-chevron arrangement")
        orders.append("&[" + ", ".join(map(str, indices)) + "]")
    profile = ",\n".join("    [" + ", ".join(f"{n:.7f}" for n in ring) + "]" for ring in rings)
    code = (
        f"pub const CHEVRON_COUNT: usize = {int(values['NUMBER_OF_CHEVRONS'])};\n"
        f"pub const CHEVRON_ANGLE: f32 = {float(values['CHEVRON_ANGLE'])};\n"
        f"pub const CHEVRON_WAIT: i64 = {wait};\n"
        f"pub const CHEVRON_ORDERS: [&[usize]; 3] = [{', '.join(orders)}];\n"
        f"pub const RING_ROTATION_UNITS: i64 = {rotation};\n"
        f"pub const RING_STEP: i64 = {step};\n"
        f"pub const KAWOOSH_DURATION: i64 = {duration};\n"
        f"pub const KAWOOSH_AMPLITUDE: f32 = {amplitude};\n"
        f"pub const KAWOOSH_SIDES: usize = {sides};\n"
        f"pub const KAWOOSH_RINGS: &[[f32; 4]] = &[\n{profile},\n];\n"
        f"{opening}\n"
        f"pub const FULL_LIGHT: u32 = {from_java_light(gate_light)};\n"
        f"pub const WORMHOLE_LIGHT: u32 = {from_java_light(light)};\n"
    )
    return code, {"chevron_wait": wait, "kawoosh_ticks": duration, "kawoosh_frames": frame_count}


def texture_frames(assets, texture):
    sheet = texture.get("front", texture)
    columns, rows = sheet["columns"], sheet["rows"]
    with Image.open(assets / sheet["texture"].split(":", 1)[1]) as atlas:
        w, h = atlas.width // columns, atlas.height // rows
        frames = []
        for index in range(sheet["frames"]):
            # ResourcepackModel.WormholeTexture walks down a column before advancing right.
            x, y = (index // rows) % columns * w, index % rows * h
            frames.append(atlas.crop((x, y, x + w, y + h)).convert("RGBA"))
    rate = sheet.get("framerate", {"ticks": 1, "frames": 1})
    return frames, rate["frames"] / rate["ticks"]


def disconnect_data(java, assets, variant, output):
    wormhole = variant["wormhole"]
    from stage_portal_stability import closing_frames
    from stage_disconnect_timing import timeline
    timing = timeline(java, wormhole["disconnect_ticks"])
    code = []
    for side, prefix, const in (("front", "disconnect", "DISCONNECT_FRAMES"), ("back", "disconnect_back", "DISCONNECT_BACK")):
        frames, original_count = closing_frames(java,assets, wormhole, side, texture_frames, timing)
        names = []
        for tick, frame in enumerate(frames):
            name = f"{prefix}_{tick}"
            frame.save(output / f"{name}.png")
            names.append(f'"sgjourney:entity/stargate/milky_way/baked/{name}"')
        code.append(f"pub const {const}: &[&str] = &[{', '.join(names)}];")
        if side == "front":
            report = {"ticks": len(frames), "original_frames": original_count}
    report["horizon_stop_tick"] = timing[0]
    return "\n".join(code)+"\n", report


def sound_data(java, assets, variant, stage):
    rotation = variant["rotation_sounds"]
    sound_init = source(java / "common/init/SoundInit.java")
    enter = re.search(r'WORMHOLE_ENTER\s*=\s*registerSoundEvent\("([^"]+)"\)', sound_init)[1]
    events = {
        "RING_START_SOUND": rotation["rotation_startup_sound"],
        "RING_LOOP_SOUND": rotation["rotation_sound"],
        "RING_STOP_SOUND": rotation["rotation_stop_sound"],
        "CHEVRON_LOCK_SOUND": variant["chevron_engaged_sounds"]["default"],
        "CHEVRON_INCOMING_SOUND": variant["chevron_incoming_sounds"]["default"],
        "WORMHOLE_OPEN_SOUND": variant["wormhole_sounds"]["open"],
        "WORMHOLE_IDLE_SOUND": variant["wormhole_sounds"]["idle"],
        "WORMHOLE_CLOSE_SOUND": variant["wormhole_sounds"]["close"],
        "WORMHOLE_ENTER_SOUND": f"sgjourney:{enter}",
    }
    clip_count = stage_sounds(assets, stage / "assets/sgjourney", events.values())

    sounds = java / "client/sound"
    access = source(sounds / "SoundAccess.java")
    gate = source(java / "common/block_entities/stargate/AbstractStargateEntity.java")
    lead = int(re.search(r"\bopenSoundLead\s*=\s*(\d+);", gate)[1])
    ring = source(sounds / "sounds/RotatingStargateRingSound.java")
    startup = source(sounds / "sounds/RotatingStargateRingStartupSound.java")
    idle = source(sounds / "sounds/WormholeIdleSound.java")
    ring_volume = float(re.search(r"VOLUME_MAX\s*=\s*([\d.]+)F", ring)[1])
    startup_volume = float(re.search(r"VOLUME_MAX\s*=\s*([\d.]+)F", startup)[1])
    fade_step = float(re.search(r"this.volume \+=\s*([\d.]+)F", ring)[1])
    idle_volume = float(re.search(r"VOLUME_MAX\s*=\s*([\d.]+)F", idle)[1])
    idle_step = float(re.search(r"this.volume \+=\s*([\d.]+)F", idle)[1])
    wormhole = source(java / "common/sgjourney/Wormhole.java")
    enter_volume, enter_pitch = map(float, re.search(
        r"WORMHOLE_ENTER\.get\(\),\s*SoundSource\.BLOCKS,\s*([\d.]+)F,\s*([\d.]+)F",
        wormhole,
    ).groups())
    volumes = {
        "RING_START_VOLUME": startup_volume,
        "RING_LOOP_VOLUME": ring_volume,
        "RING_STOP_VOLUME": float(re.search(r"getRotationStopSound\(stargate\),\s*([\d.]+)F", access)[1]),
        "CHEVRON_VOLUME": float(re.search(r"case ENGAGE, CLOSE.*?getChevronEngageSound\(stargate, chevron\),\s*([\d.]+)F", access, re.S)[1]),
        "CHEVRON_INCOMING_VOLUME": float(re.search(r"case INCOMING.*?getChevronIncomingSound\(stargate, chevron\),\s*([\d.]+)F", access, re.S)[1]),
        "WORMHOLE_OPEN_VOLUME": float(re.search(r"getWormholeOpenSound\(stargate, incoming\),\s*([\d.]+)F", access)[1]),
        "WORMHOLE_IDLE_VOLUME": idle_volume,
        "WORMHOLE_CLOSE_VOLUME": float(re.search(r"getWormholeCloseSound\(stargate, incoming\),\s*([\d.]+)F", access)[1]),
        "WORMHOLE_ENTER_VOLUME": enter_volume,
    }
    fade_ticks = round(ring_volume / fade_step)
    code = "".join(f"pub const {key}: &str = {json.dumps(value)};\n" for key, value in events.items())
    code += "".join(f"pub const {key}: f32 = {value};\n" for key, value in volumes.items())
    code += f"pub const WORMHOLE_ENTER_PITCH: f32 = {enter_pitch};\n"
    code += f"pub const WORMHOLE_SOUND_LEAD: i64 = {lead};\npub const RING_FADE_TICKS: u32 = {fade_ticks};\n"
    idle_fade = round(idle_volume / idle_step)
    code += f"pub const WORMHOLE_IDLE_FADE_TICKS: u32 = {idle_fade};\n"
    return code, {"events": sorted(set(events.values())), "clips": clip_count, "opening_lead": lead,
                  "idle_fade_ticks": idle_fade}


def recovery_faces(groups, center_y):
    # A failed partial placement has only its base cell. Reuse complete original
    # quads inside that cell so adjacent, unoccupied cells stay visually clear.
    faces = [face for name in ("SHELL_FACES", "RING_FACES") for face in groups[name]
             if all(-0.5 <= x <= 0.5 and 0 <= y + center_y <= 1 and -0.5 <= z <= 0.5
                    for x, y, z in face[1])]
    if not faces:
        raise ValueError("No original Milky Way model quads inside its recovery base")
    return faces


def rust_data(path, parts, groups, center_y, dialling, travel, animation, sounds):
    faces = [face for group in groups.values() for face in group]
    radial = max(math.hypot(x, y) for _, corners, _ in faces for x, y, _ in corners)
    lower, upper = center_y - radial, center_y + radial
    side = math.ceil(radial + 0.5)
    bounds = [-side, math.floor(lower), -side, side, math.ceil(upper), side]
    with path.open("w", encoding="utf-8", newline="\n") as output:
        output.write("// Generated from Stargate Journey's Java ring renderer and assets.\n")
        output.write(f"pub const CENTER_Y: f32 = {center_y:.7f};\n")
        for name, (kind, value) in dialling.items():
            output.write(f"pub const {name}: {kind} = {value};\n")
        output.write(travel)
        output.write(animation)
        output.write(sounds)
        output.write("pub const BOUNDS: [f32; 6] = [" + ", ".join(f"{n}.0" for n in bounds) + "];\n")
        output.write("pub const PARTS: &[(&str, i32, i32)] = &[\n")
        for name, x, y in parts:
            output.write(f'    ("{name}", {x}, {y}),\n')
        output.write("];\n")
        output.write("pub type Face = (&'static str, [[f32; 3]; 4], u32);\n")
        for name, faces in {**groups, "RECOVERY_BASE_FACES": recovery_faces(groups, center_y)}.items():
            output.write(f"pub const {name}: &[Face] = &[\n")
            for sprite, corners, tint in faces:
                positions = ", ".join("[" + ", ".join(f"{v:.7f}" for v in point) + "]" for point in corners)
                output.write(f'    ("sgjourney:entity/stargate/milky_way/baked/{sprite}", [{positions}], 0x{tint:06X}),\n')
            output.write("];\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    main_source = Path(__file__).resolve().parent.parent / "src/main"
    java = main_source / "java/net/povstalec/sgjourney"
    from stage_wormhole_travelers import stage as stage_travelers
    stage_travelers(java,args.stage/"src/wormhole_travelers_generated.rs")
    (args.stage/"src/gate_frames_generated.rs").write_text(native_frames(java),encoding="utf-8")
    recovery_fields = stage_recovery(java, args.stage / "src/gate_recovery_generated.rs")
    stage_obstruction(java, args.stage / "src/gate_obstruction_generated.rs")
    assets = main_source / "resources/assets/sgjourney"
    models = java / "client/models/block_entity"
    abstract = source(models / "AbstractStargateModel.java")
    generic = source(models / "GenericStargateModel.java")
    milky_way = source(models / "MilkyWayStargateModel.java")
    chevrons = source(models / "GenericChevronModel.java")
    values = {
        "numberOfSymbols": int(re.search(r"super\(\(short\)\s*(\d+)\)", milky_way)[1]),
        "rotation": 0,
    }
    for text in (abstract, generic, chevrons):
        for name, value in re.findall(r"static final (?:int|float) (\w+)\s*=\s*([^;]+);", text):
            values[name] = expression(value, values)
    for name, value in re.findall(r"this\.(symbolAngle|stargateSymbolRing\w+)\s*=\s*([^;]+);", generic):
        values[name] = expression(value, values)
    lift = expression(re.search(r"stack\.translate\(0,\s*([^,]+),\s*0\)", generic)[1], values)
    shell = list(rotating_quads(next(methods(generic, "renderOuterRing")), values))
    ring = list(rotating_quads(next(methods(generic, "renderSymbolRing")), values))
    chevron = list(closed_chevrons(chevrons, values, lift))
    if not chevron or len(shell) + len(ring) < 250:
        raise ValueError("Incomplete Java Milky Way mesh")
    from stage_gate_defaults import stock,wormhole
    original=stock(java,assets,"MilkyWay")
    variant={**original,"wormhole":wormhole(java,original)}
    target = args.stage / "assets/sgjourney/textures/entity/stargate/milky_way/baked"
    def gate_mesh_for(variant,target):
        atlas = assets / variant["texture"].split(":", 1)[1]
        lit_atlas = assets / variant["engaged_texture"].split(":", 1)[1]
        with Image.open(atlas) as image, Image.open(lit_atlas) as engaged:
            base = image.convert("RGBA")
            lit = Image.alpha_composite(base, engaged.convert("RGBA"))
            return {
                "SHELL_FACES": bake(base, shell, target, "shell"),
                "RING_FACES": bake(base, ring, target, "ring"),
                "CHEVRON_FACES": bake(base, chevron, target, "chevron"),
                "LIT_CHEVRON_FACES": bake(lit, chevron, target, "lit_chevron"),
                "OPEN_CHEVRON_FACES": bake(lit,open_chevron_mesh(chevrons,values,lift,variant),target,"open_chevron"),
            }
    groups=gate_mesh_for(variant,target)
    other=gate_mesh_for(stock(java,assets,"MilkyWay",opposite=True),target/"rear")
    from stage_milky_variants import stage as stage_milky_variants
    variants_report=stage_milky_variants(java,assets,args.stage,target,original)
    face_count = len(groups["SHELL_FACES"]) + len(groups["RING_FACES"]) + int(values["NUMBER_OF_CHEVRONS"]) * len(chevron) + values["numberOfSymbols"]
    from stage_manual_dial import stage as stage_manual
    stage_manual(java,args.stage)
    parts = original_parts(java)
    block = source(java / "common/blocks/stargate/MilkyWayStargateBlock.java")
    width = float(re.search(r"super\(properties,\s*([\d.]+)D", block)[1])
    entity = source(java / "common/block_entities/stargate/AbstractStargateEntity.java")
    center_cell = int(re.search(r"centerPosition = mainBlockPos\.relative\(centerDirection,\s*(\d+)\)", entity)[1])
    center_offset = expression(re.search(r"VERTICAL_CENTER_STANDARD_HEIGHT\s*=\s*([^;]+);", entity)[1], {})
    from stage_gate_models import base_water_default
    definitions(args.stage, parts, *collision_shapes(java, parts, width),base_water_default(java))
    dialling = dialling_data(java, assets, variant, target, args.stage)
    radius, return_mode = travel_data(java)
    travel = gate_chunk_policy(java)
    travel += gate_placement_policy(java, assets, args.stage / "assets/sgjourney")
    animation, animation_report = animation_data(java, assets, variant, values, target)
    from stage_portal_stability import sheets
    animation += sheets(java,assets,variant,target,"entity/stargate/milky_way/baked",texture_frames)
    from stage_live_surface import registration,opposite
    registration(java,assets,args.stage)
    from stage_rear_cases import stage as stage_cases
    stage_cases(java,assets,args.stage)
    from stage_rear_cases import stock_idle_models
    ids=stock_idle_models(java,assets,args.stage,shell,ring,chevron,int(values["NUMBER_OF_CHEVRONS"]),values["CHEVRON_ANGLE"])
    animation+=f"pub const STOCK_IDLE:[&str;2]={json.dumps(ids)};\n"
    view_code,choice=opposite(java,assets,original,args.stage)
    animation+="\n".join(view_code)+f"\npub const OTHER_SURFACE:Option<&crate::milky_way::client_views::Surface>={choice};\n"
    from stage_movie_chevrons import face
    other["RECOVERY_BASE_FACES"]=recovery_faces(other,center_cell+center_offset)
    for name,rows in other.items():
        animation+=f"pub const REAR_{name}:&[Face]=&["+ ",".join(face("entity/stargate/milky_way/baked/rear",row) for row in rows)+"];\n"
    disconnect, disconnect_report = disconnect_data(java, assets, variant, target)
    sounds, sound_report = sound_data(java, assets, variant, args.stage)
    rust_data(args.stage / "src/milky_way_generated.rs", parts, groups, center_cell + center_offset,
              dialling, travel, animation + disconnect, sounds)
    if args.report:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        report["fallback_models"].pop(f"sgjourney:{GATE}", None)
        report["deferred_block_ids"] = [name for name in report["deferred_block_ids"] if name != RING]
        report["gate_client_renderer_options"]={
            "source":"ClientStargateConfig and ConfigScreenClientStargate; per-family defaultVariant() and getClientVariant(); ClientStargateVariant.getWormhole()",
            "settings":"Opening, stable, unstable and closing horizons; stock Milky Way, Pegasus and Andromeda rear chevrons; Movie primary opening and alternate side locking",
            "validation":"generated from Java configuration, descriptors and original atlases; in-game toggle appearance needs a client check"
        }
        report["milky_way_variants"]=variants_report
        report["milky_way_multiblock"] = {
            "recovery_fields": recovery_fields, "cells": len(parts), "mesh_faces": face_count, "baked_sprites": len(list(target.glob("*.png"))),
        }
        report["milky_way_dhd"] = {
            "symbols": dialling["DHD_SYMBOL_COUNT"][1],
            "link_distance": dialling["DHD_LINK_DISTANCE"][1],
        }
        report["milky_way_wormhole_travel"] = {"radius": radius, "return_mode": return_mode}
        report["milky_way_animation"] = animation_report
        report["milky_way_disconnect"] = disconnect_report
        report["milky_way_sounds"] = sound_report
        write_json(args.report, report)
    print(f"Milky Way: {len(parts)} original cells and {face_count} faces baked from Java.")


if __name__ == "__main__":
    main()
