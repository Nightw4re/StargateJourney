"""Preserve NeoForge living registrations and their spawn dependencies for the port."""
import json
import re
from pathlib import Path

from stage_mesh import arguments, body, expression, source
from stage_armor import armor_element


def attributes(classes, name):
    text = classes[name]
    method = re.search(r"\bcreateAttributes\(\)\s*\{", text)
    section, _ = body(text, method.end() - 1)
    base = re.search(r"\breturn\s+(\w+)\.(create(?:Mob)?Attributes)\(\)", section)
    if not base:
        raise ValueError(f"Unrecognized attribute builder in {name}")
    if base[2] == "createAttributes":
        template, values = attributes(classes, base[1])
    else:
        template, values = base[1], {}
    numeric = {key: float(raw) for key, raw in re.findall(r"static final float (\w+) = ([\d.]+)F;", text)}
    entries = re.findall(r"\.add\(Attributes\.(\w+),\s*([^()]+)\)", section)
    if len(entries) != section.count(".add("):
        raise ValueError(f"Unsupported attributes in {name}")
    values.update({"minecraft:" + key.lower(): expression(value, numeric) for key, value in entries})
    return template, values


def living_registrations(java, data):
    classes = {p.stem: source(p) for p in (java / "common/entities").glob("*.java")}
    registry = source(java / "common/init/EntityInit.java")
    render = source(java / "StargateJourney.java")
    events = source(java / "common/events/ModEvents.java")
    found = {}
    for match in re.finditer(r'(\w+)\s*=\s*ENTITIES\.register\("([^"]+)",(.*?)\);', registry, re.S):
        field, identifier, builder = match.groups()
        entity = re.search(r"EntityType\.Builder\.<(\w+)>of\(\1::new,\s*MobCategory\.(\w+)\)", builder)
        if not entity:
            raise ValueError(f"Unsupported entity builder in {identifier}")
        if entity[2] == "MISC":
            continue
        name = entity[1]
        size = re.search(r"\.sized\(([^,]+),\s*([^)]+)\)", builder)
        renderer = re.search(r"EntityRenderers\.register\(EntityInit\." + field + r"\.get\(\),\s*(\w+)::new\)", render)
        if not size or not renderer or f"event.put(EntityInit.{field}.get(), {name}.createAttributes().build())" not in events:
            raise ValueError(f"Changed entity configuration in {identifier}")
        template, values = attributes(classes, name)
        classes_in_order = [name]
        while classes_in_order[-1] in classes:
            parent = re.search(r"\bclass " + classes_in_order[-1] + r"\s+extends\s+(\w+)", classes[classes_in_order[-1]])
            if not parent or parent[1] in classes_in_order:
                raise ValueError(f"Unsupported living class inheritance in {name}")
            classes_in_order.append(parent[1])
        tracking = re.search(r"\.clientTrackingRange\((\d+)\)", builder)
        found["sgjourney:" + identifier] = {
            "inheritance": classes_in_order, "category": entity[2], "renderer": renderer[1],
            "dimensions": [expression(size[i], {}) for i in (1, 2)],
            "explicit_tracking_range": int(tracking[1]) if tracking else None,
            "attribute_builder_base": template, "attributes": values, "structure_spawns": {},
        }
    for path in sorted((data / "sgjourney/worldgen/structure").rglob("*.json")):
        structure = json.loads(path.read_bytes())
        for category, override in structure.get("spawn_overrides", {}).items():
            for entry in override["spawns"]:
                if entry["type"] in found:
                    relative = path.relative_to(data / "sgjourney/worldgen/structure").with_suffix("")
                    found[entry["type"]]["structure_spawns"].setdefault("sgjourney:" + relative.as_posix(), []).append({
                        "category": category, "bounding_box": override["bounding_box"], **entry,
                    })
    return found


def stage_goauld_mesh(java, assets, output, registration):
    """Convert the renderer's per-segment geometry and both age textures."""
    model = source(java / "client/models/entity/GoauldModel.java")
    renderer = source(java / ("client/render/entity/" + registration["renderer"] + ".java"))
    count = int(re.search(r"BODY_COUNT = (\d+);", model)[1])
    def array(name):
        literal = re.search(name + r" = new int\[\]\[\]\s*(\{.*?\});", model, re.S)[1]
        return json.loads(literal.replace("{", "[").replace("}", "]"))
    sizes, uvs = array("BODY_SIZES"), array("BODY_TEXS")
    width, height = map(int, re.search(r"LayerDefinition\.create\(meshdefinition,\s*(\d+),\s*(\d+)\)",model).groups())
    if not count == len(sizes) == len(uvs):
        raise ValueError("Goa'uld segment count does not match model arrays")
    # These are expressions on the original builder, including its Y-down part pose.
    builder = re.search(r"\.addBox\((.*?)\),\s*PartPose\.offset\((.*?)\)\);", model, re.S)
    step = re.search(r"if\(i < (\d+)\)\s*f \+= ([^;]+);", model)
    if not builder or not step or int(step[1]) != count-1:
        raise ValueError("Unrecognized Goa'uld model builder")
    z = expression(re.search(r"float f = ([^;]+);",model)[1], {})
    def coordinate(expr, idx):
        expr = re.sub(r"BODY_SIZES\[i(?: \+ (1))?\]\[(\d+)\]",
                      lambda m: str(sizes[idx+int(m[1] or "0")][int(m[2])]), expr)
        return expression(expr.replace("(float)", ""), {"f": z})
    poses = []
    for i in range(count):
        cuboid = [coordinate(arg,i) for arg in arguments(builder[1])]
        pose = [coordinate(arg,i) for arg in arguments(builder[2])]
        if i < count-1:
            z += coordinate(step[2],i)
        poses.append(pose)
        element = armor_element(uvs[i],cuboid,0,(width,height))
        for face in element["faces"].values():
            face["texture"] = "#skin"
        destination = output / f"models/entity/goauld/segment_{i}.json"
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_text(json.dumps({"elements":[element]})+"\n",encoding="utf-8")
    if "if(goauld.isBaby())" not in renderer:
        raise ValueError("Changed Goa'uld texture age selection")
    skins = {}
    missing = []
    missing_sources = {}
    for constant, relative in re.findall(r'(\w+)_LOCATION = StargateJourney\.sgjourneyLocation\("(textures/[^"]+\.png)"\)', renderer):
        if not (assets / relative).is_file():
            missing.append(relative)
            missing_sources[relative] = {"java_renderer": "GoauldRenderer", "field": constant+"_LOCATION",
                                         "required_asset": "assets/"+assets.name+"/"+relative}
            continue
        destination = output / relative
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_bytes((assets/relative).read_bytes())
        skins[constant.lower()]="sgjourney:" + Path(relative).relative_to("textures").with_suffix("").as_posix()
    if len(skins) + len(missing) != 2 or not skins:
        raise ValueError("Incomplete Goa'uld age textures")
    for age, skin in skins.items():
        for i in range(count):
            wrapper = output / f"models/entity/goauld/{age}_{i}.json"
            wrapper.write_text(json.dumps({"parent": f"sgjourney:entity/goauld/segment_{i}", "textures": {"skin": skin}})+"\n",encoding="utf-8")
    return {"segment_poses": poses, "textures": skins, "deferred_texture_assets": missing, "missing_texture_sources": missing_sources, "atlas_dimensions": [width,height],
            "animation_expressions": dict(re.findall(r"this\.bodyParts\[i\]\.(\w+) = ([^;]+);", model))}
