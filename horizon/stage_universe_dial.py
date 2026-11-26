"""Export the Universe gate's rotating front and back, and its symbol indexing."""
import re
from PIL import Image
from stage_gate_models import gate_mesh
from stage_mesh import bake, methods, source


def match(pattern, text):
    found = re.search(pattern, text, re.S)
    if not found:
        raise ValueError("Changed Universe gate Java: " + pattern)
    return found


def rotation_options(common):
    """Fast speed is a JVM class constant. Best direction is read at startRotation."""
    entity = source(common/"block_entities/stargate/UniverseStargateEntity.java")
    fast = match(r"static final boolean FAST_ROTATION\s*=\s*CommonStargateConfig\.(\w+)\.get\(\);", entity)[1]
    buffer = re.sub(r"\s+", "", match(r"void bufferDialing\(\)\s*\{(.*?)public static void tick",entity)[1])
    best = match(r"if\(!isRotating\(\)\)startRotation\(symbolMap\.getOriginalSymbol\(addressBuffer\.symbolAt\(symbolBuffer\)\),"
                 r"CommonStargateConfig\.(\w+)\.get\(\)\?bestSymbolDirection\(symbolMap\.getOriginalSymbol\(addressBuffer\.symbolAt\(symbolBuffer\)\)\)"
                 r":alternatingDirectionClockwise\(address\.getLength\(\)\)\);",buffer)[1]
    config=source(common/"config/CommonStargateConfig.java")
    options=[]
    for field in (fast,best):
        registration=match(r'\b'+re.escape(field)+r'\s*=\s*server\s*(?:\.comment\("(?:[^"\\]|\\.)*"\)\s*)?'
                           r'\.define\("server\.([\w.-]+)",\s*(true|false)\)', config)
        options.append((registration[1],registration[2]=="true"))
    return tuple(options)


def motion_values(java, variant):
    common = java / "common"
    entity = source(common / "block_entities/stargate/UniverseStargateEntity.java")
    rotation_options(common)
    model = source(java / "client/models/block_entity/UniverseStargateModel.java")
    direction = source(common / "sgjourney/RotationDirection.java")
    defaults = {}
    for name, value in re.findall(r"static final int (\w+) = ([^;]+);", entity):
        from stage_mesh import expression
        defaults[name] = int(expression(value, defaults))
    for name in ("isPrimaryChevronEngaged", "isChevronEngaged"):
        if next(methods(model,name,"boolean")).strip() != "return stargate.isConnected() || stargate.getAddressBuffer().getLength() > 0;":
            raise ValueError(f"Changed Universe {name} light condition")
    incoming = next(methods(entity,"doWhileDialed"))
    start, sign = match(r"connectionTime == (\d+)\)\s*\{\s*startSound\(\);\s*startRotation\(-1,\s*RotationDirection\.(\w+)\);",incoming).groups()
    stop = match(r"connectionTime == chevronLockSpeed.getChevronWaitTicks\(\) \* (\d+)\)\s*endRotation\(false\)",incoming)[1]
    cw = match(r"\b"+sign+r"\(true,\s*\(byte\)\s*(-?\d+)\)",direction)[1]
    fast_step, _, slow_step = match(r"FAST_ROTATION \? \(this.rotationDirection.isRotating \? (\d+) : (\d+)\) : (\d+)",entity).groups()
    rotating=source(common / "block_entities/stargate/RotatingStargateEntity.java")
    alternate=next(methods(rotating,"alternatingDirectionClockwise","RotationDirection")).strip()
    if alternate!="return addressLength % 2 == 1 ? RotationDirection.CLOCKWISE : RotationDirection.ANTICLOCKWISE;":
        raise ValueError("Changed Universe alternating direction")
    symbol_map=source(common/"sgjourney/SymbolMap.java")
    if not re.search(r"if\(symbolMap\[i\] != i\)\s*reverseSymbolMap\[symbolMap\[i\]\] = i;",symbol_map):
        raise ValueError("Changed original saved Universe symbol-map reconstruction")
    from stage_universe_view import option
    key,setting=option(java)
    from stage_gate_defaults import flag
    only_front=variant.get(key,flag(java,setting))
    if type(only_front) is not bool:
        raise ValueError("Universe only_front_rotates must be boolean")
    center = next(methods(entity,"dhdEngageStargate",r"StargateInfo\.FeedbackMessage"))
    center = center.replace("addressBuffer.isEmpty()", "length==0").replace("addressBuffer.getLength()", "length")
    center = center.replace("addressBuffer.hasPointOfOrigin()", "origin").replace("addressBuffer.canBeDialed()", "valid")
    center = center.replace("getAddress().getLength()", "encoded").replace("address.getLength()", "encoded").replace("canEngage","armed")
    center = re.sub(r"return disconnectStargate\(incompleteAddress\(\)\);","return Action::Incomplete;",center)
    center = re.sub(r'return resetStargate\(StargateInfo\.Feedback\.INCOMPLETE_ADDRESS\.withInfo\(Component\.translatable\("message\.sgjourney\.stargate\.error\.incomplete_address\.dialing_aborted"\)\)\);',"return Action::Abort;",center)
    center = re.sub(r"armed\s*=\s*true;\s*return StargateInfo.Feedback.NONE.withInfo\(\);","return Action::Arm;",center)
    center = center.replace("return super.dhdEngageStargate(dhd, doKawoosh, action);","return Action::Engage;")
    center = re.sub(r"if\s*\(([^()]+)\)\s*(return Action::\w+;)",r"if \1 { \2 }",center)
    center = re.sub(r"else\s*(return Action::\w+;)",r"else { \1 }",center)
    center = re.sub(r"if\s*\(([^()]+)\)\s*\{",r"if \1 {",center)
    if re.search(r"[.()]|(?<![=<>!])=(?!=)",center) or set(re.findall(r"Action::(\w+)",center))!={"Abort","Arm","Incomplete","Engage"}:
        raise ValueError("Changed Java center button action")
    maximum=defaults["MAX_ROTATION"]
    angle=maximum//int(match(r"this.angle = this.maxRotation / (\d+);",entity)[1])
    target=next(methods(entity,"getDesiredRotation","int")).strip()
    # Preserve Java integer division and remainder in the emitted integer expression.
    target=target.replace("this.maxRotation",str(maximum)).replace("this.angle",str(angle)).replace("desiredSymbol","symbol")
    if not re.fullmatch(r"(?:\s*(?:int (?:whole|leftover) = |return )[()\s\d+*/%a-z]+;){3}",target):
        raise ValueError("Changed Universe desired-rotation formula")
    target=target.replace("int ","let ")
    return only_front, maximum, defaults["RESET_DEGREES"], defaults["MAX_WAIT_TICKS"], defaults["TOTAL_SYMBOLS"], int(start), int(stop), int(cw), int(fast_step), int(slow_step), target, center


