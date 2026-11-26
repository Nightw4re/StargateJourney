"""Bake the original Java transport ring models and sound assets for Horizon."""

import argparse
import math
import re
from pathlib import Path

from PIL import Image

from stage_assets import read_json, stage_sounds, write_json
from stage_ring_history import generate as stage_history
from stage_ring_remote import generate as stage_remote
from stage_ring_panel import generate as stage_ring_panel
from stage_mesh import arguments, bake, body, expression, methods, source


def variants(java, renderer):
    main = source(java / "StargateJourney.java")
    entities = source(java / "common/init/BlockEntityInit.java")
    blocks = source(java / "common/init/BlockInit.java")
    bindings = re.findall(
        r"BlockEntityRenderers\.register\(BlockEntityInit\.(\w+)\.get\(\),\s*TransportRingsRenderer\.(\w+)::new\)",
        main,
    )
    if not bindings:
        raise ValueError("No transport ring renderers are registered in Java")
    for entity, variant in bindings:
        registration = re.search(
            rf'\b{entity}\s*=\s*BLOCK_ENTITIES\.register\("([\w/]+)",[^;]+BlockInit\.(\w+)\.get\(\)', entities,
        )
        renderer_class = re.search(rf"\bclass\s+{variant}\s+extends\s+TransportRingsRenderer[^{{]*{{", renderer)
        if registration is None or renderer_class is None:
            raise ValueError(f"Unsupported transport ring registration for {entity}")
        block = re.search(rf'\b{registration[2]}\s*=\s*registerTransporterBlock\("([\w/]+)"', blocks)
        texture = re.search(r'super\(StargateJourney\.sgjourneyLocation\("(textures/entity/[\w/]+\.png)"\)',
                            body(renderer, renderer_class.end() - 1)[0])
        if block is None or texture is None:
            raise ValueError(f"Unsupported transport ring block or texture for {entity}")
        yield block[1], registration[1], texture[1]


def mesh_constants(model, renderer):
    parameters = re.search(r"new TransportRingModel<>\(texture,\s*([^)]*)\)", renderer)
    if parameters is None:
        raise ValueError("Missing transport ring model parameters")
    values = dict(zip(("sides", "height", "outerRadius", "innerRadius"),
                      [expression(value, {}) for value in arguments(parameters[1])]))
    side_length = next(methods(model, "sideLength", "float"))
    formula = re.fullmatch(r"\s*return\s+\(float\)\s*\((.*)\);\s*", side_length, re.S)
    if formula is None:
        raise ValueError("Unsupported transport ring side length formula")

    def side(sides, radius):
        formula_text = formula[1].replace("Math.tan", "tan").replace("Math.PI", "pi")
        return expression(formula_text, {"sides": sides, "radius": radius, "pi": math.pi}, {"tan": math.tan})

    constructor = re.search(r"\bTransportRingModel\([^)]*\)\s*{", model)
    if constructor is None:
        raise ValueError("Missing transport ring model constructor")
    for statement in body(model, constructor.end() - 1)[0].split(";"):
        line = statement.strip()
        if not line or line == "this.texture = texture":
            continue
        assignment = re.fullmatch(r"(?:this\.|float\s+)(\w+)\s*=\s*(.*)", line, re.S)
        if assignment is None:
            raise ValueError(f"Unsupported Java transport ring model statement: {line}")
        values[assignment[1]] = expression(assignment[2], values, {"sideLength": side})
    return values


def model_faces(model, values):
    render = next(methods(model, "render"))
    loop = re.search(r"for\s*\(int i = 0; i < ([^;]+); i\+\+\)\s*{", render)
    if loop is None:
        raise ValueError("Missing transport ring model rotation loop")
    section = body(render, loop.end() - 1)[0]
    groups = re.findall(
        r"stack\.mulPose\(Axis\.YP\.rotationDegrees\(([^)]+)\)\);\s*"
        r"matrix4\s*=\s*stack\.last\(\)\.pose\(\);\s*(render\w+)\(ringTexture,", section,
    )
    if not groups or len(groups) != section.count("rotationDegrees("):
        raise ValueError("Unsupported transport ring render calls")
    for index in range(int(expression(loop[1], values))):
        for rotation, piece in groups:
            angle = math.radians(expression(rotation, {**values, "i": index}))
            cosine, sine = math.cos(angle), math.sin(angle)
            geometry = next(methods(model, piece))
            calls = re.findall(r"SGJourneyModel\.createQuad\(([^;]+)\);", geometry)
            if not calls or re.search(r"\b(?:if|for|while)\s*\(", geometry):
                raise ValueError(f"Unsupported Java transport ring faces in {piece}")
            for call in calls:
                args = list(arguments(call))
                if len(args) != 27:
                    raise ValueError(f"Unexpected Java transport ring quad with {len(args)} arguments")
                numbers = [expression(arg, values) for arg in args[7:]]
                corners, uv = [], []
                for start in range(0, len(numbers), 5):
                    x, y, z, u, v = numbers[start:start + 5]
                    corners.append((x * cosine + z * sine, y, z * cosine - x * sine))
                    uv.extend((u, v))
                yield corners, tuple(uv)


