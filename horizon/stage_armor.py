"""Convert Java humanoid head models into Horizon's worn item display."""

import json
from math import ceil, cos, floor, sin
import re

from PIL import Image


NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?[fFdD]?"
NORMAL_DIRECTION = {
    (0, -1, 0): "down", (0, 1, 0): "up", (-1, 0, 0): "west",
    (1, 0, 0): "east", (0, 0, -1): "north", (0, 0, 1): "south",
}
# The first and third UV corners used by Horizon's cuboid face baker.
UV_CORNERS = {
    "down": ((0, 0, 1), (1, 0, 0)),
    "up": ((0, 1, 0), (1, 1, 1)),
    "west": ((0, 1, 0), (0, 0, 1)),
    "east": ((1, 1, 1), (1, 0, 0)),
    "north": ((1, 1, 0), (0, 0, 0)),
    "south": ((0, 1, 1), (1, 0, 1)),
}


def java_source(path):
    return re.sub(r"/\*.*?\*/|//[^\r\n]*", "", path.read_text(encoding="utf-8-sig"), flags=re.S)


def armor_model_bindings(java_root):
    items = java_source(java_root / "common/init/ItemInit.java")
    registrations = dict(re.findall(
        r'\b(\w+)\s*=\s*ITEMS\.register\s*\(\s*"([a-z0-9_]+)"', items,
    ))
    source = java_source(java_root / "StargateJourney.java")
    layers = java_source(java_root / "client/Layers.java")
    models = {}
    for extension, constant in re.findall(
        r"event\.registerItem\s*\(\s*new\s+IClientItemExtensions\s*\(\s*\)\s*"
        r"\{(.*?)\},\s*ItemInit\.(\w+)\s*\);", source, flags=re.S,
    ):
        if "getHumanoidArmorModel" not in extension:
            continue
        render = re.search(r"return\s+(\w+)\.INSTANCE\.getHumanoidArmorModel\(", extension)
        if render is None:
            raise ValueError(f"Unsupported Java armor renderer registration for {constant}")
        renderer = java_source(java_root / "client/render" / f"{render[1]}.java")
        model = re.search(r"return\s+(\w+)\.INSTANCE\s*;", renderer)
        if model is None:
            raise ValueError(f"{render[1]} no longer returns a Java armor model")
        model_path = java_root / "client/models/entity" / f"{model[1]}.java"
        if not re.search(rf"\b{re.escape(model[1])}::createBodyLayer\b", layers):
            raise ValueError(f"{model[1]} no longer registers its createBodyLayer method")
        models[registrations[constant]] = model_path
    return models


def numbers(value, expected):
    fields = [field.strip() for field in value.split(",")]
    if len(fields) != expected or any(not re.fullmatch(NUMBER, field) for field in fields):
        raise ValueError(f"Unsupported Java armor model argument list: {value}")
    return [float(field.rstrip("fFdD")) for field in fields]


def model_parts(path):
    source = java_source(path)
    if not re.search(r"\bbodyParts\s*\(\s*\)\s*\{\s*return\s+ImmutableList\.of\(\s*\)\s*;\s*}", source):
        raise ValueError(f"{path.name} no longer suppresses the inherited body parts")
    definition = re.search(
        r"\bLayerDefinition\s+createBodyLayer\s*\([^)]*\)\s*\{([^{}]*)\}", source, flags=re.S,
    )
    if definition is None:
        raise ValueError(f"Unsupported createBodyLayer method in {path.name}")
    statements = [statement.strip() for statement in definition[1].split(";") if statement.strip()]
    if len(statements) < 5:
        raise ValueError(f"{path.name} no longer declares a humanoid head with custom parts")
    setup = re.fullmatch(
        r"MeshDefinition\s+(\w+)\s*=\s*HumanoidModel\.createMesh\(CubeDeformation\.NONE,\s*0\.0F\)",
        statements[0],
    )
    if setup is None:
        raise ValueError(f"{path.name} no longer uses the standard humanoid head mesh")
    root = re.fullmatch(rf"PartDefinition\s+(\w+)\s*=\s*{setup[1]}\.getRoot\(\)", statements[1])
    if root is None:
        raise ValueError(f"{path.name} no longer uses the humanoid mesh root")
    head = re.fullmatch(rf'PartDefinition\s+(\w+)\s*=\s*{root[1]}\.getChild\("head"\)', statements[2])
    size = re.fullmatch(rf"return\s+LayerDefinition\.create\({setup[1]},\s*(\d+),\s*(\d+)\)", statements[-1])
    if head is None or size is None:
        raise ValueError(f"{path.name} no longer declares a standard head and texture size")
    parts, parents = {}, {head[1]: None}
    for statement in statements[3:-1]:
        part = re.fullmatch(
            r'(?:PartDefinition\s+(\w+)\s*=\s*)?(\w+)\.addOrReplaceChild\(\s*"([a-z0-9_]+)",\s*'
            r"CubeListBuilder\.create\(\)(.*),\s*PartPose\.offsetAndRotation\(([^()]*)\)\)",
            statement, flags=re.S,
        )
        if part is None:
            raise ValueError(f"Unsupported Java armor model statement in {path.name}: {statement}")
        alias, parent, name, cubes, pose = part.groups()
        if name in parts or parent not in parents:
            raise ValueError(f"Duplicate part or unknown parent in {path.name}: {parent}.{name}")
        boxes = []
        while cubes.strip():
            cube = re.match(
                r"\s*\.texOffs\(([^()]*)\)\s*\.addBox\(([^()]+?),\s*"
                r"new\s+CubeDeformation\(([^()]*)\)\s*\)", cubes,
            )
            if cube is None:
                raise ValueError(f"Unsupported Java armor cube in {path.name}: {cubes}")
            deform, = numbers(cube[3], 1)
            boxes.append((numbers(cube[1], 2), numbers(cube[2], 6), deform))
            cubes = cubes[cube.end():]
        if not boxes:
            raise ValueError(f"{path.name} part {name} has no cuboids")
        parts[name] = (parents[parent], numbers(pose, 6), boxes)
        if alias:
            parents[alias] = name
    if not parts:
        raise ValueError(f"{path.name} has no custom head parts")
    return (int(size[1]), int(size[2])), parts


