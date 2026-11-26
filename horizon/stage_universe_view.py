"""Generate both Universe ring poses consumed by the original onlyFrontRotates option."""
import json
import re
import shutil

from stage_gate_models import gate_mesh
from stage_mesh import bake, source


def option(java):
    variant=source(java/"client/resourcepack/stargate_variant/UniverseStargateVariant.java")
    match=re.search(r'if\(onlyFrontRotates != null\)\s*return onlyFrontRotates;\s*return ClientStargateConfig\.(\w+)\.get\(\);',variant)
    code=re.search(r'Codec.BOOL.optionalFieldOf\((\w+)\).forGetter\(variant -> Optional.ofNullable\(variant.onlyFrontRotates\)\)',variant)
    if not match or not code:
        raise ValueError("Review UniverseStargateVariant.onlyFrontRotates precedence and codec")
    key=re.search(r'String '+code[1]+r' = "([^"]+)"',variant)
    return key[1],match[1]


def append_faces(lines, group, rows, prefix):
    if not rows:
        raise ValueError("Empty Universe "+group)
    faces=[]
    for sprite,corners,tint in rows:
        xyz=", ".join("["+",".join(f"{v:.7f}" for v in point)+"]" for point in corners)
        faces.append(f'("sgjourney:{prefix}/{sprite}", [{xyz}], {tint})')
    lines.append(f"const {group.upper()}: &[crate::milky_way_generated::Face] = &["+",\n".join(faces)+"];")


def ring_views(java, image, side, output, prefix):
    group=f"ring_{side}"
    full=list(gate_mesh(java,"Universe",group,False))
    split=list(gate_mesh(java,"Universe",group,True))
    if len(split)<=len(full):
        raise ValueError("Review Universe ring split faces for "+side)
    # Bake the union in one pass so identical source UV quads share the same PNG.
    rows=bake(image,full+split,output,group)
    result=[]
    append_faces(result,group,rows[:len(full)],prefix)
    append_faces(result,group+"_split",rows[len(full):],prefix)
    return result


def publish(java, assets, package):
    entity=source(java/"common/block_entities/stargate/UniverseStargateEntity.java")
    model=source(java/"client/models/block_entity/UniverseStargateModel.java")
    if "return ClientStargateVariants.getUniverseStargateVariant(stargate.defaultVariant());" not in model:
        raise ValueError("Review Universe default client variant selection")
    name=re.search(r'super\(BlockEntityInit\.\w+\.get\(\),\s*StargateInit\.\w+\.get\(\),\s*StargateJourney\.sgjourneyLocation\("([^"]+)"\)',entity)[1]
    loader=source(java/"client/resourcepack/ResourcepackReloadListener.java")
    path=re.search(r'String STARGATE_VARIANT = "([^"]+)"',loader)[1]
    family=re.search(r'String UNIVERSE = "([^"]+)"',loader)[1]
    if "addUniverseStargateVariant(shortenPath(location, UNIVERSE), element)" not in loader:
        raise ValueError("Review Universe client variant listener")
    ns=assets.name
    resource=assets/ns/path/family/(name+".json")
    target=package/"assets"/ns/resource.relative_to(assets)
    target.parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(resource,target)
    flag,_=option(java)
    profile=json.dumps(json.loads(resource.read_bytes()),separators=(",",":"))
    (package/"src/universe_view_generated.rs").write_text(
        "pub(super) const ID:&str="+json.dumps(f"{ns}:{family}/{name}")+";\n"
        +"const FIELD:&str="+json.dumps(flag)+";\n"
        +"const SOURCE:&str="+json.dumps(profile)+";\n",encoding="utf-8")