def renderer_settings(renderer, entity):
    render = next(methods(renderer, "render"))
    center = re.search(r"stack\.translate\(([^)]+)\)", render)[1]
    rings = re.search(r"for\(int i = 0; i < (\d+); i\+\+\)", next(methods(renderer, "TransportRingsRenderer", "public")))
    idle = re.search(r"if\(ringHeight == 0 && i != (\d+)\)", render)
    divisor = re.search(r"getRingHeight\(partialTick, i\) / ([\d.]+F)", render)
    if rings is None or idle is None or divisor is None or int(idle[1]) >= int(rings[1]):
        raise ValueError("Unsupported visible/idle transport ring selection")
    bounds = re.findall(r"new AABB\(([^;]+?)\)(?=\s*[:;])", renderer)
    height = re.search(r"\bMAX_TRANSPORT_HEIGHT = (\d+);", entity)[1]
    boxes = []
    for box in bounds:
        normalized = re.sub(r"pos\.get[XYZ]\(\)", "0", box).replace(
            "AbstractTransportRingsEntity.MAX_TRANSPORT_HEIGHT", height)
        boxes.append([expression(term, {}) for term in arguments(normalized)])
    if len(boxes) != 2 or any(len(box) != 6 for box in boxes):
        raise ValueError("Unsupported transport ring render bounds")
    return [expression(term, {}) for term in arguments(center)], int(rings[1]), int(idle[1]), expression(divisor[1], {}), boxes


def rust_float_array(values):
    return "[" + ", ".join(f"{value:.7f}" for value in values) + "]"


def travel_sound_rules(java, entity):
    access = source(java / "client/sound/SoundAccess.java")
    sound = source(java / "client/sound/sounds/TransportRingsTransportSound.java")
    registered = dict(re.findall(r'(\w+)\s*=\s*registerSoundEvent\("([\w/]+)"\)', source(java / "common/init/SoundInit.java")))
    events = re.search(r"firstHalf\s*\?\s*SoundInit\.(\w+)\.get\(\)\s*:\s*SoundInit\.(\w+)\.get\(\)", access)
    volume = re.search(r"getTransportRingsTransportSound\(transportRings, firstHalf\),\s*([\d.]+)F\)", access)
    lead = re.search(r"\btransportSoundLead\s*=\s*(\d+)\s*;", entity)
    tracking = re.search(r"getRingHeight\(0,\s*(\d+)\)\s*/\s*([\d.]+)D", sound)
    update, = methods(entity, "updateTicks")
    cues = re.findall(r"if\s*\(transportTicks(\s*-\s*getTransportSoundLead\(\))?\s*==\s*connectionTime\)\s*PacketDistributor[^;]+?TransportRingsTransport\(this\.worldPosition, (true|false)\)", update)
    if not all((events, volume, lead, tracking)) or len(cues) != 2:
        raise ValueError("Unsupported original transport ring sound sequence or emitter")
    result = ["pub const TRAVEL_CUES: &[(i32, &str)] = &["]
    for early, first_half in cues:
        event = registered[events[1 if first_half == "true" else 2]]
        result.append(f'    ({int(lead[1]) if early else 0}, "sgjourney:{event}"),')
    return result + ["];", f"pub const CUE_VOLUME: f32 = {float(volume[1])};",
                     f"pub const CUE_RING: i32 = {int(tracking[1])};",
                     f"pub const CUE_HEIGHT_DIVISOR: f32 = {float(tracking[2])};"]


