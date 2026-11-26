"""Bake upright idle gate geometry from the upstream block entity rendering methods."""
import json
import math
import re
import runpy
from functools import lru_cache
from pathlib import Path

from stage_mesh import arguments, body, expression, methods, source


@lru_cache
def shared_mesh():
    return runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))


MATH = {"sin": math.sin, "cos": math.cos, "atan": math.atan, "atan2": math.atan2,
        "sqrt": math.sqrt, "toRadians": math.radians, "toDegrees": math.degrees}


def numeric(text, values, functions=MATH):
    return expression(text.replace("(float)", "").replace("Math.", "").replace("CoordinateHelper.CoordinateSystems.", ""), values, functions)


def method(text, name):
    return next(methods(text, name))


def rotate(faces, angle, reverse=False):
    cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    for corners, uv in faces:
        xyz = [(x * cosine - y * sine, x * sine + y * cosine, z) for x, y, z in corners]
        yield ([(-x, y, -z) for x, y, z in xyz] if reverse else xyz), uv


def ring_loop(text, name, values, only_front=False):
    section = method(text, name)
    loop = re.search(r"for\(int j = 0; j < (\w+); j\+\+\)\s*\{", section)
    section, _ = body(section, loop.end() - 1)
    guarded = re.search(r"if\(stargateVariant\.onlyFrontRotates\(\)\)\s*\{", section)
    if guarded:
        inside, end = body(section, guarded.end()-1)
        section = section[:guarded.start()] + (inside if only_front else "") + section[end:]
    angle = re.search(r"stack\.mulPose\(Axis\.ZP\.rotationDegrees\((.*?)\)\);", section)[1]
    angle = angle.replace("getRotation(true)", "rotation").replace("getRotation(!stargateVariant.onlyFrontRotates())", "rotation")
    cumulative = "stack.pushPose()" not in section
    for j in range(int(values[loop[1]])):
        frame = dict(values, j=j)
        turn = numeric(angle, frame)
        yield from shared_mesh()["quads"](section, frame, turn * (j + 1) if cumulative else turn)


def strip_mesh(java, model, values, lift):
    outer = method(model, "renderOuterChevron")
    helper = source(java / "common/misc/CoordinateHelper.java")
    functions = dict(MATH)
    for name in ("cartesianToPolarR", "cartesianToPolarPhi", "polarToCartesianX", "polarToCartesianY"):
        signature = re.search(r"static float " + name + r"\(float (\w+), float (\w+)\)\s*\{\s*return ([^;]+);", helper)
        first, second, formula = signature.groups()
        functions[name] = lambda a, b, x=first, y=second, f=formula: numeric(f, {x: a, y: b})
    strip = method(model, "renderLightStrip")
    formals = re.search(r"void renderLightStrip\((.*?)\)\s*\{", model, re.S)[1]
    params = re.findall(r"float (\w+)", formals)
    for call in re.findall(r"renderLightStrip\((.+?)\);", outer, re.S):
        args = list(arguments(call))[5:]
        values2 = dict(values)
        if len(params) != len(args):
            raise ValueError("Unexpected Java light strip argument count")
        values2.update(zip(params, (numeric(arg, values) for arg in args)))
        for name, rhs in re.findall(r"float (\w+) = ([^;]+);", strip):
            values2[name] = numeric(rhs, values2, functions)
        yield from shared_mesh()["quads"](strip, values2, 0, lift)


def gate_values(concrete,abstract,ring,chevrons):
    values = {"numberOfSymbols": int(re.search(r"super\(\(short\)\s*(\d+)\)", concrete)[1]), "rotation": 0}
    for text in (abstract, ring, chevrons):
        for name, rhs in re.findall(r"static final (?:int|float) (\w+)\s*=\s*([^;]+);", text):
            values[name] = numeric(rhs, values)
    for name, rhs in re.findall(r"this\.(symbolAngle|stargateSymbolRing\w+)\s*=\s*([^;]+);", ring):
        values[name] = numeric(rhs, values)

    return values


