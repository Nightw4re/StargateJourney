"""Convert itemless companion blocks and Java voxel shape tables from BlockInit."""
import argparse
import itertools
import json
import re
from pathlib import Path

from stage_assets import read_json, write_json
from stage_mesh import expression, source


def geometry(provider,width,offset):
    numbers={"width":width,"horizontalOffset":offset}
    provider=provider.split("public static VoxelShape getShapeFromArray")[0]
    for name,expr in re.findall(r'\bdouble (\w+) = ([^;]+);',provider):
        numbers[name]=expression(expr,numbers)
    boxes={}
    for name,method,args in re.findall(r'\b(\w+)\s*=\s*(Block\.box|Shapes\.or)\(([^();]*)\);',provider):
        if method=="Block.box":
            boxes[name]=[[expression(s,numbers)/16 for s in args.split(",")]]
        else:
            boxes[name]=[box for child in args.split(",") for box in boxes[child.strip()]]
    rows=dict(re.findall(r'VoxelShape\[\] (\w+) = \{([^{}]+)\};',provider))
    profiles={}
    for name,table in re.findall(r'\b(\w+)\s*=\s*new VoxelShape\[\]\[\]\s*\{([\s\S]*?)\};',provider):
        options=[]
        for row in re.findall(r'\{[^{}]+\}|\w+',table):
            options.append([boxes[b.strip()] for b in rows.get(row,row.strip("{}")).split(",")])
        if len(options)!=3:raise ValueError(f"Unexpected orientation table {name}")
        profiles[name]=options
    return profiles


def families(code, progress):
    rows={}
    selections=re.findall(r'(?:case\s+([\w,\s]+)|\b(default))\s*->\s*VoxelShapeProvider.getShapeFromArray\(([\s\S]*?),\s*direction,\s*orientation\);',code)
    for names,default,expr in selections:
        expr=re.sub(r'\s+','',expr).replace("shapeProvider.","")
        expr=re.sub(r'shieldingState\.isAfter\(ShieldingState\.(\w+)\)',lambda m:str(progress[None]>progress[m[1]]),expr)
        while "?" in expr:
            expr_next=re.sub(r'\(?(True|False)\?(\w+):(\w+)\)?',lambda m:m[2] if m[1]=="True" else m[3],expr)
            if expr_next==expr:raise ValueError(f"Unknown shielding shape predicate {expr}")
            expr=expr_next
        if not re.fullmatch(r'\w+',expr):raise ValueError(f"Invalid shape family {expr}")
        for name in (names or default).split(","): rows[name.strip()]=expr
    if "default" not in rows:raise ValueError("Unrecognized Java part switch")
    return rows


