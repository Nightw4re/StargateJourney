"""Bake a family's stock wormhole atlas and physical defaults from the original inputs."""
import json
import re
import runpy
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw
from stage_mesh import source, expression


def live_chevrons(assets, stage, texture, mesh):
    namespace, resource = texture.split(":", 1)
    relative = Path(resource)
    if namespace != assets.name or relative.parts[:2] != ("textures", "entity") or relative.suffix != ".png" or ".." in relative.parts:
        return "None"
    sprite = namespace + ":" + relative.relative_to("textures").with_suffix("").as_posix()
    destination = stage / "assets" / namespace / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes((assets / relative).read_bytes())
    rows = []
    for _, uv in mesh:
        u0, v0, _, _, u1, v1, _, _ = uv
        # SDK draw.quad constructs the other UVs from these two corners.
        rectangle = (u0, v0, u0, v1, u1, v1, u1, v0)
        if not all(0 <= a <= 1 and abs(a - b) < 1e-8 for a, b in zip(uv, rectangle)):
            rows.append("None")
            continue
        texels = ", ".join(f"{16*n:.8f}" for n in (u0, v0, u1, v1))
        rows.append(f"Some([{texels}])")
    return f"Some(({json.dumps(sprite)}, &[{', '.join(rows)}]))"


def generate(java, stage, kind, base, alternate=None):
    common = java / "common"
    specific = source(common / f"block_entities/stargate/{kind}StargateEntity.java")
    default = source(common / "block_entities/stargate/AbstractStargateEntity.java")
    values = {}
    for field, expr in re.findall(r"static final float (\w+_THICKNESS|(?:VERTICAL|HORIZONTAL)_CENTER_\w+_HEIGHT) = ([^;]+);",default + specific):
        values[field] = expression(expr, values)
    match = re.search(r"TOTAL_SYMBOLS,\s*\d+,\s*(VERTICAL_CENTER_\w+),\s*(HORIZONTAL_CENTER_\w+)",specific)
    fields = match.groups() if match else ("VERTICAL_CENTER_STANDARD_HEIGHT", "HORIZONTAL_CENTER_STANDARD_HEIGHT")
    center = [float(values[field]) for field in fields]
    limit_name = re.search(r"getMaxObstructiveBlocks\(\)\s*\{\s*return CommonStargateConfig\.(\w+)\.get",specific+"\n"+default)[1]
    config = source(common / "config/CommonStargateConfig.java")
    limit = int(re.search(r"\b"+limit_name+r'''\s*=\s*server\b[^;]*?\.defineInRange\("[^"]+",\s*(\d+),''',config)[1])
    renderer = source(java / f"client/render/block_entity/stargate/{kind}StargateRenderer.java")
    if not re.search(r"(?:this\.)?renderWormhole\(stargate,\s*stargateVariant,\s*stack,\s*source,",renderer):
        raise ValueError(f"Missing original wormhole render in {kind}")
    shift = re.search(r"double shiftBase = orientation.getIndex\(\) \*\s*([\d.]+);",renderer)
    orientation = source(common / "blockstates/Orientation.java")
    pose_shift = {pose: int(idx)*(float(shift[1]) if shift else 0.0)
                 for pose,idx in re.findall(r'\w+\("(\w+)", \d+, (-?\d+)\)',orientation)}
    assets = java.parents[3] / "resources/assets/sgjourney"
    from stage_gate_defaults import stock,wormhole
    variant=json.loads(alternate[1].read_text(encoding="utf-8")) if alternate else stock(java,assets,kind)
    original=variant
    variant={**variant,"wormhole":wormhole(java,variant)}
    funcs = runpy.run_path(str(Path(__file__).with_name("stage-milky-way.py")))
    prefix = f"entity/stargate/{kind.lower()}/baked"
    if alternate: prefix+="/"+alternate[0]
    output = stage / "assets/sgjourney/textures" / prefix
    output.mkdir(parents=True,exist_ok=True)
    lines = [f"pub(super) const CENTER: [f64;2] = {center};",
             f"pub(super) const LIMIT: usize = {limit};",
             f"pub(super) const SHIFT: [f32;3] = {[pose_shift[p] for p in ('regular','upward','downward')]};"]
    connection=source(common/"sgjourney/StargateConnection.java")
    if "getDialedStargate().dialedEngageTime(doKawoosh())" not in connection:
        raise ValueError("Changed Java receiving gate schedule")
    speed=source(common/"sgjourney/StargateInfo.java")
    get_wait=re.search(r"getChevronWaitTicks\(\)\s*\{\s*return this.multiplier \* (\d+);",speed)
    periods=re.search(r"getKawooshStartTicks\(\)\s*\{\s*return getChevronWaitTicks\(\) \* (\d+);",speed)
    members=dict(re.findall(r"(\w+)\((\d+)\)",speed.split("enum ChevronLockSpeed")[1].split(";")[0]))
    original_dial=default.split("void doWhileDialed(")[1].split("public void")[0]
    skips=re.findall(r"connectionTime / chevronLockSpeed.getChevronWaitTicks\(\) == (\d+) && dialingAddress.getType\(\).compareTo\(Address.Type.ADDRESS_(\d+)_CHEVRON\) < 0",original_dial)
    if len(skips)!=original_dial.count("dialingAddress.getType()") or not skips or "connectionTime % chevronLockSpeed.getChevronWaitTicks() == 0" not in original_dial:
        raise ValueError("Changed upstream incoming chevron sequence")
    lines += [f"pub(super) const PHASES:usize={int(periods[1])};",
              "pub(super) const SKIPS:&[(usize,usize)]=&["+ ",".join(f"({i},{n})" for i,n in skips)+"];"]
    pegasus_boot="None"
    for family,label in ((kind.lower(),"RECEIVE_TICKS"),("milky_way","MW_RECEIVE_TICKS")):
        setting=re.search(r'\.defineEnum\("server\.'+family+r'_chevron_lock_speed", ChevronLockSpeed\.(\w+)\)',config)
        if family=="pegasus":pegasus_boot=f"Some({int(members[setting[1]])})"
        lines.append(f"pub(super) const {label}:i64={int(get_wait[1])*int(periods[1])*int(members[setting[1]])};")
    from stage_assets import stage_sounds
    sounds=[variant["wormhole_sounds"][key] for key in ("open","idle","close")]
    sounds += [variant[key]["default"] for key in ("chevron_engaged_sounds","chevron_incoming_sounds")]
    rotation=variant.get("rotation_sounds",{})
    cues=[rotation.get(key) for key in ("rotation_startup_sound","rotation_sound","rotation_stop_sound")]
    stage_sounds(assets,stage/"assets/sgjourney",[*sounds,*(cue for cue in cues if cue)])
    lines.append("pub(super) const ROTATION: [Option<&str>;3] = ["+
                 ",".join("Some("+json.dumps(cue)+")" if cue else "None" for cue in cues)+"];")
    lines.append(f"pub(super) const SOUNDS:[&str;5]={json.dumps(sounds)};")
    from stage_portal_stability import sheets
    lines.append(sheets(java,assets,variant,output,prefix,funcs["texture_frames"]))
    from stage_kawoosh_sheets import opening_sheets
    opening, _ = opening_sheets(java,assets,variant["wormhole"],output,prefix,funcs["texture_frames"])
    lines.append(opening)
    dynamic="None"
    rear="None"
    live_unlit=["None","None"]
    if kind=="Universe":
        from stage_universe_dial import write_motion
        lines.extend(write_motion(java,assets,variant,output,prefix))
    else:
        from stage_gate_models import gate_mesh
        from stage_mesh import bake
        ring=list(gate_mesh(java,kind,"ring"))
        chevrons=list(gate_mesh(java,kind,"chevron"))
        def mesh_material(material,tag):
            with Image.open(assets/material["texture"].split(":",1)[1]) as idle, Image.open(assets/material["engaged_texture"].split(":",1)[1]) as engaged:
                atlas=idle.convert("RGBA")
                lit=Image.alpha_composite(atlas,engaged.convert("RGBA"))
                for name,image,mesh in (("RING",atlas,ring),("CHEVRON",atlas,chevrons),("LIT",lit,list(gate_mesh(java,kind,"lit")))):
                    rows=[]
                    for sprite,corners,tint in bake(image,mesh,output,tag.lower()+name.lower()):
                        xyz=", ".join("["+",".join(f"{v:.7f}" for v in point)+"]" for point in corners)
                        rows.append(f'("sgjourney:{prefix}/{sprite}", [{xyz}], {tint})')
                    if not rows and name!="RING": raise ValueError(f"Empty dynamic {kind} {name}")
                    lines.append(f"const {tag}{name}: &[crate::milky_way_generated::Face] = &["+ ",\n".join(rows)+"];")
        mesh_material(variant,"")
        live_unlit[0]=live_chevrons(assets,stage,variant["texture"],chevrons)
        if not alternate and kind in ("Andromeda","Pegasus"):
            opposite=stock(java,assets,kind,opposite=True)
            mesh_material(opposite,"REAR_")
            live_unlit[1]=live_chevrons(assets,stage,opposite["texture"],chevrons)
            rear="Some((super::super::client_views::"+kind.upper()+",(REAR_RING,REAR_CHEVRON,REAR_LIT)))"
        dynamic="Some((RING,CHEVRON,LIT))"
    client_model=source(java / f"client/models/block_entity/{kind}StargateModel.java")
    # Stop-motion models keep the whole ring fixed and advance a glyph between slots.
    stationary=bool(re.search(r"renderSymbolRing\(stargate, stargateVariant, stack, consumer, source, combinedLight, 0\)",client_model))
    stop_motion="extends StopMotionStargateEntity" in specific
    if stop_motion!=stationary:raise ValueError(f"Unrecognized {kind} stop-motion ring transform")
    if kind=="Andromeda" and "stargate.isSymbolSpinning() && stargate.getCurrentSymbol() == symbol" not in client_model:
        raise ValueError("Changed Andromeda encoding glyph selection")
    from stage_stop_motion import profile as stop_profile
    stop_spec=stop_profile(java,kind) if stop_motion else "None"
    glyphs="None"
    stock_profiles="&[]"
    if kind=="Classic" or stop_motion:
        from stage_universe_glyphs import generate as glyph_geometry
        if not alternate:
            from stage_stock_glyphs import records
            stock_profiles=records(java,assets,stage,kind,rear!="None")
        lines.extend(glyph_geometry(java,assets,variant,output,prefix,kind))
        glyphs="Some(super::FamilyGlyphs {pegasus_boot:"+pegasus_boot+",positions:GLYPHS,styles:GLYPH_STYLES,defaults:GLYPH_DEFAULTS,sprite:glyph_sprite})"
    closing,_ = funcs["disconnect_data"](java,assets,variant,output)
    lines.append(closing.replace("entity/stargate/milky_way/baked",prefix))
    from stage_live_surface import opposite
    view_code,choice=opposite(java,assets,original,stage)
    lines.extend(view_code)
    lines.append("pub(super) const SPEC: super::PortalSpec = super::PortalSpec {"
                 + f"base: {json.dumps(base)}, center:CENTER, limit:LIMIT, shift:SHIFT, glyphs:{glyphs}, stock_glyphs:{stock_profiles}, delay:RECEIVE_TICKS, "
                 + "rear:"+rear+",other_surface:"+choice+",stop:"+stop_spec+",stationary:"+str(stationary).lower()+",mw_delay:MW_RECEIVE_TICKS, phases:PHASES, skips:SKIPS, sounds:&SOUNDS, rotation:&ROTATION, kawoosh:KAWOOSH, front:STABLE_FRONT, back:STABLE_BACK, "
                 + "unstable:[(UNSTABLE_FRONT,UNSTABLE_FRONT_RATE),(UNSTABLE_BACK,UNSTABLE_BACK_RATE)], unstable_close:[UNSTABLE_CLOSE_FRONT,UNSTABLE_CLOSE_BACK],front_rate:STABLE_FRONT_RATE, back_rate:STABLE_BACK_RATE, closing:[DISCONNECT_FRAMES,DISCONNECT_BACK], dynamic:"+dynamic+", live_unlit:["+ ",".join(live_unlit)+"], universe:"+("Some(&UNIVERSE)" if kind=="Universe" else "None")+"};")
    (stage/"src"/((alternate[0] if alternate else kind.lower())+"_portal_generated.rs")).write_text("\n".join(lines)+"\n",encoding="utf-8")
