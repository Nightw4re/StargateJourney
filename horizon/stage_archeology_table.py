"""Apply the registered archaeology table's Java shape, placement and sound rules."""
import re

from stage_assets import read_json,write_json
from stage_mesh import source
from stage_machine_harvest import method


def stage(java,pack):
    common=java/"common"
    definition=source(common/"blocks/ArcheologyTableBlock.java")
    reg=source(common/"init/BlockInit.java")
    ns=re.search(r'\bMODID\s*=\s*"([^"]+)"',source(java/"StargateJourney.java"))[1]
    records=re.findall(r'registerBlock\("([^"]+)",\s*\(\)\s*->\s*new ArcheologyTableBlock\(([^;]+);',reg)
    if not records:raise ValueError("Missing original archeology table")
    rules={"getStateForPlacement":"returnthis.defaultBlockState().setValue(FACING,context.getHorizontalDirection().getOpposite());",
           "propagatesSkylightDown":"returntrue;",
           "rotate":"returnstate.setValue(FACING,rotation.rotate(state.getValue(FACING)));",
           "mirror":"returnstate.rotate(mirror.getRotation(state.getValue(FACING)));"}
    if any(method(definition,name)!=rule for name,rule in rules.items()) or re.search(r'\bgetCollisionShape\s*\(',definition):
        raise ValueError("Changed Java archaeology table placement or collision behavior")
    shape=re.fullmatch(r'return(\w+);',method(definition,"getShape"))
    if not shape:raise ValueError("Changed Java archaeology table outline")
    declarations=dict(re.findall(r'\bVoxelShape\s+(\w+)\s*=\s*(?:Block|Shapes)\.(box\([^;)]+\)|or\([^;]+\))\s*;',definition))
    def boxes(name,ancestors=()):
        if name in ancestors or name not in declarations:raise ValueError(f"Invalid table shape {name}")
        expr=declarations[name]
        body=expr[expr.index("(")+1:-1].split(",")
        if expr.startswith("or("):
            return [box for part in body for box in boxes(part.strip(),(*ancestors,name))]
        coords=[float(n.strip().rstrip("DdFf"))/16 for n in body]
        if len(coords)!=6 or any(not 0<=lo<hi<=1 for lo,hi in zip(coords[:3],coords[3:])):
            raise ValueError(f"Unsupported table bounds {expr}")
        return [coords]
    result=boxes(shape[1])
    report={}
    for item,registration in records:
        if not re.search(r'\.sound\(SoundType.WOOD\)',registration) or ".noOcclusion()" not in registration:
            raise ValueError("Changed archaeology table sound or occlusion")
        path=pack/f"data/{ns}/horizon/block/{item}.json"
        data=read_json(path)
        if data.get("template")!="minecraft:white_glazed_terracotta" or data.get("default_state",{}).get("facing")!="north":
            raise ValueError("Missing archaeology table's horizontal placement template")
        data.setdefault("properties",{}).update({"sounds":"minecraft:oak_planks","occludes":False})
        data["shapes"]={"default":result}
        data["collision_shapes"]={"default":result}
        write_json(path,data)
        report[ns+":"+item]={"original_collision_boxes":len(result)}
    return report
