"""Resolve the film gate's original two-sided surface and per-chevron sound programs."""
import json
import re
import runpy
from pathlib import Path
from stage_assets import stage_sounds
from stage_mesh import source
from stage_portal_stability import tinted_frames

def profile(java,assets,package,output,prefix,variant,shiny=None):
    from stage_gate_defaults import wormhole
    view=wormhole(java,variant,shiny)
    if view.keys()-{"has_strudel","event_horizon","event_horizon_unstable","strudel","kawoosh"}:
        raise ValueError("Unknown film wormhole settings; inspect the original renderer")
    model=source(java/"client/models/block_entity/WormholeModel.java")
    if ("disconnect" in view or "wormhole.disconnect() == null" not in model
            or "stargate.resetDisconnectTicks();" not in model):
        raise ValueError("Expected original no-overlay close behavior")
    funcs=runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))
    lines=[]
    for name,key in (("stable","event_horizon"),("unstable","event_horizon_unstable"),("kawoosh","kawoosh")):
        resource=view.get(key,view["event_horizon"])
        for side in ("front","back"):
            sheet=resource.get(side,resource)
            frames,rate=tinted_frames(java,assets,sheet,funcs["texture_frames"],circular=name != "kawoosh")
            names=[]
            for i,frame in enumerate(frames):
                path=f"{name}_{side}_{i}";frame.save(output/(path+".png"))
                names.append("sgjourney:"+prefix+"/"+path)
            lines.append(f"const {name.upper()}_{side.upper()}:super::super::FrameSheet=super::super::FrameSheet{{sprites:&{json.dumps(names)},rate:{float(rate)}}};")
    sounds=source(java/"client/resourcepack/ResourcepackSounds.java")
    if "case 0 -> primaryChevron;" not in sounds or "default -> defaultSound;" not in sounds:
        raise ValueError("Changed original chevron sound addressing")
    catalog=[]
    for field in ("engaged","incoming","open","encode"):
        definition=variant["chevron_"+field+"_sounds"]
        table=[definition.get(k,definition["default"]) for k in ["primary_chevron",*(f"chevron_{i}" for i in range(1,9))]]
        catalog.extend(table)
        lines.append(f"const {field.upper()}:[&str;9]={json.dumps(table)};")
    worm=variant["wormhole_sounds"]
    events=[worm[k] for k in ("open","idle","close")]+[variant["chevron_"+f+"_sounds"]["default"] for f in ("engaged","incoming")]
    rot=[variant.get("rotation_sounds",{}).get(k) for k in ("rotation_startup_sound","rotation_sound","rotation_stop_sound")]
    stage_sounds(assets,package/"assets/sgjourney",[*catalog,*events,*(cue for cue in rot if cue)])
    lines.append("const ROTATION:[Option<&str>;3]=["+ ",".join("Some("+json.dumps(x)+")" if x else "None" for x in rot)+"];")
    lines.append(f"const EVENTS:[&str;5]={json.dumps(events)};")
    from stage_film_vortex import stage as stage_vortex
    lines.extend(stage_vortex(java,assets,view,output,prefix,funcs["texture_frames"]))
    lines.append("pub(super) static FILM:super::super::Film=super::super::Film{vortex:&VORTEX,stable:[STABLE_FRONT,STABLE_BACK],unstable:[UNSTABLE_FRONT,UNSTABLE_BACK],kawoosh:[KAWOOSH_FRONT,KAWOOSH_BACK],events:&EVENTS,rotation:&ROTATION,cues:[ENGAGED,INCOMING,OPEN,ENCODE]};")
    return lines