def travel_geometry(java, entity):
    def no_args(name):
        declaration = re.search(rf"\b{name}\(\)\s*\{{", entity)
        if not declaration:
            raise ValueError(f"Missing transport ring method {name}")
        return body(entity, declaration.end() - 1)[0]

    travel = source(java / "common/sgjourney/Transporting.java")
    ring = source(java / "common/sgjourney/transporter/transport_rings/SGJourneyTransportRings.java")
    radius = re.search(r"INNER_RADIUS\s*=\s*([\d.]+);", ring)
    tag_field = re.search(r"getType\(\)\.is\(TagInit\.Entities\.(\w+)\)", travel)
    tag = re.search(rf'{tag_field[1]}\s*=\s*tag\("([\w/]+)"\)', source(java / "common/init/TagInit.java"))
    bounds = re.findall(r"\(transportPos\.get([XYZ])\(\)(?:\s*([+-])\s*(\d+))?\)", no_args("entitiesToTransport"))
    if not radius or not tag or "".join(axis for axis, _, _ in bounds) != "XYZXYZ":
        raise ValueError("Unsupported ring traveler geometry or exclusion tag")
    offsets = [int((sign or "+") + (value or "0")) for _, sign, value in bounds]
    clearance = no_args("getEmptySpace")
    loops = re.findall(r"for\(int i = (\d+); i <= (\d+); i\+\+\)", clearance)
    if len(loops) != 2:
        raise ValueError("Unsupported ring clearance search")
    # Each offset is a block predicate evaluated on the center column, relative
    # to the current search distance. Keep each requirement and return offset.
    condition_pattern = r"if\((.*?)\)\s*\{\s*return (-?)i(?: ([+-]) (\d+))?;\s*\}"
    branches = re.findall(condition_pattern, clearance[clearance.index("for("):], re.S)
    if len(branches) != 2:
        raise ValueError("Unsupported ring clearance branches")
    code = [f"pub const TRAVEL_BOUNDS: [i32; 6] = {offsets};",
            f"pub const INNER_RADIUS: f64 = {float(radius[1])};",
            f'pub const EXCLUDED: &str = "sgjourney:{tag[1]}";']
    atom = r"(!?)level\.getBlockState\(pos\.(below|above)\(i(?: ([+-]) (\d+))?\)\)\.canBeReplaced\(\)"
    for side, direction, (lo, hi), (condition, negative, sign, value) in zip(
        ("BELOW", "ABOVE"), ("below", "above"), loops, branches
    ):
        inputs = []
        for term in condition.split("&&"):
            predicate = re.fullmatch(atom, term.strip())
            if not predicate or predicate[2] != direction:
                raise ValueError(f"Unsupported {direction} clearance predicate: {term.strip()}")
            neg, _, op, block_offset = predicate.groups()
            inputs.append(f"({int((op or '+') + (block_offset or '0'))}, {str(not neg).lower()})")
        if not inputs or (negative == "-") != (direction == "below"):
            raise ValueError(f"Unsupported {direction} clearance search")
        offset = int((sign or "+") + (value or "0"))
        code.append(f"pub const {side}: (i32, i32, i32, &[(i32, bool)]) = ({lo}, {hi}, {offset}, &[{', '.join(inputs)}]);")
    return code