def gate_mesh(java, kind, section=None, only_front=False):
    side_section = section.split("_") if section and kind=="Universe" else []
    models = java / "client/models/block_entity"
    concrete = source(models / (kind + "StargateModel.java"))
    abstract = source(models / "AbstractStargateModel.java")
    generic = "extends GenericStargateModel" in concrete
    ring = source(models / "GenericStargateModel.java") if generic else concrete
    chevrons = source(models / "GenericChevronModel.java") if generic else ""
    values=gate_values(concrete,abstract,ring,chevrons)

    render = method(ring, "renderChevron")
    if subtracted := re.search(r"float subtracted = [^;?]+\?\s*([^:]+):\s*([^;]+);", render):
        values["subtracted"] = numeric(subtracted[1 if section=="lit" else 2], values)
    lift = numeric(re.search(r"stack\.translate\(0,\s*([^,]+),\s*0\)", render)[1], values)
    if generic:
        for name in ("renderOuterRing", "renderSymbolRing"):
            if name + "(" not in concrete:
                raise ValueError("Unrecognized generic gate ring pass")
            if section is None or section=="casing":
                if section=="casing" and name=="renderSymbolRing" and not re.search(r"renderSymbolRing\([^;]+, 0\);",concrete):
                    raise ValueError(f"Unrecognized {kind} animated symbol ring")
                yield from shared_mesh()["rotating_quads"](method(ring, name), values)
        if section in ("ring","casing"):
            return
        pieces = list(shared_mesh()["closed_chevrons"](chevrons, values, lift))
    else:
        calls = method(concrete, "renderRing")
        for name in re.findall(r"\b(render(?:OuterRing(?:Front|Back)?|SpinnyRing))\(", calls):
            rotates = "rotation" in method(concrete, name).split("stack.mulPose(Axis.ZP.rotationDegrees(",1)[1].split("));",1)[0]
            if kind=="Universe":
                group = "front" if name=="renderOuterRingFront" else "back" if name=="renderOuterRingBack" else None
                if group is None: raise ValueError(f"Changed Universe ring pass {name}")
                if section is None or side_section==["ring",group]:
                    yield from ring_loop(concrete,name,values,only_front)
                continue
            if section is None or section==("ring" if rotates else "casing"):
                yield from ring_loop(concrete, name, values)
        if section in ("ring","casing"):
            return
        if side_section and side_section[0]=="ring":
            return
        pieces = []
        for name in ("renderChevronLight", "renderOuterChevron", "renderLeftChevronSide", "renderRightChevronSide"):
            for piece in methods(ring, name):
                conditions = re.findall(r"if\s*\(([^()]+)\)", piece)
                if any(condition != "!isLocked" for condition in conditions):
                    raise ValueError(f"Unrecognized idle chevron condition in {name}")
                if section=="lit":
                    while guarded:=re.search(r"if\s*\(\s*!isLocked\s*\)\s*\{",piece):
                        _,end=body(piece,guarded.end()-1)
                        piece=piece[:guarded.start()]+piece[end:]
                angle=0
                if kind=="Classic" and name in ("renderLeftChevronSide","renderRightChevronSide"):
                    side=re.search(r"stack\.rotateAround\(Axis\.ZP\.rotationDegrees\(([^)]+)\), 0, 0, 0\);\s*"+name+r"\(",method(ring,"renderOuterChevron"))
                    if not side: raise ValueError(f"Changed {kind} {name} transform")
                    angle=numeric(side[1],values)
                for corners,uv in shared_mesh()["quads"](piece, values, angle):
                    pieces.append(([(x,y+lift,z) for x,y,z in corners],uv))
        if "renderLightStrip(" in concrete:
            pieces.extend(strip_mesh(java, concrete, values, lift))
    if not pieces:
        raise ValueError("Empty Java chevron")
    count = 1 if section in ("chevron","lit") or side_section else int(values["NUMBER_OF_CHEVRONS"])
    for index in range(count):
        angle = index * values["CHEVRON_ANGLE"]
        if not side_section or side_section[-1]!="back":
            yield from rotate(pieces, -angle)
        if "stack.mulPose(Axis.YP.rotationDegrees(180))" in render and (not side_section or side_section[-1]!="front"):
            yield from rotate(pieces, angle, reverse=True)


