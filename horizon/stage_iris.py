"""Convert the Milky Way iris states, upgrade items, controls and animated blade textures."""
import json
import re
from pathlib import Path
from PIL import Image, ImageDraw

from stage_assets import read_json, write_json, stage_sounds, stage_translations
from stage_mesh import source,expression
from stage_symbol_paper import match


def shielded_corners(root,out):
    from stage_internal_gate_blocks import geometry,families
    ring=root/"blocks/stargate"
    layout=source(root/"blockstates/StargatePart.java")
    labels={k:(n,int(x),int(y)) for k,n,x,y in re.findall(r'(\w+)\("(\w+)", (-?\d+), (-?\d+)\)',layout)}
    pairs=re.findall(r'parts.add\(shielded \? (\w+) : (\w+)\);',layout)
    if not pairs or "getParts(shieldingState != ShieldingState.OPEN)" not in source(ring/"AbstractStargateBaseBlock.java"):
        raise ValueError("Unrecognized Java shielded gate layout")
    args=re.search(r'super\(properties, ([\d.]+)D, ([\d.]+)D\)',source(ring/"MilkyWayStargateRingBlock.java"))
    shapes=geometry(source(root/"misc/VoxelShapeProvider.java"),*map(float,args.groups()))
    orientations = re.findall(r'\w+\("(\w+)", (\d+),',source(root/"blockstates/Orientation.java"))
    choices=families(source(ring/"AbstractStargateRingBlock.java"),{})
    path=out/"data/sgjourney/horizon/block/milky_way_ring.json"
    doc=read_json(path)
    names=doc["state_properties"]["stargate_part"]["values"]
    table=doc["shapes"]["values"]
    corners=[]
    for shield,normal in pairs:
        name,x,y=labels[shield]
        base=labels[normal][0]
        if labels[normal][1:]!=(x,y) or base not in names:raise ValueError("Invalid shielded corner "+base)
        if name not in names:names.append(name)
        for orientation,index in orientations:
            variants=shapes[choices[shield]][int(index)]
            for i,face in enumerate(("south","west","north","east")):
                table[f"{face},{orientation},{name}"]=variants[i%len(variants)]
        corners.append(f'("{base}","{name}",{x},{y})')
    write_json(path,doc)
    return "pub const CORNERS:&[(&str,&str,i32,i32)]=&["+",".join(corners)+"];"

def iris_families(root, registry):
    members = dict(re.findall(r'DeferredBlock<\w+>\s+(\w+)\s*=\s*BLOCKS.register\("([^"]+)"', registry))
    bases = re.findall(r'DeferredBlock<(\w+)>\s+\w+\s*=\s*registerStargateBlock\("([^"]+)"', registry)
    result = []
    for cls, base in bases:
        block = source(root/"common/blocks/stargate"/(cls+".java"))
        shield = match(block,r'getIris\(\)\s*\{\s*return (null|BlockInit\.\w+\.get\(\));')
        if shield == "null":
            continue
        ring = match(block,r'getRing\(\)\s*\{\s*return BlockInit\.(\w+)\.get\(\);')
        renderer = source(root/"client/render/block_entity/stargate"/(cls.replace("Block","Renderer")+".java"))
        opened, angle = re.search(r'super\(context, new \w+\(\), [\d.]+F, (true|false), ([\d.]+)F\)',renderer).groups()
        if "irisModel.renderIris(" not in renderer:
            raise ValueError("Expected a source iris renderer for "+cls)
        result.append(("sgjourney:"+base,"sgjourney:"+members[ring],"sgjourney:"+members[shield.split(".")[1]],opened,float(angle)))
    if not result:
        raise ValueError("No source iris families found")
    return result


