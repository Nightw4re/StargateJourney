"""Select source-defined Milky Way visual profiles and share glyph geometry between skins."""
import json
import re
from stage_gate_variants import catalog
from stage_mesh import source
from stage_universe_glyphs import generate, styles_and_defaults


def compile_profiles(java, stock):
    setting=source(java/"client/resourcepack/stargate_variant/GenericStargateVariant.java")
    config=source(java/"common/config/ClientStargateConfig.java")
    # MilkyWay overrides the two unspecified movie switches with the client option.
    option=re.findall(r'return ClientStargateConfig\.(\w+)\.get\(\);',setting.split("class MilkyWay extends")[1])
    if len(option)!=2 or len(set(option))!=1:raise ValueError("Changed Milky Way model defaults")
    default=re.search(r'"client\.'+option[0]+r'",\s*(true|false)',config)[1]=="true"
    def flags(data):
        model=data.get("stargate_model",{})
        if model.keys()-{"movie_primary_chevron","movie_chevron_locking","raise_back_chevrons"}:
            raise ValueError("Unknown Milky Way chevron option")
        return (model.get("movie_primary_chevron",default),model.get("movie_chevron_locking",default),model.get("raise_back_chevrons",False))
    body=lambda record:{k:v for k,v in record.items() if k not in ("symbols","stargate_model")}
    ready={};rest={}
    for k,(_,_,family,path) in catalog(java).items():
        if family!="milky_way":continue
        profile=json.loads(path.read_text())
        if body(profile)==body(stock):
            primary,locking,back=flags(profile)
            ready[k]={**profile,"stargate_model":{"movie_primary_chevron":primary,"movie_chevron_locking":locking,"raise_back_chevrons":back}}
        else:rest[k]={"different_resources":sorted(key for key in body(stock).keys()|body(profile).keys() if stock.get(key)!=profile.get(key)),
                     "chevron_flags":dict(zip(("movie_primary","movie_locking","raise_back"),flags(profile)))}
    return ready,rest


def stage(java,assets,package,output,stock):
    ready,remaining=compile_profiles(java,stock)
    lines=generate(java,assets,stock,output,"entity/stargate/milky_way/baked","MilkyWay")
    desc="FamilyGlyphs{pegasus_boot:None,positions:GLYPHS,styles:GLYPH_STYLES,defaults:GLYPH_DEFAULTS,sprite:glyph_sprite}"
    lines.append("static STOCK:FamilyGlyphs="+desc+";")
    cases=[];movies=[];bodies=[];locking_meshes=[]
    partial={}
    for key,details in remaining.items():
        profile=json.loads(catalog(java)[key][3].read_text())
        supported={"texture","engaged_texture","wormhole","shiny_wormhole","chevron_engaged_sounds","chevron_incoming_sounds","chevron_open_sounds","chevron_encode_sounds","rotation_sounds","wormhole_sounds"}
        if (set(details["different_resources"])<=supported and "texture" in details["different_resources"] and "engaged_texture" in details["different_resources"]
                and profile.get("stargate_model",{}).get("movie_primary_chevron")):
            partial[key]=profile
    for i,(key,value) in enumerate((ready|partial).items()):
        mod=f"variant_{i}"
        lines.append("mod "+mod+"{use super::*;")
        lines.extend(styles_and_defaults(java,value,"MilkyWay"))
        lines.append("pub(super) static VALUE:FamilyGlyphs="+desc+";")
        model=value.get("stargate_model",{})
        from stage_movie_chevrons import table
        suffix="variant/"+key.split(":")[1]
        lines.extend(table(java,assets,output/suffix,"entity/stargate/milky_way/baked/"+suffix,value))
        lines.append("pub(super) static CHEVRONS:super::super::MovieChevrons=super::super::MovieChevrons{mesh:&MOVIE_FACES,locking:"+
                     str(model.get("movie_chevron_locking",False)).lower()+"};")
        locking_meshes.append(json.dumps(key)+"=>Some(&"+mod+"::CHEVRONS),")
        if model.get("movie_chevron_locking") or model.get("movie_primary_chevron") or model.get("raise_back_chevrons"):
            movies.append(locking_meshes[-1])
        if key in partial:
            from stage_movie_chevrons import gate_body
            lines.extend(gate_body(java,assets,output/suffix,"entity/stargate/milky_way/baked/"+suffix,value))
            from stage_film_portal import profile
            lines.extend(profile(java,assets,package,output/suffix,"entity/stargate/milky_way/baked/"+suffix,value))
            from stage_gate_defaults import flag
            (output/suffix/"other").mkdir(exist_ok=True)
            lines.append("mod other {")
            other=profile(java,assets,package,output/suffix/"other","entity/stargate/milky_way/baked/"+suffix+"/other",value,not flag(java,"shiny_event_horizons"))
            lines.extend(line.replace("super::super::","super::super::super::") for line in other)
            lines.append("}")
            bodies.append(json.dumps(key)+"=>Some(&"+mod+"::BODY),")
            ready[key]=value
            del remaining[key]

        lines.append("}")
        cases.append(json.dumps(key)+"=>&"+mod+"::VALUE,")
    lines.append("pub(super) fn select(id:&str)->&'static FamilyGlyphs{match id{"+"".join(cases)+"_=>&STOCK,}}")
    lines.append("pub(super) fn locking_mesh(id:&str)->Option<&'static super::MovieChevrons>{match id{"+ "".join(locking_meshes)+"_=>None,}}")
    lines.append("pub(super) fn movie(id:&str)->Option<&'static super::MovieChevrons>{match id{"+"".join(movies)+"_=>None,}}")
    lines.append("pub(super) fn body(id:&str)->Option<&'static super::GateBody>{match id{"+"".join(bodies)+"_=>None,}}")
    from stage_movie_defaults import mesh_catalog
    lines.extend(mesh_catalog(java,assets,output,stock,ready))
    (package/"src/milky_variants_generated.rs").write_text("\n".join(lines),encoding="utf-8")
    return {"converted_registry_sources":[k.split(":")[0]+"/sgjourney/stargate_variant/"+k.split(":")[1]+".json" for k in ready],
            "deferred_variants":remaining}