def gate_model(path, assets, initializer):
    binding = re.search(r"new (Classic|Tollan|Universe|Pegasus|Andromeda)StargateBlock\(", initializer)
    if not binding:
        return None
    kind = binding[1]
    java = assets.parents[2] / "java/net/povstalec/sgjourney"
    renderer = source(java / f"client/render/block_entity/stargate/{kind}StargateRenderer.java")
    if f"new {kind}StargateModel()" not in renderer or not re.search(r"Axis\.YP\.rotationDegrees\(-facing(?:\.toYRot\(\))?\)", renderer):
        raise ValueError(f"Unsupported {kind} renderer")
    entity_dir = java / "common/block_entities/stargate"
    entity = source(entity_dir / "AbstractStargateEntity.java")
    specific = source(entity_dir / (kind + "StargateEntity.java"))
    base = int(re.search(r"centerPosition = mainBlockPos\.relative\(centerDirection,\s*(\d+)\)", entity)[1])
    custom_height = re.search(r"TOTAL_SYMBOLS,\s*\d+,\s*(VERTICAL_CENTER_\w+)", specific)
    height = custom_height[1] if custom_height else "VERTICAL_CENTER_STANDARD_HEIGHT"
    base += numeric(re.search(r"\b" + height + r"\s*=\s*([^;]+);", entity + specific)[1], {})
    from stage_gate_defaults import stock
    variant=stock(java,assets,kind)
    texture = Path(variant["texture"].split(":", 1)[1])
    if texture.parts[0] != "textures" or ".." in texture.parts:
        raise ValueError(f"Unexpected {kind} atlas")
    state = json.loads(path.read_text(encoding="utf-8"))
    facing = {selector.removeprefix("facing=") for selector in state["variants"]}
    if facing != {"north","east","south","west"}:
        raise ValueError("Unrecognized upright gate model states")
    identifier, = {v["model"] for v in state["variants"].values()}
    obj = Path("models") / (identifier.split(":", 1)[1] + ".obj")
    atlas = "sgjourney:" + Path(*texture.parts[1:]).with_suffix("").as_posix()
    original = json.loads((assets / obj.with_suffix(".json")).read_text(encoding="utf-8"))
    output = {texture: (assets / texture).read_bytes()}
    mesh = list(gate_mesh(java, kind))
    def emit(path, faces):
        lines = ["mtllib " + path.with_suffix(".mtl").name, "usemtl atlas"]
        for idx, (corners, uv) in enumerate(faces):
            for i, (x, y, z) in enumerate(corners):
                lines.extend((f"v {x:.9g} {y:.9g} {z:.9g}", f"vt {uv[i*2]:.9g} {1-uv[i*2+1]:.9g}"))
            lines.append("f " + " ".join(f"{n}/{n}" for n in range(idx * 4 + 1, idx * 4 + 5)))
        if len(lines) == 2:
            raise ValueError(f"Empty gate pose model {path}")
        output[path] = ("\n".join(lines) + "\n").encode()
        output[path.with_suffix(".mtl")] = b"newmtl atlas\nmap_Kd #atlas\n"
        output[path.with_suffix(".json")] = {"loader": "neoforge:obj", "model": "sgjourney:" + path.as_posix(),
                                         "textures": {"atlas": atlas, **original.get("textures", {})}}
    upright = [([(0.5-x,base+y,0.5-z) for x,y,z in corners],uv) for corners,uv in mesh]
    emit(obj, upright)
    from stage_internal_gate_blocks import geometry
    from stage_gate_frames import axes
    block = source(java/f"common/blocks/stargate/{kind}StargateBlock.java")
    dimensions = re.search(r"super\(properties, ([\d.]+)D, ([\d.]+)D\)",block)
    shape_code = block if "protected VoxelShape shape(" in block else source(java/"common/blocks/stargate/AbstractStargateBlock.java")
    shape_pair = re.search(r"shapeProvider\.Z_(\w+) : shapeProvider\.X_\1",shape_code)
    if not dimensions or not shape_pair:
        raise ValueError(f"Changed Java base collision shape for {kind}")
    boxes = geometry(source(java/"common/misc/VoxelShapeProvider.java"),*map(float,dimensions.groups()))[shape_pair[1]]
    orientation = source(java/"common/blockstates/Orientation.java")
    indices = dict(re.findall(r'\w+\("(\w+)", (\d+),',orientation))
    values = {}
    fields = {"facing":{"type":"enum","values":["north","east","south","west"]},
              "orientation":{"type":"enum","values":list(indices)},"assembled":{"type":"boolean"}}
    transforms = axes(java/"common/blockstates")
    coeffs = {}
    dimensions_code = entity + specific
    for field,expr in re.findall(r"static final float ((?:\w+_THICKNESS|VERTICAL_CENTER_\w+_HEIGHT|HORIZONTAL_CENTER_\w+_HEIGHT)) = ([^;]+);",dimensions_code):
        coeffs[field]=numeric(expr,coeffs)
    cell = int(re.search(r"centerPosition = mainBlockPos\.relative\(centerDirection, (\d+)\)",entity)[1])
    selected = {}
    for pose, pose_index in indices.items():
        across,up,front = transforms["north",pose]
        selected_heights = re.search(r"TOTAL_SYMBOLS,\s*\d+,\s*(VERTICAL_CENTER_\w+_HEIGHT),\s*(HORIZONTAL_CENTER_\w+_HEIGHT)",specific)
        vertical,horizontal = selected_heights.groups() if selected_heights else ("VERTICAL_CENTER_STANDARD_HEIGHT","HORIZONTAL_CENTER_STANDARD_HEIGHT")
        center_y = coeffs[vertical if pose=="regular" else horizontal]
        center = [0.5+cell*up[0],center_y+cell*up[1],0.5+cell*up[2]]
        shift = re.search(r"double shiftBase = orientation\.getIndex\(\) \*\s*([\d.]+);",renderer)
        if shift and pose != "regular":
            orientation_index = int(re.search(r'\("' + pose + r'", \d+, (-?\d+)\)',orientation)[1])
            center[2] -= orientation_index*float(shift[1])  # north facing default mesh
        dynamic = None
        if kind=="Universe":
            dynamic = obj.with_name(f"{obj.stem}_animated")
            output[dynamic.with_suffix(".json")] = {"textures":{"particle":atlas},"elements":[]}
        else:
            dynamic = obj.with_name(f"{obj.stem}_{pose}_casing.obj")
            emit(dynamic,[([tuple(center[i]-x*across[i]+y*up[i]+z*front[i] for i in range(3))
                         for x,y,z in corners],uv) for corners,uv in gate_mesh(java,kind,"casing")])
        for assembled in ("true","false"):
            model = obj if (pose,assembled)==("regular","true") else obj.with_name(f"{obj.stem}_{pose}_{assembled}.obj")
            if model != obj:
                faces = []
                for (original_corners,uv),(vertical,_) in zip(mesh,upright):
                    if assembled == "false" and not all(-0.01<=v<=1.01 for point in vertical for v in point):
                        continue
                    corners = [tuple(center[i]-x*across[i]+y*up[i]+z*front[i] for i in range(3))
                               for x,y,z in original_corners]
                    faces.append((corners,uv))
                emit(model,faces)
            for face_idx,f in enumerate(("south","west","north","east")):
                source_variant = state["variants"]["facing="+f]
                model_id = "sgjourney:" + model.with_suffix("").relative_to("models").as_posix()
                key=f"facing={f},orientation={pose},assembled={assembled}"
                if dynamic and assembled=="true":
                    selected[key+",connected=true"]={**source_variant,"model":"sgjourney:"+dynamic.with_suffix("").relative_to("models").as_posix()}
                    key+=",connected=false"
                if dynamic and assembled=="true":
                    model_id="sgjourney:"+dynamic.with_suffix("").relative_to("models").as_posix()
                selected[key] = {**source_variant,"model":model_id}
                variants=boxes[int(pose_index)]
                values[f"{f},{pose}"]=variants[face_idx%len(variants)]
    output[Path("blockstates")/path.name]={"variants":selected}
    default={"facing":"north","orientation":"regular","assembled":"false"}
    states = {"facing":facing,"orientation":set(indices),"assembled":{"false","true"}}
    fields["connected"]={"type":"boolean"}
    default["connected"]="false"
    states["connected"]={"false","true"}
    states["waterlogged"]={"false","true"}
    fields["waterlogged"]={"type":"boolean"}
    default["waterlogged"]=base_water_default(java)
    from stage_gate_variants import family_states
    family_states(output,selected,fields,states,default,assets,java,"sgjourney:"+path.stem)
    return "minecraft:stone", states,output,False,{
        "state_properties":fields, "default_state":default,"shapes":{"properties":["facing","orientation"],"values":values}}