def stage_models(stage, java, assets):
    renderer = source(java / "client/render/block_entity/transporter/TransportRingsRenderer.java")
    model = source(java / "client/models/block_entity/TransportRingModel.java")
    entity = source(java / "common/block_entities/transporter/AbstractTransportRingsEntity.java")
    center, rings, idle, divisor, (down, up) = renderer_settings(renderer, entity)
    faces = list(model_faces(model, mesh_constants(model, renderer)))
    if not faces:
        raise ValueError("The Java transport ring has no faces")

    ticks = {}
    for name in ("TRANSPORT_TICKS", "HOVER_TICKS"):
        definition = re.search(rf"\b{name}\s*=\s*([^;]+);", entity)
        if definition is None:
            raise ValueError(f"Missing Java transport ring constant {name}")
        ticks[name] = expression(definition[1], ticks)
    keys = {}
    for name in ("EMPTY_SPACE", "TRANSPORT_HEIGHT", "PROGRESS"):
        definition = re.search(rf'\b{name}\s*=\s*"([\w]+)";', entity)
        if definition is None:
            raise ValueError(f"Missing Java transport ring state key {name}")
        keys[name] = definition[1]
    pack = stage / "assets/sgjourney"
    code = [
        "// Generated from TransportRingsRenderer.java, TransportRingModel.java and Java registrations.",
        f"pub const CENTER: [f32; 3] = {rust_float_array(center)};",
        f"pub const RING_COUNT: i32 = {rings};",
        f"pub const IDLE_RING: i32 = {idle};",
        f"pub const HEIGHT_DIVISOR: f32 = {divisor:.7f};",
        f"pub const BOUNDS_DOWN: [f32; 6] = {rust_float_array(down)};",
        f"pub const BOUNDS_UP: [f32; 6] = {rust_float_array(up)};",
        f"pub const HOVER_TICKS: i32 = {int(ticks['HOVER_TICKS'])};",
        *(f'pub const {name}: &str = "{key}";' for name, key in keys.items()),
        f"pub const WAIT_TICKS: i32 = {int(ticks['TRANSPORT_TICKS'])};",
        *travel_geometry(java, entity),
        "type Face = (usize, [[f32; 3]; 4]);",
    ]
    code.extend(travel_sound_rules(java, entity))
    configs = []
    catalog = {}
    for block, kind, texture in variants(java, renderer):
        relative = f"entity/transport_rings/baked/{block}"
        with Image.open(assets / texture) as image:
            baked = bake(image.convert("RGBA"), faces, pack / "textures" / relative, "face")
        sprites = list(dict.fromkeys(sprite for sprite, _, _ in baked))
        if not catalog:
            code.append("pub const FACES: &[Face] = &[")
            for sprite, corners, _ in baked:
                positions = ", ".join(rust_float_array(point) for point in corners)
                code.append(f"    ({sprites.index(sprite)}, [{positions}]),")
            code.append("];")
        references = ", ".join(f'"sgjourney:{relative}/{name}"' for name in sprites)
        configs.append(f'    ("sgjourney:{block}", "sgjourney:{kind}", &[{references}]),')
        catalog[block] = {"block_entity": kind, "texture": texture, "sprites": len(sprites)}
    blocks = source(java / "common/init/BlockInit.java")
    entities = source(java / "common/init/BlockEntityInit.java")
    controllers = []
    for field, block in re.findall(r'\b(\w+)\s*=\s*registerTransporterControllerBlock\("([\w/]+)"', blocks):
        entity_id = re.search(
            rf'BLOCK_ENTITIES\.register\("([\w/]+)",[^;]+?BlockInit\.{field}\.get\(\)[^;]+?;', entities,
        )
        if entity_id is None:
            raise ValueError(f"Missing original block entity registration for controller {field}")
        controllers.append(f'    ("sgjourney:{block}", "sgjourney:{entity_id[1]}"),')
    code += ["pub const VARIANTS: &[(&str, &str, &[&str])] = &[", *configs, "];",
             "pub const CONTROLLERS: &[(&str, &str)] = &[", *controllers, "];"]
    target = stage / "src/transport_rings_generated.rs"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(code) + "\n", encoding="utf-8")

    sounds = source(java / "common/init/SoundInit.java")
    events = re.findall(r'\bTRANSPORT_RINGS_TRANSPORT(?:_\w+)?\s*=\s*registerSoundEvent\("([\w/]+)"\)', sounds)
    if not events:
        raise ValueError("Missing Java transport ring sounds")
    clips = stage_sounds(assets, pack, (f"sgjourney:{event}" for event in events))
    return {"variants": catalog, "rings": rings, "faces_per_ring": len(faces), "sound_clips": clips,
            "panel": stage_ring_panel(stage, java, assets), "dial_history": stage_history(java, stage),
            "ring_remote": stage_remote(java, assets, stage)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent / "src/main"
    from stage_ring_route import generate_route
    layout = stage_models(args.stage, root / "java/net/povstalec/sgjourney", root / "resources/assets/sgjourney")
    generate_route(root / "java/net/povstalec/sgjourney", args.stage)
    if args.report:
        report = read_json(args.report)
        report["transport_ring_renderers"] = layout
        write_json(args.report, report)
    print(f"Transport rings: {len(layout['variants'])} original models, {layout['faces_per_ring']} faces per ring.")


if __name__ == "__main__":
    main()