def stage(project,out):
    root=project/"src/main/java/net/povstalec/sgjourney/common"
    java=root/"blocks/stargate"
    registry=source(root/"init/BlockInit.java")
    registrations=re.findall(r'DeferredBlock<(\w+(?:RingBlock|ShieldingBlock))>\s+\w+\s*=\s*BLOCKS.register\("([^"]+)",\s*\(\) -> new (\w+)\(([\s\S]+?)\)\);',registry)
    provider=source(root/"misc/VoxelShapeProvider.java")
    orientation=dict((label,int(i)) for label,i in re.findall(r'\w+\("([^"]+)",\s*(\d+),',source(root/"blockstates/Orientation.java")))
    faces=["south","west","north","east"]
    shields=source(root/"blockstates/ShieldingState.java")
    stages={k:(name,int(n)) for k,name,n in re.findall(r'(\w+)\("([^"]+)",\s*\(short\) (\d+)\)',shields)}
    if "return this.progress > other.progress;" not in shields:raise ValueError("Changed shield progress comparison")
    report={}
    generated={}
    for cls,id,ctor,init in registrations:
        if cls!=ctor:raise ValueError(f"Unexpected constructor for {id}")
        if id=="milky_way_ring":continue  # The active MW controller owns its runtime state schema.
        shield=cls.endswith("ShieldingBlock")
        state_file="ShieldingPart" if shield else "StargatePart"
        enum=source(root/f"blockstates/{state_file}.java")
        parts=dict(re.findall(r'(\w+)\("([^"]+)",\s*-?\d+,\s*-?\d+',enum))
        java_cls=source((java/"shielding" if shield else java)/(cls+".java"))
        if shield:
            if "GenericShieldingBlock"!=cls:raise ValueError(f"Unknown shielding shape source: {cls}")
            args=re.search(r', ([\d.]+)D, ([\d.]+)D$',init) or re.search(r'this\(properties, ([\d.]+)D, ([\d.]+)D\)',java_cls)
            code=source(java/"shielding/AbstractShieldingBlock.java")
            key="shielding_part"
        else:
            args=re.search(r'super\(properties, ([\d.]+)D, ([\d.]+)D\)',java_cls)
            code=java_cls if "getShapeFromArray(" in java_cls else source(java/"AbstractStargateRingBlock.java")
            key="stargate_part"
        if not args:raise ValueError(f"Unknown shape width for {id}")
        width,offset=map(float,args.groups())
        props=source(java/"shielding/AbstractShieldingBlock.java" if shield else java/"AbstractStargateBlock.java")
        defaults={field:val.lower() for field,val in re.findall(r'\.setValue\((FACING|ORIENTATION|PART|SHIELDING_STATE),\s*\w+\.(\w+)\)',props)}
        default={"facing":defaults["FACING"],"orientation":defaults["ORIENTATION"],key:defaults["PART"],"waterlogged":"false"}
        enum_prop=lambda vals:{"type":"enum","values":list(vals)}
        state={"facing":enum_prop(faces),"orientation":enum_prop(orientation),key:enum_prop(parts.values()),"waterlogged":{"type":"boolean"}}
        names=["facing","orientation",key]
        if shield:
            names.append("shielding_state");state[names[-1]]=enum_prop(v[0] for v in stages.values())
            default[names[-1]]=defaults["SHIELDING_STATE"]
        strength=re.search(r'\.strength\(([\d.]+)F,\s*([\d.]+)F\)',init)
        if not strength:raise ValueError(f"No source strength for {id}")
        props_out={"render_shape":"INVISIBLE","occludes":False,"push_reaction":"IMMOVEABLE",
                   "hardness":float(strength[1]),"explosion_resistance":float(strength[2]),"requires_tool":False}
        signature=(code,width,offset,shield)
        if signature not in generated:
            shape=geometry(provider,width,offset)
            values={}
            for mode in stages if shield else [None]:
                progress={k:n for k,(_,n) in stages.items()}
                progress[None]=stages[mode][1] if shield else 0
                choice=families(code,progress)
                for (part,label),(orient,i),face in itertools.product(parts.items(),orientation.items(),faces):
                    family=choice.get(part,choice["default"])
                    variants=shape[family][i]
                    coords=[face,orient,label]
                    if shield:coords.append(stages[mode][0])
                    values[",".join(coords)]=variants[faces.index(face)%len(variants)]
            generated[signature]=values
        doc={"template":"minecraft:iron_block","item":False,"properties":props_out,"state_properties":state,
             "default_state":default,"shapes":{"properties":names,"values":generated[signature]}}
        # Compact large voxel state tables so rebuilding doesn't spend time indenting each vertex.
        path=out/f"data/sgjourney/horizon/block/{id}.json"
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(doc,separators=(",",":"))+"\n",encoding="utf-8")
        write_json(out/f"data/sgjourney/loot_table/blocks/{id}.json",{"type":"minecraft:block","pools":[]})
        report["sgjourney:"+id]=len(generated[signature])
    if not report:raise ValueError("No internal gate blocks discovered")
    lifecycle = {
        "test": "test_stage_family_lifecycle.FamilyLifecycle.test_generated_families_assemble_rollback_retry_and_harvest",
        "scope": "Headless in-memory host; production placement, cleanup, harvest and redstone callbacks.",
        "assembly": "Five Java family layouts in three orientations: blocked preflight, mid-write rollback, successful second placement, base and ring harvest, owner item and saved components, interrupted cleanup and retry.",
        "redstone": "Classic and Universe capture strength 15 and release on the four original ring corners with and without shielding. The other three non-Milky-Way families have no original manual rotation input.",
    }
    return {"shapeVariants":report,"family_lifecycle":lifecycle,"waterlogging":{"placement":"All six gate bases and companion cells sample the original per-position fluid predicate. Assembly preserves wet flags and disassembly restores water at wet companion positions.","client":"Horizon recognizes waterlogged=true in the client fluid-state table."},"deferred_runtime":["NeoForge computer-interface subscribers to stargate rotation and chevron events require an equivalent external computer integration",
            "cross-world transit of entity types the host cannot enumerate or transfer","Per-cell cover collision depends on the owning gate cover geometry.","Authoritative neighbor fluid reads still use the dry template fluid columns for wet gate states. Scheduling a fluid tick alone cannot reproduce Java getFluidState."]}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage",type=Path,required=True);p.add_argument("--report",type=Path,required=True)
    args=p.parse_args();report=read_json(args.report)
    from stage_iris import stage as iris
    project=Path(__file__).resolve().parents[1]
    if "internal_gate_blocks" not in report:
        report["internal_gate_blocks"]=stage(project,args.stage)
    report["milky_way_iris"]=iris(project,args.stage)
    from stage_kawoosh_blocks import stage as block_pulse
    report["kawoosh_blocks"]=block_pulse(project,args.stage)
    registered={name.split(":")[1] for name in report["internal_gate_blocks"]["shapeVariants"]}
    report["deferred_block_ids"]=[id for id in report.get("deferred_block_ids",[]) if id not in registered]
    write_json(args.report,report)