def armor_texture(item_initializer, java_root):
    constructor = re.search(r"\bnew\s+(\w+)\s*\(\s*ArmorMaterialInit\.", item_initializer)
    if constructor is None:
        raise ValueError("The custom Java helmet no longer uses ArmorMaterialInit")
    path = java_root / "common/items/armor" / f"{constructor[1]}.java"
    source = java_source(path)
    override = re.search(r"\bgetArmorTexture\([^)]*\)\s*\{\s*return\s+(\w+)\s*;", source)
    texture = override and re.search(
        rf'\b{re.escape(override[1])}\s*=\s*StargateJourney\.sgjourneyLocation\('
        r'"(textures/models/armor/[a-z0-9_/-]+\.png)"\)', source,
    )
    if texture is None:
        raise ValueError(f"Unsupported armor texture override in {path.name}")
    return texture[1]


def armor_element(uv, box, deform, size):
    u, v = uv
    x, y, z, width, height, depth = box
    if min(width, height, depth) < 0:
        raise ValueError("An armor cuboid has a negative dimension")
    # Minecraft ModelPart.Cube unwrap, expressed in ascending block-face corner order.
    a, b = u + depth, u + depth + width
    c, d = b + width, b + depth
    top, bottom = v + depth, v + depth + height
    faces = {
        "down": [a, v, b, top], "up": [b, top, c, v],
        "west": [a, bottom, u, top], "north": [b, bottom, a, top],
        "east": [d, bottom, b, top], "south": [d + width, bottom, d, top],
    }
    return {
        "from": [x - deform, y - deform, z - deform],
        "to": [x + width + deform, y + height + deform, z + depth + deform],
        "faces": {
            face: {"uv": [value * 16 / size[index % 2] for index, value in enumerate(rect)], "texture": "#armor"}
            for face, rect in faces.items() if rect[0] != rect[2] and rect[1] != rect[3]
        },
    }


def restore_planar_face(element, alpha):
    """Preserve a painted Java armor plane when Horizon culls its reverse face."""
    faces = element["faces"]
    if len(faces) != 2 or all(start != end for start, end in zip(element["from"], element["to"])):
        return False

    def painted(face):
        u0, v0, u1, v1 = face["uv"]
        width, height = alpha.size
        bounds = (
            floor(min(u0, u1) * width / 16), floor(min(v0, v1) * height / 16),
            ceil(max(u0, u1) * width / 16), ceil(max(v0, v1) * height / 16),
        )
        return alpha.crop(bounds).getbbox() is not None

    visible = [direction for direction, face in faces.items() if painted(face)]
    if len(visible) != 1:
        return False
    source, = visible
    target, = faces.keys() - {source}
    face = faces[source]
    u0, v0, u1, v1 = face["uv"]
    # Opposite faces have opposite U along the walls, and opposite V on top/bottom.
    # Reusing the atlas rectangle with that flip retains every transparent texel.
    reverse = [u0, v1, u1, v0] if target in {"up", "down"} else [u1, v0, u0, v1]
    faces[target] = {**face, "uv": reverse}
    return True


def square_armor_sprite(image):
    """Keep the Java texels in one square frame for Horizon's item atlas."""
    sprite = image.convert("RGBA")
    side = max(sprite.size)
    if sprite.size == (side, side):
        return sprite
    square = Image.new("RGBA", (side, side))
    square.paste(sprite, (0, 0))
    return square


