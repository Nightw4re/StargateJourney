"""Convert Java FluidPropertyFunction registrations and the original layered item models."""
import json
import math
import re
import shutil

from stage_assets import read_json, write_json
from stage_item_owner import requires_owner, select_owner
from stage_mesh import source
from stage_machine_harvest import method


def fraction_rule(fluid):
    expression=method(fluid,"getFluidPercentage")
    ratio=re.fullmatch(r'if\(getFluidCapacity\(stack\)(<=|<|==)(-?\d+)\)return(-?\d+)(?:\.0[Ff])?;'
        r'return\(float\)getFluidAmount\(stack\)([/+*-])getFluidCapacity\(stack\);',expression)
    if not ratio:raise ValueError("Updated Java fluid display fraction")
    compare,limit,empty,op=ratio.groups()
    return f"fn fraction(amount:i32,capacity:i32)->f32 {{ if capacity{compare}{limit} {{{empty}.0}} else {{amount as f32 {op} capacity as f32}} }}\n"


def stage(java, assets, package):
    common=java/"common"
    entry=source(java/"StargateJourney.java")
    ns=re.search(r'\bMODID\s*=\s*"([^"]+)"',entry)[1]
    registrations=re.findall(r'ItemProperties\.register\(ItemInit\.(\w+)\.get\(\),\s*sgjourneyLocation\("([^"]+)"\),\s*new FluidPropertyFunction\(\)\)',entry)
    if not registrations or len(registrations)!=entry.count("new FluidPropertyFunction("):
        raise ValueError("Unsupported fluid property registration")
    owner = requires_owner(source(common/"items/properties/FluidPropertyFunction.java"),
                           "stack.getItem()instanceofFluidItemfluidItem", "fluidItem.getFluidPercentage(stack)")
    formula=fraction_rule(source(common/"items/FluidItem.java"))
    registry=source(common/"init/ItemInit.java")
    dest=package/"assets"/ns
    mappings=[]
    counts={}

    def local(identifier):
        dom,sep,path=identifier.partition(":")
        if sep!=":" or dom!=ns or not re.fullmatch(r'(?:[a-z0-9_-]+/)*[a-z0-9_-]+',path):
            raise ValueError(f"Unsupported upstream model reference {identifier!r}")
        return path

    def layered(identifier,model):
        if model.get("parent") not in ("item/generated","minecraft:item/generated") or set(model)!={"parent","textures"}:
            raise ValueError(f"Unsupported layered fluid item model {identifier}")
        textures=model["textures"]
        if set(textures)!={f"layer{i}" for i in range(len(textures))} or not textures:
            raise ValueError(f"Unsupported texture layers {identifier}")
        for texture in textures.values():
            relative="textures/"+local(texture)+".png"
            installed=dest/relative
            installed.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(assets/relative,installed)
            meta=(assets/relative).with_suffix(".png.mcmeta")
            if meta.is_file():shutil.copyfile(meta,installed.with_suffix(".png.mcmeta"))
        write_json(dest/("models/"+local(identifier)+".json"),model)
        return {"type":"minecraft:model","model":identifier}

    for field,prop in registrations:
        item=re.search(rf'\b{re.escape(field)}\s*=\s*ITEMS\.register\("([^"]+)",\s*\(\)\s*->\s*new (\w+)\(',registry)
        if not item:raise ValueError(f"Unbound fluid item {field}")
        ident,cls=item.groups()
        if cls not in ("VialItem","PowerCellItem"):
            raise ValueError(f"New fluid item storage {cls}")
        model=read_json(assets/f"models/item/{ident}.json")
        overrides=model.pop("overrides")
        fallback=layered(ns+":item/"+ident,model)
        entries=[]
        for row in overrides:
            predicate=row["predicate"]
            if set(predicate)!={ns+":"+prop}:raise ValueError(f"New fluid model predicate {predicate}")
            threshold=predicate[ns+":"+prop]
            if type(threshold) not in (float,int) or not math.isfinite(threshold) or threshold<0 or (entries and threshold<=entries[-1]["threshold"]):
                raise ValueError("Unsupported fluid threshold order")
            target=row["model"]
            entries.append({"threshold":threshold,
                            "model":layered(target,read_json(assets/("models/"+local(target)+".json")))})
        if not entries or entries[0]["threshold"]<=0:
            raise ValueError("Review fluid model for a zero/null-context override")
        path=dest/"items"/(ident+".json")
        definition=read_json(path) if path.is_file() else {}
        ranges = {"type":"minecraft:range_dispatch", "property":ns+":"+prop, "entries":entries, "fallback":fallback}
        definition["model"] = select_owner(owner, ranges, fallback)
        write_json(path,definition)
        mappings.append((ns+":"+ident,ns+":"+prop,cls=="PowerCellItem"))
        counts[ns+":"+ident]=len(entries)
    rows="".join(f"    ({json.dumps(i)}, {json.dumps(p)}, {str(h).lower()}),\n" for i,p,h in mappings)
    generated=package/"src/fluid_models_generated.rs"
    generated.parent.mkdir(parents=True,exist_ok=True)
    generated.write_text("const MODELS:&[(&str,&str,bool)]=&[\n"+rows+"];\n"
        +formula,encoding="utf8")
    return {"item_model_thresholds":counts, "requires_living_owner":owner, "sdk_gaps":[]}
