"""Bake the original MovieChevronModel primary and every pose of the ordinary chevrons."""
import itertools
import json
import re
import runpy
from pathlib import Path
from PIL import Image
from stage_mesh import bake,source,expression
from stage_gate_models import gate_values


def table(java,assets,output,prefix,variant):
    root=java/"client/models/block_entity"
    read=lambda name:source(root/(name+".java"))
    generic=read("GenericStargateModel")
    chevron=read("GenericChevronModel")
    movie=read("MovieChevronModel")
    required=("MovieChevronModel.renderMovieChevronFront","isPrimaryChevronLowered(stargate, stargateVariant)",
              "isChevronClosed(stargate, stargateVariant, chevronNumber)")
    if any(term not in generic for term in required):
        raise ValueError("Upstream primary/secondary chevron render dispatch changed")
    values=gate_values(read("MilkyWayStargateModel"),read("AbstractStargateModel"),generic,chevron)
    for var,rhs in re.findall(r"static final (?:float|int) (\w+) = ([^;]+);",movie):
        values[var]=expression(rhs,values)
    lift=expression(re.search(r"stack\.translate\(0,\s*([^,]+),\s*0\)",generic)[1],values)
    geometry=runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))["chevron_mesh"]
    settings=variant["stargate_model"]
    combos=list(itertools.product((False,True),repeat=3))   # primary, raised, lowered
    spans=[];combined=[]
    for primary,raised,lowered in combos:
        mesh=list(geometry(chevron+"\n"+movie,values,lift,raised=raised,
            back=raised and settings.get("raise_back_chevrons",False),lowered=lowered,
            movie=primary and settings.get("movie_primary_chevron",False)))
        if not mesh:raise ValueError("Empty original movie-chevron mesh")
        spans.append((len(combined),len(mesh)));combined.extend(mesh)
    variants=[variant[key].split(":")[1] for key in ("texture","engaged_texture")]
    with Image.open(assets/variants[0]) as a,Image.open(assets/variants[1]) as b:
        base=a.convert("RGBA");lit=Image.alpha_composite(base,b.convert("RGBA"))
        tables=[bake(img,combined,output,group) for img,group in ((base,"base"),(lit,"lit"))]
    lines=[]
    for i,(start,n) in enumerate(spans):
        for engage,data in enumerate(tables):
            lines.append(f"const MESH_{i}_{engage}:&[crate::milky_way_generated::Face]=&["+
                         ",\n".join((face(prefix,row) for row in data[start:start+n]))+"];")
    lines.append("const MOVIE_FACES:[&[crate::milky_way_generated::Face];16]=["+
                 ",".join(f"MESH_{i}_{lit}" for i in range(8) for lit in range(2))+"];")
    return lines


def face(prefix,row):
    sprite,corners,tint=row
    return '('+json.dumps('sgjourney:'+prefix+'/'+sprite)+',['+','.join('['+','.join(f"{v:.7f}" for v in xyz)+']' for xyz in corners)+f'],{tint})'

def gate_body(java,assets,output,prefix,variant):
    funcs=runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))
    root=java/"client/models/block_entity"
    read=lambda name:source(root/(name+".java"))
    generic=read("GenericStargateModel")
    values=gate_values(read("MilkyWayStargateModel"),read("AbstractStargateModel"),generic,read("GenericChevronModel"))
    groups={}
    with Image.open(assets/variant["texture"].split(":",1)[1]) as img:
        for key,method in (("SHELL_FACES","renderOuterRing"),("RING_FACES","renderSymbolRing")):
            quads=funcs["rotating_quads"](next(funcs["methods"](generic,method)),values)
            groups[key]=bake(img.convert("RGBA"),list(quads),output,key.lower())
    rules=source(java/"common/block_entities/stargate/AbstractStargateEntity.java")
    anchor=int(re.search(r"centerPosition = mainBlockPos\.relative\(centerDirection,\s*(\d+)\)",rules)[1])
    offset=expression(re.search(r"VERTICAL_CENTER_STANDARD_HEIGHT\s*=\s*([^;]+);",rules)[1],{})
    groups["RECOVERY"]=funcs["recovery_faces"](groups,anchor+offset)
    lines=[f"const {key}:&[crate::milky_way_generated::Face]=&["+ ",\n".join(face(prefix,row) for row in faces)+"];" for key,faces in groups.items()]
    lines.append("pub(super) static BODY:super::super::GateBody=super::super::GateBody{shell:SHELL_FACES,ring:RING_FACES,recovery:RECOVERY,film:&FILM,other:&other::FILM};")
    return lines