def stage(project,out):
    root=project/"src/main/java/net/povstalec/sgjourney"
    j=root/"common"
    assets=project/"src/main/resources/assets/sgjourney"
    pack=out/"assets/sgjourney"
    read=lambda path:source(j/path)
    cfg=read("config/CommonIrisConfig.java")
    info=read("sgjourney/info/IrisInfo.java")
    item=read("items/StargateIrisItem.java")
    tags=read("init/DataComponentInit.java")
    states=read("blockstates/ShieldingState.java")
    parts=read("blockstates/ShieldingPart.java")
    mode=read("blockstates/InterfaceMode.java")
    q=json.dumps
    permission=match(read("config/CommonPermissionConfig.java"),r'protected_stargate_permissions",\s*(\d+),')
    lines=[f"pub const PROTECTED_PERMISSION:u8={permission};",shielded_corners(j,out)]
    def const(name,v):lines.append(f'pub const {name}:&str={q(v)};')
    for field in ["IRIS_PROGRESS","OLD_IRIS_PROGRESS","IRIS_INVENTORY","IRIS_MOTION"]:
        const(field,match(info,field+r' = "([^"]+)"'))
    for field in ["IRIS_DURABILITY","IRIS_TEXTURE"]:
        const(field,"sgjourney:"+match(tags,field+r' = register\("([^"]+)"'))
    family_rows=iris_families(root,read("init/BlockInit.java"))
    lines.append("pub const IRIS_FAMILIES:&[(&str,&str,&str,bool,f32)]=&["+ ",".join(
        f"({q(base)},{q(ring)},{q(shield)},{visible},{angle})" for base,ring,shield,visible,angle in family_rows)+"];")
    const("RESIST","sgjourney:"+match(read("init/TagInit.java"),r'IRIS_RESISTANT = tag\("([^"]+)"'))
    const("NO_DAMAGE","sgjourney:"+match(read("init/TagInit.java"),r'NO_IRIS_DAMAGE = tag\("([^"]+)"'))
    sound=source(root/"client/sound/SoundAccess.java")
    volume=match(sound,r'GenericStargateSound\(stargate, SoundInit.IRIS_THUD.get\(\), ([\d.]+)F\)')
    lines.append(f"pub const THUD_VOLUME:f32={volume};")
    motion=read("block_entities/tech_interface/AbstractInterfaceEntity.java")
    maximum=int(match(states,r'MAX_PROGRESS = (\d+);'))
    steps={k:(n,int(v)) for k,n,v in re.findall(r'(\w+)\("([^"]+)",\s*\(short\) (\d+)\)',states)}
    motion_ids={name:(idx,int(value)) for idx,(name,value) in enumerate(re.findall(r'(\w+)\(IrisMotionType\.\w+, (?:true|false), \(byte\) (-?\d+)\)',info))}
    for name in ["IDLE","OPENING_REDSTONE","CLOSING_REDSTONE"]:
        lines.append(f"pub const {name}:i8={motion_ids[name][0]};")
    lines.append("pub const MOTIONS:&[i16]=&["+",".join(str(v) for _,v in motion_ids.values())+"];")
    for snippet in ["irisProgress = ShieldingState.MAX_PROGRESS","irisProgress += irisMotion.value","return hasIris() && this.irisProgress == ShieldingState.MAX_PROGRESS"]:
        if snippet not in info:raise ValueError(f"Changed iris motion rule: {snippet}")
    lines.append(f"pub const MAX:i16={maximum};")
    lines.append("pub const STAGES:&[(&str,i16)]=&["+",".join(f'({q(n)},{v})' for n,v in steps.values())+"];")
    low,high=re.search(r'signalStrength > 0 && signalStrength <= (\d+)[\s\S]*?signalStrength >= (\d+) && signalStrength <= 15',motion).groups()
    if int(low)+1!=int(high):raise ValueError("Changed redstone iris signal thresholds")
    lines.append(f"pub fn signal(n:i32)->i8{{match n{{1..={low}=>CLOSING_REDSTONE,{high}..=15=>OPENING_REDSTONE,_=>IDLE}}}}")
    cells=re.findall(r'\w+\("([^"]+)", (-?\d+), (-?\d+), ShieldingState\.(\w+)\)',parts)
    lines.append("pub const CELLS:&[(&str,i32,i32,i16)]=&["+",".join(f'({q(n)},{x},{y},{steps[s][1]})' for n,x,y,s in cells)+"];")
    strength=match(cfg,r'"server.iris_breaking_strength", ([\d.]+)')
    lines.append(f"pub const STRENGTH:f32={strength};")
    ignore=match(cfg,r'"server.creative_ignores_iris", (true|false)')
    lines.append(f"pub const CREATIVE_PASS:bool={ignore};")
    defs=read("init/ItemInit.java")
    items=re.findall(r'DeferredItem<StargateIrisItem>\s+\w+ = ITEMS.register\("([^"]+)",\s*\(\) -> new StargateIrisItem\([^,]+, StargateIrisItem\.(\w+), \(\) -> CommonIrisConfig\.(\w+).get',defs)
    if len(items)!=defs.count("DeferredItem<StargateIrisItem>"):raise ValueError("Unrecognized iris registration")
    model=source(root/"client/models/block_entity/IrisModel.java")
    nums={}
    for key,val in re.findall(r'(?:public|private) static final (?:float|int) (\w+) = ([^;]+);',model):
        nums[key]=expression(val.replace("(float)",""),nums)
    for src,key in [("IRIS_BLADE_WIDTH","WIDTH"),("IRIS_BLADE_LENGTH","LENGTH"),("OFFSET","OFFSET"),("IRIS_ROTATE_DEGREES","TWIST"),("DEGREES","DEGREES")]:
        lines.append(f"pub const {key}:f32={float(nums[src])};")
    steps_uv=re.search(r'float uAddition = (\d+) \* \(j % (\d+)\).*?float vAddition = (\d+) \* \(j / (\d+)\)',model,re.S)
    du,cols,dv,rows=map(int,steps_uv.groups())
    iris=[]
    for name,texture,config in items:
        path=match(item,texture+r' = StargateJourney.sgjourneyLocation\("([^"]+)"')
        uses=int(match(cfg,'"server.'+config+r'", ([\d_]+)').replace("_",""))
        dest=pack/f"textures/block/iris/{name}"
        dest.mkdir(parents=True,exist_ok=True)
        frames=[]
        with Image.open(assets/path) as atlas:
            for i in range(int(nums["TOTAL_SIDES"])):
                x,y=(i%cols)*du,(i//rows)*dv
                tile=atlas.crop((x,y,x+du,y+dv)).convert("RGBA")
                alpha=tile.getchannel("A")
                mask=Image.new("L",tile.size)
                ImageDraw.Draw(mask).polygon([(0,dv),(du/2,0),(du,dv)],fill=255)
                import PIL.ImageChops
                tile.putalpha(PIL.ImageChops.multiply(alpha,mask))
                tile.save(dest/f"{i}.png")
                frames.append(f"sgjourney:block/iris/{name}/{i}")
        iris.append(f'("sgjourney:{name}",{uses},&['+",".join(map(q,frames))+"])")
    lines.append("pub const ITEMS:&[(&str,i32,&[&str])]=&["+",".join(iris)+"];")
    registry=read("init/BlockInit.java")
    interfaces=re.findall(r'DeferredBlock<(\w+InterfaceBlock)>\s+\w+ = registerInterfaceBlock\("([^"]+)"',registry)
    mode_rows=re.findall(r'^\s*(\w+)\("([^"]+)", Component.translatable\("([^"]+)"',mode,re.M)
    next_rows=re.findall(r'case (\w+) -> ([\w ?:=]+);',mode.split("public InterfaceMode next")[1].split("public InterfaceMode previous")[0])
    ids={k:n for k,n,_ in mode_rows}
    interface=read("blocks/tech_interface/AbstractInterfaceBlock.java")
    switch=re.search(r'public int comparatorOutput\([^}]+',interface)[0]
    getters={"getRingSegmentOutput":"Segment","getRotationOutput":"Symbol","getChevronOutput":"Chevrons",
             "getConnectionOutput":"Connection","getIrisOutput":"Iris"}
    modes=[(ids[key],getters[getter]) for key,getter in re.findall(r'^\s*case (\w+) -> (\w+)\(blockEntity\);',switch,re.M)]
    if len(modes)!=len(getters):raise ValueError("Changed interface comparator mode dispatch")
    output=["pub(super) fn mode(name:&str)->Mode{match name{"]
    output.extend(f'{q(name)}=>Mode::{method},' for name,method in modes)
    output.extend(["_=>Mode::Off,}}","pub(super) fn source_profile(id:&str)->Option<Family>{match id{"])
    entity_defs=dict(re.findall(r'DeferredBlock<(\w+StargateBlock)>\s+\w+\s*=\s*registerStargateBlock\("([^"]+)"',registry))
    for cls,base in entity_defs.items():
        entity=read("block_entities/stargate/"+cls.replace("Block","Entity")+".java")
        if "extends StopMotionStargateEntity<" in entity:
            kind="Stop"
        elif "extends RotatingStargateEntity<" in entity:
            kind="Universe" if "InterfaceSignalRules.universeSegment(" in entity else "Rotating"
        elif "extends AbstractStargateEntity<" in entity:
            continue
        else:raise ValueError("Unknown redstone family "+cls)
        count=int(match(entity,r'TOTAL_SYMBOLS = (\d+)'))
        units=int(match(entity,r'MAX_ROTATION = (\d+)')) if kind=="Universe" else 0
        third=units//int(match(entity,r'ROTATION_THIRD\s*=\s*MAX_ROTATION\s*/\s*(\d+);')) if kind=="Universe" else None
        output.append(f'"sgjourney:{base}"=>Some(Family::{kind}('+str(third if third is not None else count)+')),')
    segments=int(match(read("block_entities/stargate/AbstractStargateEntity.java"),r'int SEGMENTS = (\d+)'))
    output.extend(["_=>None,}}",f"const SEGMENTS:i32={segments};"])
    (out/"src/interface_comparator_generated.rs").write_text("\n".join(output)+"\n",encoding="utf-8")
    lines.append("pub fn next(mode:&str,advanced:bool)->&'static str {match mode {")
    for before,after in next_rows:
        if "?" in after:
            a,b=re.search(r'isAdvanced \? (\w+) : (\w+)',after).groups()
            value=f"if advanced {{{q(ids[a])}}} else {{{q(ids[b])}}}"
        else:value=q(ids[after])
        lines.append(f"{q(ids[before])}=>{value},")
    lines.append('_=>"off" } }')
    lines.append("pub const INTERFACES:&[(&str,bool)]=&["+",".join(f'("sgjourney:{name}",{str(cls=="AdvancedCrystalInterfaceBlock").lower()})' for cls,name in interfaces)+"];")
    for _,name in interfaces:
        path=out/f"data/sgjourney/horizon/block/{name}.json"
        descriptor=read_json(path)
        descriptor.setdefault("state_properties",{}).update({"facing":{"type":"enum","values":["north","east","south","west","up","down"]},"mode":{"type":"enum","values":list(ids.values())},"update":{"type":"boolean"}})
        descriptor.setdefault("default_state",{}).update({"facing":"north","mode":"off","update":"false"})
        write_json(path,descriptor)
    stage_sounds(assets,pack,["sgjourney:iris_thud"])
    stage_translations(assets,pack,[key for _,_,key in mode_rows]+["message.sgjourney.stargate.error.iris","block.sgjourney.interface.mode","block.sgjourney.protected_permissions","message.sgjourney.stargate.error.already_has_iris"])
    (out/"src/iris_generated.rs").write_text("\n".join(lines)+"\n",encoding="utf-8")
    return {"items":[v[0] for v in items],"shieldCells":len(cells),"bladeCount":int(nums["TOTAL_SIDES"]),"gateFamilies":{base:shield for base,_,shield,_,_ in family_rows},"controlModes":ids,"comparatorModes":dict(modes)}