def write_motion(java,assets,variant,output,prefix):
    front_only, maximum, reset, wait, count, start, stop, sign, fast_step, slow_step, target, center = motion_values(java,variant)
    lines = [f"pub(crate) fn target(symbol:i32)->i32{{{target}}}"]
    lines.append("fn center(length:usize,origin:bool,valid:bool,encoded:usize,armed:bool)->super::Action { use super::Action;"+center+"}")
    with Image.open(assets/variant["texture"].split(":",1)[1]) as idle, Image.open(assets/variant["engaged_texture"].split(":",1)[1]) as engaged:
        atlas=idle.convert("RGBA")
        lit=Image.alpha_composite(atlas,engaged.convert("RGBA"))
        for side in ("front","back"):
            from stage_universe_view import append_faces,ring_views
            lines.extend(ring_views(java,atlas,side,output,prefix))
            for part in ("chevron","lit"):
                group=f"{part}_{side}"
                baked=bake(lit if part=="lit" else atlas,gate_mesh(java,"Universe",group,front_only),output,group)
                append_faces(lines,group,baked,prefix)
    from stage_assets import stage_sounds
    access=source(java/"client/sound/SoundAccess.java")
    vol=match(r"new GenericStargateSound\(stargate, getDialStartSound\(stargate\), ([\d.]+)F\)",access)[1]
    cue=variant["dial_start_sound"]
    stage_sounds(assets,output.parents[4],[cue])
    lines.append(f'const AUDIO:crate::gate_audio::universe_sound::Profile=crate::gate_audio::universe_sound::Profile{{start:"{cue}",volume:{float(vol)},incoming_start:{start}}};')
    from stage_universe_glyphs import generate
    lines.extend(generate(java,assets,variant,output,prefix))
    from stage_universe_view import option
    key,_=option(java)
    forced="Some("+str(front_only).lower()+")" if key in variant else "None"
    lines.append(f"const UNIVERSE:super::UniverseMotion=super::UniverseMotion{{maximum:{maximum},reset:{reset},wait:{wait},count:{count},"
                 +f"start:{start},stop:{stop},sign:{sign},speeds:[{slow_step},{fast_step}],front_only:{forced},split:[RING_FRONT_SPLIT,RING_BACK_SPLIT],target,center,"
                 +"audio:&AUDIO,glyphs:GLYPHS,glyph_styles:GLYPH_STYLES,glyph_sprite,glyph_defaults:GLYPH_DEFAULTS,sides:[[RING_FRONT,CHEVRON_FRONT,LIT_FRONT],[RING_BACK,CHEVRON_BACK,LIT_BACK]]};")
    return lines
