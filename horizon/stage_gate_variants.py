"""Resolve the upstream server registry through its original family-specific client resources."""
import json
import re
from pathlib import Path
from stage_mesh import source


def catalog(java):
    code=source(java/"common/sgjourney/StargateVariant.java")
    registry=re.search(r'STARGATE_VARIANT_LOCATION = StargateJourney.sgjourneyLocation\("([^"]+)"\)',code)[1]
    fields=re.findall(r'ResourceLocation.CODEC.fieldOf\("([^"]+)"\)',code)
    if len(fields)!=2:
        raise ValueError("Review StargateVariant codec")
    blocks=dict(re.findall(r'ResourceLocation (\w+_STARGATE) = StargateJourney.sgjourneyLocation\("([^"]+)"\)',code))
    families={blocks[block]:family for block,family in re.findall(r'baseStargate.equals\((\w+)\)\)\s*return "([^"]+)"',code)}
    res=java.parents[3]/"resources"
    out={}
    for domain in sorted((res/"data").iterdir()):
        root=domain/"sgjourney"/registry
        for path in sorted(root.rglob("*.json")):
            record=json.loads(path.read_text())
            block,client=[record[k] for k in fields];family=families[block.split(":")[1]]
            ns,name=client.split(":")
            doc=res/"assets"/ns/"sgjourney"/registry/family/(name+".json")
            row=domain.name+":"+path.relative_to(root).with_suffix("").as_posix()
            out[row]=(block,client,family,doc)
    return out


def stage(java,package):
    records=catalog(java)
    from stage_variant_reload import stage as stage_client_reload
    stage_client_reload(java,package,records)
    rows=[]
    for name,(gate,client,family,path) in records.items():
        if not path.is_file(): raise ValueError(f"Missing client variant {name}: {path}")
        rows.append("("+",".join(map(json.dumps,(name,gate,client)))+")")
    init=source(java/"common/init/ItemInit.java")
    item=re.search(r'STARGATE_VARIANT_CRYSTAL = ITEMS.register\("([^"]+)"',init)[1]
    main=source(java/"StargateJourney.java")
    empty=re.search(r'EMPTY_LOCATION = sgjourneyLocation\("([^"]+)"\)',main)[1]
    comp=source(java/"common/init/DataComponentInit.java")
    key=re.search(r'STARGATE_VARIANT = register\("([^"]+)"',comp)[1]
    tags=source(java/"common/block_entities/stargate/AbstractStargateEntity.java")
    tag=re.search(r'String VARIANT = "([^"]+)"',tags)[1]
    tabs=source(java/"common/init/TabInit.java").split("items.accept(StargateVariantItem.stargateVariant")[0]
    tab=re.findall(r'CREATIVE_MODE_TABS.register\("([^"]+)"',tabs)[-1]
    (package/"src/gate_variants_generated.rs").write_text(
        'pub(super) const ROWS:&[(&str,&str,&str)]=&['+','.join(rows)+'];\n'+
        '\n'.join(f'pub(super) const {k}:&str={json.dumps(v)};' for k,v in
        [('ID','sgjourney:'+item),('COMPONENT','sgjourney:'+key),('TAG',tag),('EMPTY','sgjourney:'+empty),('TAB','sgjourney:'+tab)]))
    return {name:{"base":base,"client":client,"renderer":family} for name,(base,client,family,_) in records.items()}


def family_states(output,selected,fields,states,default,assets,java,base):
    """Reuse each already-transformed stock OBJ, swapping its material through the variant JSON."""
    from copy import deepcopy
    ready={name:args for name,args in catalog(java).items() if args[0]==base and args[2] in ("classic","pegasus")}
    if not ready:return
    variants=["stock"]
    source_states=dict(selected);selected.clear()
    for key,val in source_states.items():selected[key+",skin=stock"]=val
    for name,(_,_,_,path) in ready.items():
        skin=name.split(":")[1]
        if not re.fullmatch("[a-z0-9_]+",skin):raise ValueError(f"Unsupported variant state name {name}")
        variants.append(skin)
        data=json.loads(path.read_text())
        texture=Path(data["texture"].split(":")[1])
        if texture.parts[0]!="textures" or ".." in texture.parts:raise ValueError(texture)
        output[texture]=(assets/texture).read_bytes()
        for key,val in source_states.items():
            model=Path("models")/(val["model"].split(":")[1]+".json")
            target=model.with_name(model.stem+"_"+skin+".json")
            copied=deepcopy(output[model]);copied["textures"]["atlas"]="sgjourney:"+texture.relative_to("textures").with_suffix("").as_posix()
            output[target]=copied
            selected[key+",skin="+skin]={**val,"model":"sgjourney:"+target.relative_to("models").with_suffix("").as_posix()}
    fields["skin"]={"type":"enum","values":variants}
    states["skin"]=set(variants);default["skin"]="stock"