def base_water_default(java):
    block=source(java/"common/blocks/stargate/AbstractStargateBlock.java")
    defaults=re.findall(r"\.setValue\(WATERLOGGED,\s*(false|true)\)",block)
    if len(defaults)!=1:
        raise ValueError("Review Java default water state of the gate")
    return defaults[0]


def family_ring_water_rules(base, block):
    """Extract the actual per-cell Java fluid comparison and both removal block IDs."""
    from stage_machine_harvest import method
    placement=method(base,"setPlacedBy")
    refresh=method(base,"updateStargate")
    cell=r"level\.getFluidState\(part\.getRingPos\(pos,state\.getValue\(FACING\),state\.getValue\(ORIENTATION\)\)\)\.getType\(\)==Fluids\.([A-Z_]+)"
    placed=re.findall(r"setValue\(WATERLOGGED,Boolean\.valueOf\("+cell+r"\)\)",placement)
    updated=re.findall(r"setValue\(WATERLOGGED,"+cell+r"\)",refresh)
    if len(placed)!=1 or updated!=placed:
        raise ValueError("Review source fluid conditions on gate ring placement and update")
    removal=method(block,"destroyStargate")
    pattern=r"level\.setBlock\(ringPos,waterlogged\?Blocks\.([A-Z_]+)\.defaultBlockState\(\):Blocks\.([A-Z_]+)\.defaultBlockState\(\),3\)"
    restorations=re.findall(pattern,removal)
    if len(restorations)!=1 or "ringState.getValue(AbstractStargateRingBlock.WATERLOGGED):false;" not in removal:
        raise ValueError("Review source ring water restoration")
    base_placement=method(base,"getStateForPlacement")
    sampled=re.search(r"FluidState(\w+)=context.getLevel\(\).getFluidState\(context.getClickedPos\(\)\);",base_placement)
    comparison=re.search(r"setValue\(WATERLOGGED,Boolean.valueOf\((\w+).getType\(\)==Fluids\.(\w+)\)\)",base_placement)
    default=re.search(r'\.setValue\(WATERLOGGED,\s*(false|true)\)',block)
    if not sampled or not comparison or sampled[1]!=comparison[1] or not default:
        raise ValueError("Review Java base water sampling and default")
    wet,dry=restorations[0]
    return (f'pub(crate) const BASE_FLUID:&str="minecraft:{comparison[2].lower()}";\n'
            f'pub(crate) const RING_FLUID:&str="minecraft:{placed[0].lower()}";\n'
            f'pub(crate) const WET_REPLACEMENT:&str="minecraft:{wet.lower()}";\n'
            f'pub(crate) const DRY_REPLACEMENT:&str="minecraft:{dry.lower()}";\n')


