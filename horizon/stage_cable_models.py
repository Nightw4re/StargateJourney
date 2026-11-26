"""Bake the upstream cable's six Java quad branches into multipart OBJ models."""
from itertools import product
from pathlib import Path
import re

from stage_mesh import arguments, body, expression


def cable_model(path, assets):
    import json
    variants = json.loads(path.read_text(encoding="utf-8")).get("variants",{})
    if set(variants) != {""} or not isinstance(variants[""],dict):
        return None
    model = variants[""].get("model","")
    if not model.startswith("sgjourney:block/"):
        return None
    file = assets / ("models/"+model[10:]+".json")
    if not file.is_file():
        return None
    spec = json.loads(file.read_text(encoding="utf-8"))
    if spec.get("loader") != "sgjourney:cable_loader":
        return None
    return convert(path.stem,assets,model,spec)


def convert(name, assets, base_model, spec):
    root = assets.parents[2] / "java/net/povstalec/sgjourney"
    code = (root / "client/models/block/CableBakedModel.java").read_text(encoding="utf-8")
    block = (root / "common/blocks/tech/CableBlock.java").read_text(encoding="utf-8")
    client = next(root.rglob("ClientUtil.java")).read_text(encoding="utf-8")
    require = ("vec1, normal, uStart, vEnd","vec2, normal, uEnd, vEnd","vec3, normal, uEnd, vStart","vec4, normal, uStart, vStart")
    if not all(x in client for x in require) or "(1 - thickness) / 2" not in code:
        raise ValueError("Unsupported Java cable coordinate or UV mapping")
    pattern = r"16 / (\d+)F \* \(vStart \+ offset\)"
    rows = int(re.search(pattern,code)[1])
    if f"16 / {rows}F * (vEnd + offset)" not in code:
        raise ValueError("Unrecognized Java cable atlas")
    constants = {k:int(v) for k,v in re.findall(r"static final byte (\w+_OFFSET) = (\d+);",code)}
    bits = {k:int(n,2) for k,n in re.findall(r"if\((\w+) != CableBlock.ConnectorType.NONE\)\s*mask \|= 0b([01]+);",code)}
    if set(bits) != {"top","left","bottom","right"}:
        raise ValueError("Unrecognized Java cable face mask")
    names = dict(re.findall(r'\b(NONE|BLOCK|CABLE)\("([^"]+)"',block))
    if len(names) != 3:
        raise ValueError("Missing Java cable connector names")
    sizes = {"thickness":spec["thickness"], "sideSpace":(1-spec["thickness"])/2}
    point = {k:tuple(expression(v.strip(),sizes) for v in xyz.split(","))
             for k,xyz in re.findall(r"this\.(\w+) = new Vec3\(([^()]+)\);",code)}
    positions = re.findall(r"if\((\w+) != CableBlock.ConnectorType.NONE\)\s*\{\s*offset = \1 == CableBlock.ConnectorType.BLOCK \? (\w+) : (\w+);",code)
    if len(positions) != 6:
        raise ValueError("Unrecognized Java cable directions")
    out, multipart, inventory = {}, [], []
    def vector(text):
        m = re.fullmatch(r"(\w+)(?:\.(add|subtract)\((\w+)\))?",text)
        if not m:
            raise ValueError(f"Unsupported cable vertex {text}")
        a = point[m[1]]
        if m[2]:
            return tuple(x+(y if m[2]=="add" else -y) for x,y in zip(a,point[m[3]]))
        return a
    def quad(params,offset):
        xyz = [vector(s) for s in params[:4]]
        u,v,u2,v2 = [expression(x,sizes) for x in params[4:8]]
        return list(zip(xyz,[(u,1-(v2+offset)/rows),(u2,1-(v2+offset)/rows),(u2,1-(v+offset)/rows),(u,1-(v+offset)/rows)]))
    def emit(model,quads):
        obj = Path("models") / (model[10:]+".obj")
        lines = ["mtllib "+obj.with_suffix(".mtl").name, "usemtl cable"]
        for i,face in enumerate(quads):
            for (x,y,z),(u,v) in face:
                lines += [f"v {x:g} {y:g} {z:g}",f"vt {u:.9g} {v:.9g}"]
            lines.append("f "+" ".join(f"{n}/{n}" for n in range(1+i*4,5+i*4)))
        out[obj] = ("\n".join(lines)+"\n").encode()
        out[obj.with_suffix(".mtl")] = b"newmtl cable\nmap_Kd #cable\n"
        out[obj.with_suffix(".json")] = {"loader":"neoforge:obj","model":"sgjourney:"+obj.as_posix(),
            "textures":{"cable":spec["texture"],"particle":spec["particle_texture"]}}
    def apply(dir,tag,condition,quads):
        model = f"sgjourney:block/horizon/{name}/{dir}_{tag}"
        emit(model,quads)
        multipart.append({"when":condition,"apply":{"model":model}})
    for dir,joined,ordinary in positions:
        branch = re.search(r"if\("+dir+r" != CableBlock.ConnectorType.NONE\)\s*\{",code)
        inside,end = body(code,branch.end()-1)
        outputs = [list(arguments(call)) for call in re.findall(r"quads\.add\(bakeQuad\(sprite, (.*?)\)\);",inside)]
        if len(outputs)!=5 or not all(q[-1]=="offset" for q in outputs[:4]) or outputs[-1][-1] != "(byte) 0":
            raise ValueError("Unrecognized Java connected cable quads")
        for kind,offset in [("BLOCK",constants[joined]),("CABLE",constants[ordinary])]:
            quads = [quad(q,offset) for q in outputs[:4]]
            if kind == "BLOCK":
                quads.append(quad(outputs[-1],0))
            apply(dir,kind.lower(),{dir:names[kind]},quads)
        empty = re.match(r"\s*else\s+quads\.add\(bakeQuad\(sprite, (.*?)\)\);",code[end:])
        if not empty:
            raise ValueError("Missing Java uncovered cable face")
        face = list(arguments(empty[1]))
        adjacent = list(arguments(re.fullmatch(r"getOffset\(([^()]*)\)",face[-1])[1]))
        if len(adjacent) != 4 or len(set(adjacent))!=4:
            raise ValueError("Invalid Java cable mask")
        for mask in range(16):
            when = {dir:names["NONE"]}
            for adjacent_dir,flag in zip(adjacent,("top","left","bottom","right")):
                when[adjacent_dir] = names["BLOCK"]+"|"+names["CABLE"] if mask & bits[flag] else names["NONE"]
            quads = [quad(face,mask)]
            apply(dir,mask,when,quads)
            if mask == 0:
                inventory.extend(quads)
    emit(base_model,inventory)
    out[Path("blockstates") / (name+".json")] = {"multipart":multipart}
    for texture in [spec["texture"],spec["particle_texture"]]:
        if not texture.startswith("sgjourney:") or ".." in texture:
            raise ValueError("Invalid cable texture")
        rel = Path("textures") / (texture[10:]+".png")
        out[rel] = (assets / rel).read_bytes()
    init = (root / "common/init/BlockInit.java").read_text(encoding="utf-8")
    registered = re.search(r'registerBlock\(\s*"'+re.escape(name)+r'"\s*,\s*\(\)\s*->\s*new CableBlock\.(\w+)\(',init)
    if not registered:
        raise ValueError("Missing Java cable constructor for "+name)
    constructor = re.search(r'public '+registered[1]+r'\([^;{}]*\)\s*\{\s*super\(properties,\s*([.\d]+)\);',block)
    if not constructor:
        raise ValueError("Unknown Java cable collision thickness")
    collision_size = float(constructor[1])
    params = {"thickness":collision_size,"sideSpace":(1-collision_size)/2}
    boxes = {kind:[expression(v,params) for v in arguments(coords)]
             for kind,coords in re.findall(r'(\w+)Shape\(double thickness\)\s*\{[^{}]+?return Shapes.box\(([^)]+)\);',block)}
    required = ("state.getBlock() instanceof CableBlock","state.getBlock() == level.getBlockState(pos).getBlock() ? ConnectorType.CABLE : ConnectorType.NONE",
                "getCapability(Capabilities.EnergyStorage.BLOCK, otherPos, otherDirection)", "state.getValue(LightningRodBlock.FACING) == direction")
    if not all(s in block for s in required):
        raise ValueError("Unsupported Java cable connection test")
    directions = [d for d,_,_ in positions]
    domain = {d:set(names.values()) for d in directions}
    definitions = {"state_properties":{d:{"type":"enum","values":list(names.values())} for d in directions},
                   "default_state":{d:names["NONE"] for d in directions}}
    definitions["shapes"] = {"properties":directions,"values":{
        ",".join(values):[boxes["center"],*[boxes[d] for d,v in zip(directions,values) if v != names["NONE"]]]
        for values in product(names.values(),repeat=len(directions))}}
    definitions["state_properties"]["waterlogged"] = {"type":"boolean"}
    definitions["default_state"]["waterlogged"] = "false"
    return "minecraft:stone",domain,out,False,definitions
