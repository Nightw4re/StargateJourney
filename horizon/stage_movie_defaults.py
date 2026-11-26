"""Reuse the source-material meshes for explicit and inherited movie chevrons."""
import json
import re
from stage_gate_defaults import stock
from stage_gate_variants import catalog
from stage_mesh import source


def config_option(java):
    text=source(java/"client/resourcepack/stargate_variant/GenericStargateVariant.java").split("class MilkyWay extends",1)[1]
    settings=[]
    for method in ("useMovieStargatePrimaryChevron","movieChevronLocking"):
        match=re.search(r"boolean "+method+r"\(\)\s*\{\s*if\((\w+) != null\)\s*return \1;\s*return ClientStargateConfig\.(\w+)\.get\(\);",text)
        if not match:
            raise ValueError(f"Review original Java fallback for {method}")
        settings.append(match[2])
    if settings[0]!=settings[1]:
        raise ValueError("The two movie controls now have distinct Java client defaults")
    return settings[0]


def mesh_catalog(java,assets,output,base,ready):
    from stage_movie_chevrons import table
    config_option(java)
    records=catalog(java)
    entries={key:json.loads(records[key][3].read_text()) for key in sorted(ready)}
    def signature(doc,primary):
        return (doc["texture"],doc["engaged_texture"],bool(doc["stargate_model"].get("raise_back_chevrons",False)),primary)
    compiled={}
    for key,doc in ready.items():
        primary=doc["stargate_model"].get("movie_primary_chevron",False)
        compiled.setdefault(signature(doc,primary),f'locking_mesh({json.dumps(key)})?')
    lines=[]
    def row(id,doc):
        model=doc["stargate_model"]
        sources=[]
        for primary in (False,True):
            sig=signature(doc,primary)
            if sig not in compiled:
                module=f"selectable_{len(compiled)}"
                suffix="variant/settings/"+module
                lines.append(f"mod {module} {{use super::*;")
                variant={**doc,"stargate_model":{**model,"movie_primary_chevron":primary}}
                lines.extend(table(java,assets,output/suffix,"entity/stargate/milky_way/baked/"+suffix,variant))
                lines.append("pub(super) static CHEVRONS:super::super::MovieChevrons=super::super::MovieChevrons{mesh:&MOVIE_FACES,locking:false};}")
                compiled[sig]=f"&{module}::CHEVRONS"
            sources.append(compiled[sig])
        flags=[model.get(key) for key in ("movie_primary_chevron","movie_chevron_locking")]
        flags=",".join("None" if f is None else "Some("+str(f).lower()+")" for f in flags)
        return f'{json.dumps(id)}=>([{flags}],[{sources[0]},{sources[1]}]),'
    choices=[row(key,doc) for key,doc in entries.items()]
    choices.extend([row("#base",base),row("#other",stock(java,assets,"MilkyWay",True))])
    lines.append("pub(super) fn model_choice(id:&str,rear:bool)->Option<([Option<bool>;2],[&'static super::MovieChevrons;2])>{")
    # Unknown or unset server variants use the same Java defaultVariant as the base block.
    lines.append('let key=if locking_mesh(id).is_some(){id}else if rear{"#other"}else{"#base"};')
    lines.append("Some(match key{"+"".join(choices)+"_=>return None,})}")
    return lines
