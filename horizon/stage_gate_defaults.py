"""Select gate resources through the original entity's defaultVariant and client config defaults."""
import json
import re
from stage_mesh import source

def flag(java,name):
    java_config=source(java/"common/config/ClientStargateConfig.java")
    found=re.search(r'"client\.'+re.escape(name)+r'",\s*(true|false)',java_config)
    if not found:raise ValueError(f"Missing default client setting {name}")
    return found[1]=="true"

def stock_path(java,assets,kind,opposite=False):
    entity=source(java/f"common/block_entities/stargate/{kind}StargateEntity.java")
    ctor=re.search(r'super\(BlockEntityInit\.\w+\.get\(\),\s*StargateInit\.\w+\.get\(\),\s*StargateJourney\.sgjourneyLocation\("([a-z0-9_]+)"\),',entity)
    if not ctor:raise ValueError(f"Unknown {kind} default client registration")
    family=ctor[1];name=family
    if "ResourceLocation defaultVariant()" in entity:
        override=re.search(r'return ClientStargateConfig\.(\w+)\.get\(\)\s*\?\s*(\w+)\s*:\s*super\.defaultVariant\(\);',entity)
        if not override:raise ValueError(f"Changed {kind} default variant dispatch")
        match=re.search(r'ResourceLocation '+override[2]+r' = StargateJourney\.sgjourneyLocation\("([a-z0-9_]+)"\);',entity)
        if not match:raise ValueError(f"Unknown {kind} alternate client registration")
        if flag(java,override[1]) != opposite:name=match[1]
    elif opposite:
        raise ValueError(f"{kind} has no original back-chevron setting")
    return assets/"sgjourney/stargate_variant"/family/(name+".json")


def stock(java,assets,kind,opposite=False):
    result=json.loads(stock_path(java,assets,kind,opposite).read_text(encoding="utf-8"))
    if opposite:
        normal=stock(java,assets,kind)
        handled={"texture","engaged_texture"}
        if kind=="MilkyWay":
            handled.add("stargate_model")
            for field in normal["stargate_model"].keys() | result["stargate_model"].keys():
                if field!="raise_back_chevrons" and normal["stargate_model"].get(field)!=result["stargate_model"].get(field):
                    raise ValueError(f"Unsupported rear-chevron model parameter {kind}.{field}")
        changed={k for k in result.keys() | normal.keys() if normal.get(k)!=result.get(k)}
        if changed-handled:raise ValueError(f"Unsupported rear-chevron variant changes in {kind}: {sorted(changed-handled)}")
        model=source(java/f"client/models/block_entity/{kind}StargateModel.java")
        selected=f"return ClientStargateVariants.get{kind}StargateVariant(stargateVariant.clientVariant());"
        fallback=f"return ClientStargateVariants.get{kind}StargateVariant(stargate.defaultVariant());"
        if "if(stargateVariant.isFound())" not in model or selected not in model or fallback not in model or model.index(selected)>model.index(fallback):
            raise ValueError(f"Changed registered variant precedence in {kind}StargateModel")
    return result

def wormhole(java,variant,shiny=None):
    client=source(java/"client/resourcepack/stargate_variant/ClientStargateVariant.java")
    cond=re.search(r"if\(ClientStargateConfig\.(\w+)\.get\(\) && shinyWormhole != null\)\s*return shinyWormhole;\s*return wormhole;",client)
    if not cond:raise ValueError("Changed client normal/shiny wormhole selection")
    enabled=flag(java,cond[1]) if shiny is None else shiny
    if enabled and "shiny_wormhole" in variant:
        return variant["shiny_wormhole"]
    return variant["wormhole"]