def write_family_layout(java, stage, registrations):
    """Resolve each staged gate's original companion and unshielded part table."""
    from stage_gate_recovery import recovery_fields
    common=java/"common"
    enum=source(common/"blockstates/StargatePart.java")
    inherited=source(common/"blocks/stargate/AbstractStargateBlock.java")
    block_init=source(common/"init/BlockInit.java")
    branch=re.search(r"if\(smaller\)\s*\{([^}]+)\}\s*else\s*\{([^}]+)\}",enum)
    parts={field:(label,int(x),int(y)) for field,label,x,y in re.findall(
        r'\b([A-Z0-9_]+)\("([a-z0-9_]+)",\s*(-?\d+),\s*(-?\d+)\)',enum)}
    declarations, report=[], {}
    from stage_gate_variants import catalog,stage as stage_variants
    catalog_rows=catalog(java)
    stage_variants(java,stage)
    from stage_classic_upgrade import stage as stage_upgrade
    upgrade = stage_upgrade(java,stage)
    portals=[]
    alternate=[]
    for base,initializer in registrations.items():
        bound=re.search(r"new (Classic|Tollan|Universe|Pegasus|Andromeda)StargateBlock\(",initializer)
        if not bound:
            continue
        kind=bound[1]
        from stage_family_portal import generate
        generate(java,stage,kind,"sgjourney:"+base)
        if kind in ("Classic","Pegasus"):
            for name,(block,_,_,resource) in catalog_rows.items():
                if block!="sgjourney:"+base:continue
                key=name.split(":")[1]
                generate(java,stage,kind,block,(key,resource))
                alternate.append((name,key))
        portals.append(kind.lower())
        cls=source(common/f"blocks/stargate/{kind}StargateBlock.java")
        selected=re.search(r"return StargatePart\.(\w+_PARTS);",cls)
        default_table=re.search(r"return shielded \? StargatePart\.\w+ : StargatePart\.(\w+);",inherited)
        table=selected[1] if selected else default_table[1]
        constructor=re.search(r"\b"+table+r" = getParts\((true|false), (true|false)\);",enum)
        if not constructor or not branch or constructor[2]!="false":
            raise ValueError(f"Unknown gate layout {table}")
        selection=enum[:branch.start()]+branch[1 if constructor[1]=="true" else 2]+enum[branch.end():]
        ordered=[parts[field] for field in re.findall(r"parts\.add\((?:shielded\s*\?\s*\w+\s*:\s*)?(\w+)\);",selection)]
        field=re.search(r"return BlockInit\.(\w+)\.get\(\);",cls[cls.index(" getRing()"):])[1]
        ring=re.search(r"\b"+field+r'\s*=\s*BLOCKS.register\("([^"]+)"',block_init)[1]
        if ordered[0]!=("base",0,0) or len(set((x,y) for _,x,y in ordered))!=len(ordered):
            raise ValueError(f"Invalid {kind} footprint")
        fields=recovery_fields(java,kind+"StargateEntity")
        rows=", ".join(f'({json.dumps(label)}, {x}, {y})' for label,x,y in ordered[1:])
        declarations.append(f'    Family {{base:"sgjourney:{base}", ring:"sgjourney:{ring}", parts:&[{rows}], fields:&{json.dumps(fields)} }},')
        report[base]={"base":base,"ring":ring,"cells":len(ordered)}
        if kind=="Classic":report[base]["upgrade_crystal"]=upgrade
    destination=stage/"src/gate_layouts_generated.rs"
    water_rules=family_ring_water_rules(source(common/"blocks/stargate/AbstractStargateBaseBlock.java"),inherited)
    destination.write_text(water_rules+"use super::Family;\npub(super) static FAMILIES:&[Family]=&[\n"+"\n".join(declarations)+"\n];\n",encoding="utf-8")
    (stage/"src/family_portals_generated.rs").write_text(
        "".join(f'mod {p} {{ include!("{p}_portal_generated.rs"); }}\n' for p in [*portals,*[v for _,v in alternate]])
        +"pub(super) const ALTERNATES:&[(&str,PortalSpec)]=&["+ ",".join(f"({json.dumps(k)},{v}::SPEC)" for k,v in alternate)+"];\n"
        +"pub(super) const PROFILES: &[PortalSpec] = &["+ ",".join(f"{p}::SPEC" for p in portals)+"];\n",
        encoding="utf-8")
    return report