def humanoid_head_element(model, size):
    """Use the base head that Java's headParts() draws, with no body or hat."""
    head = model["children"]["head"]
    polygons, normals = head["polygons"], head["normals"]
    if len(polygons) != 6 or len(normals) != 6:
        raise ValueError("Horizon no longer exports the standard humanoid head cuboid")
    vertices = [vertex for face in polygons for vertex in face]
    start = [min(vertex[axis] for vertex in vertices) for axis in range(3)]
    end = [max(vertex[axis] for vertex in vertices) for axis in range(3)]
    bounds = (start, end)
    faces = {}
    for normal, polygon in zip(normals, polygons):
        direction = NORMAL_DIRECTION[tuple(normal)]
        uv_by_position = {tuple(vertex[:3]): vertex[3:] for vertex in polygon}
        corners = [uv_by_position[tuple(bounds[bit][axis] for axis, bit in enumerate(bits))]
                   for bits in UV_CORNERS[direction]]
        faces[direction] = {
            "texture": "#armor",
            # The pinned vanilla player mesh's UVs were normalized to its 64 x 64 skin.
            "uv": [value * 64 * 16 / size[axis] for corner in corners for axis, value in enumerate(corner)],
        }
    return {"from": start, "to": end, "faces": faces}


def part_matrix(pose):
    x, y, z, rx, ry, rz = pose
    sx, sy, sz = sin(rx), sin(ry), sin(rz)
    cx, cy, cz = cos(rx), cos(ry), cos(rz)
    # ModelPart.translateAndRotate uses translation, then rotationZYX.
    return [
        cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx, x / 16,
        sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx, y / 16,
        -sy, cy * sx, cy * cx, z / 16,
        0, 0, 0, 1,
    ]


def stage_armor_model(identifier, initializer, model, java_root, assets, output, vanilla_head, write_json):
    size, parts = model_parts(model)
    texture = armor_texture(initializer, java_root)
    texture_key = f"sgjourney:item/horizon_worn_armor/{identifier}"
    destination = output / f"textures/item/horizon_worn_armor/{identifier}.png"
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_texture = assets / texture
    with Image.open(source_texture) as image:
        sprite = square_armor_sprite(image)
        # Java's layer size is in model texels and may differ from the PNG resolution.
        uv_size = tuple(logical * sprite.width / actual for logical, actual in zip(size, image.size))
    sprite.save(destination)
    alpha = sprite.getchannel("A")

    def leaf(name, elements):
        path = f"item/horizon_worn_armor/{identifier}/{name}"
        write_json(output / f"models/{path}.json", {
            "textures": {"armor": texture_key, "particle": texture_key},
            "elements": elements,
        })
        return {"type": "minecraft:model", "model": f"sgjourney:{path}"}

    groups = {
        None: {
            "type": "minecraft:composite",
            "models": [leaf("vanilla_humanoid_head", [humanoid_head_element(vanilla_head, uv_size)])],
            # Undo Horizon CustomHeadLayer's T(0,-0.25,0) * Ry(pi) * S(0.625,-0.625,-0.625)
            # after compensating for the item's -0.5 block render pivot on each axis.
            "transformation": [-1.6, 0, 0, 0.5, 0, -1.6, 0, 0.1, 0, 0, 1.6, 0.5, 0, 0, 0, 1],
        },
    }
    restored_faces = 0
    for name, (parent, pose, boxes) in parts.items():
        elements = [armor_element(uv, box, deform, uv_size) for uv, box, deform in boxes]
        restored_faces += sum(restore_planar_face(element, alpha) for element in elements)
        group = {
            "type": "minecraft:composite",
            "transformation": part_matrix(pose),
            "models": [leaf(f"java_{name}", elements)],
        }
        groups[parent]["models"].append(group)
        groups[name] = group
    item_path = output / f"items/{identifier}.json"
    item = json.loads(item_path.read_text(encoding="utf-8-sig"))
    fallback = item["model"]
    # The inventory stage supplies a plain model. Preserve it if this stage is rerun by itself.
    if fallback.get("property") == "minecraft:display_context" and fallback["cases"][0]["when"] == "head":
        first_part = fallback["cases"][0]["model"].get("models", [{}])[0]
        if first_part.get("model") == f"sgjourney:item/horizon_worn_armor/{identifier}/vanilla_humanoid_head":
            fallback = fallback["fallback"]
    item["model"] = {
        "type": "minecraft:select",
        "property": "minecraft:display_context",
        "cases": [{"when": "head", "model": groups[None]}],
        "fallback": fallback,
    }
    write_json(item_path, item)
    return {
        "source": model.name, "texture": texture, "custom_parts": len(parts),
        "restored_planar_faces": restored_faces,
    }
