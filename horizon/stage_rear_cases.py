"""Move stock switchable casing models into the client renderer, retaining source OBJ poses and UVs."""
import json
from pathlib import Path
from stage_gate_defaults import stock


def stage(java,assets,package):
    resources=package/"assets/sgjourney"
    choices=[]
    for kind in ("Andromeda","Pegasus"):
        base=kind.lower()+"_stargate"
        states=resources/"blockstates"/(base+".json")
        if not states.exists():continue  # Isolated Milky Way conversion has no family models.
        document=json.loads(states.read_text(encoding="utf-8"))
        alt=Path(stock(java,assets,kind,opposite=True)["texture"].split(":")[1])
        (resources/alt).parent.mkdir(parents=True,exist_ok=True)
        (resources/alt).write_bytes((assets/alt).read_bytes())
        atlas="sgjourney:"+alt.relative_to("textures").with_suffix("").as_posix()
        empty="sgjourney:block/"+base+"_client"
        original_states=None
        source_poses={}
        for key,entry in document["variants"].items():
            fields=dict(v.split("=") for v in key.split(","))
            if fields.get("skin","stock")!="stock":continue
            source_id=entry["model"]
            if source_id==empty:
                # Recreate the original state map on a repeated conversion, before rebinding.
                if original_states is None:
                    from stage_gate_models import gate_model
                    upstream=assets/"blockstates"/(base+".json")
                    output=gate_model(upstream,assets,f"new {kind}StargateBlock(")[2]
                    original_states=output[Path("blockstates")/upstream.name]["variants"]
                source_id=original_states[key]["model"]
            pose=fields["orientation"]
            assembled=fields["assembled"]=="true"
            if entry.get("x",0) or entry.get("uvlock",False):
                raise ValueError(f"Unsupported client casing transform in {base} {key}")
            record=source_poses.setdefault((pose,assembled),(source_id,{}))
            yaw=entry.get("y",0)
            if record[0]!=source_id or record[1].setdefault(fields["facing"],yaw)!=yaw:
                raise ValueError(f"Changed connection-state or facing-dependent casing in {base} {key}")
            entry["model"]=empty
        for (pose,assembled),(source_id,yaw) in source_poses.items():
            if set(yaw)!={"north","south","west","east"}:raise ValueError(f"Missing case orientation in {base}")
            path=resources/"models"/(source_id.split(":")[1]+".json")
            model=json.loads(path.read_text(encoding="utf-8"))
            if model.get("loader")!="neoforge:obj" or "atlas" not in model["textures"]:
                raise ValueError(f"Cannot rebind original casing {path}")
            alt_path=path.with_name(path.stem+"_rear_option.json")
            alt_path.write_text(json.dumps({**model,"textures":{**model["textures"],"atlas":atlas}}),encoding="utf-8")
            choices.append((base,pose,assembled,source_id,source_id+"_rear_option",yaw))
        if len(source_poses)!=6:raise ValueError(f"Changed source casing poses for {base}")
        path=resources/"models/block"/(base+"_client.json")
        path.write_text(json.dumps({"textures":{"particle":atlas},"elements":[]}),encoding="utf-8")
        states.write_text(json.dumps(document),encoding="utf-8")
    def row(r):
        base,pose,assembled,original,other,yaw=r
        rotations="&["+",".join(f'("{face}",{float(-angle)})' for face,angle in sorted(yaw.items()))+"]"
        return f'("sgjourney:{base}","{pose}",{str(assembled).lower()},["{original}","{other}"],{rotations})'
    (package/"src/rear_cases_generated.rs").write_text("const MODELS:&[(&str,&str,bool,[&str;2],&[(&str,f32)])]=&["+ ",".join(map(row,choices))+"];",encoding="utf-8")

def stock_idle_models(java,assets,package,shell,ring,chevron,count,angle):
    """Cache the idle client-selectable Milky Way body as the original atlas-mapped OBJ."""
    from stage_gate_models import rotate
    geometry=[*shell,*ring]
    for i in range(count):
        geometry.extend(rotate(chevron,-angle*i))
    root=package/"assets/sgjourney"
    folder=root/"models/block"
    folder.mkdir(parents=True,exist_ok=True)
    mesh=folder/"milky_way_client_idle.obj"
    lines=["mtllib milky_way_client_idle.mtl","usemtl atlas"]
    for i,(corners,uv) in enumerate(geometry):
        for j,(x,y,z) in enumerate(corners):
            lines.extend([f"v {x:.9g} {y:.9g} {z:.9g}",f"vt {uv[2*j]:.9g} {1-uv[2*j+1]:.9g}"])
        lines.append("f "+" ".join(f"{k}/{k}" for k in range(4*i+1,4*i+5)))
    mesh.write_text("\n".join(lines)+"\n",encoding="utf-8")
    mesh.with_suffix(".mtl").write_text("newmtl atlas\nmap_Kd #atlas\n",encoding="utf-8")
    ids=[]
    for inv in (False,True):
        material=stock(java,assets,"MilkyWay",opposite=inv)
        texture=Path(material["texture"].split(":")[1])
        out=root/texture;out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes((assets/texture).read_bytes())
        atlas="sgjourney:"+texture.relative_to("textures").with_suffix("").as_posix()
        path=mesh.with_name(mesh.stem+("_other" if inv else "")+".json")
        path.write_text(json.dumps({"loader":"neoforge:obj","model":"sgjourney:models/block/"+mesh.name,"textures":{"atlas":atlas,"particle":atlas}}),encoding="utf-8")
        ids.append("sgjourney:block/"+path.stem)
    return ids
