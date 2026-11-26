"""Stage the other original event horizon for Horizon's client-side Options > Mods toggle."""
import hashlib
import json
import re
import runpy
from pathlib import Path
from stage_gate_defaults import flag,wormhole
from stage_mesh import source
from stage_portal_stability import sheets

def registration(java,assets,package):
    cfg=source(java/"common/config/ClientStargateConfig.java")
    screen=source(java/"client/screens/config/ConfigScreenClientStargate.java")
    lang=json.loads((assets/"lang/en_us.json").read_text(encoding="utf-8"))
    keys={"shiny_event_horizons":"SHINY"}
    for kind in ("MilkyWay","Pegasus","Andromeda"):
        entity=source(java/f"common/block_entities/stargate/{kind}StargateEntity.java")
        field=re.search(r"defaultVariant\(\)\s*\{\s*return ClientStargateConfig\.(\w+)\.get\(\)\s*\?",entity)
        if not field:raise ValueError(f"Changed {kind} rear chevron selection")
        keys[field[1]]=kind.upper()
    model=source(java/"client/models/block_entity/MilkyWayStargateModel.java")
    for method,setting in (("primaryChevronOpen","MOVIE_PRIMARY"),("movieSideLowered","MOVIE_LOCKING")):
        call=re.search(r"return GateVariantRules\."+method+r"\([^;]*?ClientStargateConfig\.(\w+)\.get\(\),",model)
        if not call:raise ValueError(f"Missing original client option passed to GateVariantRules.{method}")
        if call[1] in keys:raise ValueError(f"Changed or overlapping client option binding for {method}")
        keys[call[1]]=setting
    from stage_client_symbols import option
    keys[option(java)]="UNIQUE_SYMBOLS"
    from stage_universe_view import option as universe_option
    keys[universe_option(java)[1]]="UNIVERSE_FRONT"
    from stage_universe_view import publish
    publish(java,assets,package)
    from stage_movie_defaults import config_option
    keys[config_option(java)]="MOVIE_MODEL"
    declarations={}
    for label,key in re.findall(r'new BooleanConfigEntry\(Component\.translatable\("([^"]+)"\),[^;]*?ClientStargateConfig\.(\w+)\)',screen):
        if key not in keys:continue
        hint=re.search(r'"client\.'+key+r'",\s*(?:true|false),\s*"([^"]+)"',cfg)
        if not hint or label not in lang:raise ValueError(f"Missing original {key} metadata")
        declarations[key]=(lang[label],hint[1],flag(java,key))
    if set(declarations)!=set(keys):raise ValueError("Changed original client setting registration")
    code=""
    for key,(label,hint,default) in declarations.items():
        code+=f"pub(super) const {keys[key]}:(&str,&str,&str,bool)=({json.dumps(key)},{json.dumps(label)},{json.dumps(hint)},{str(default).lower()});\n"
    (package/"src/client_gate_settings_generated.rs").write_text(code,encoding="utf-8")

def opposite(java,assets,original,stage):
    shiny=flag(java,"shiny_event_horizons")
    view=wormhole(java,original,not shiny)
    if view==wormhole(java,original):return [],"None"
    if view.get("disconnect_ticks")!=wormhole(java,original).get("disconnect_ticks"):
        raise ValueError("Dynamic disconnect timing differs between material variants")
    digest=hashlib.sha256(json.dumps(view,sort_keys=True).encode()).hexdigest()[:16]
    prefix="entity/stargate/wormhole/option_"+digest
    output=stage/"assets/sgjourney/textures"/prefix;output.mkdir(parents=True,exist_ok=True)
    funcs=runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))
    variant={**original,"wormhole":view}
    lines=["mod other_surface {"]
    lines.append(sheets(java,assets,variant,output,prefix,funcs["texture_frames"]))
    close,_=funcs["disconnect_data"](java,assets,variant,output)
    lines.append(close.replace("entity/stargate/milky_way/baked",prefix))
    from stage_kawoosh_sheets import opening_sheets
    opening, _ = opening_sheets(java,assets,view,output,prefix,funcs["texture_frames"])
    lines.append(opening)
    lines.append("pub(super) static VALUE:crate::milky_way::client_views::Surface=crate::milky_way::client_views::Surface{stable:[(STABLE_FRONT,STABLE_FRONT_RATE),(STABLE_BACK,STABLE_BACK_RATE)], unstable:[(UNSTABLE_FRONT,UNSTABLE_FRONT_RATE),(UNSTABLE_BACK,UNSTABLE_BACK_RATE)],kawoosh:KAWOOSH,close:[DISCONNECT_FRAMES,DISCONNECT_BACK],closing:[UNSTABLE_CLOSE_FRONT,UNSTABLE_CLOSE_BACK]};}")
    return lines,"Some(&other_surface::VALUE)"
