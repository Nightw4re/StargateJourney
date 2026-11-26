"""Extract the GDO's keypad, radio defaults and shield display from upstream sources."""
import json
import re
import shutil

from stage_assets import stage_translations
from stage_mesh import source


def required(pattern, text):
    match = re.search(pattern, text, re.S)
    if not match:
        raise ValueError(f"Unsupported GDO source shape: {pattern}")
    return match


def resource_key(text, name):
    return "sgjourney:" + required(name + r'\s*=\s*(?:\w+\.)?register\("([^"]+)"', text)[1]


def keypad_bindings(screen):
    """Read the Java key switch; map Minecraft input names to their Horizon equivalents."""
    from stage_machine_harvest import method
    switch = method(screen, "keyPressed")
    cases = re.findall(r"case((?:InputConstants\.KEY_\w+,?)+):(\w+)\((\d*)\);break;", switch)
    if not cases or len(cases) != switch.count("case"):
        raise ValueError("Review original radio keyboard dispatch")
    glfw = {"BACKSPACE":"backspace","DELETE":"delete","NUMPADENTER":"keypad.enter","RETURN":"enter",
            "LCONTROL":"left.control","RCONTROL":"right.control"}
    for n in range(10):
        glfw[str(n)] = str(n)
        glfw[f"NUMPAD{n}"] = "keypad." + str(n)
    glfw.update({chr(c):chr(c).lower() for c in range(ord("A"), ord("Z")+1)})
    actions = {"removeFromCode":10,"toggleFrequency":11,"sendTransmission":12}
    bindings = []
    for keys, name, value in cases:
        action = int(value) if name == "addToCode" else actions[name]
        for key in re.findall(r"InputConstants\.KEY_(\w+)", keys):
            bindings.append(f'("{glfw[key]}",{action})')
    return len(cases), ", ".join(bindings)


def stage(java, resources, pack):
    common = java / "common"
    item = source(common / "items/GDOItem.java")
    screen = source(java / "client/screens/GDOScreen.java")
    declarations = []
    labels = set(re.findall(r'Component\.translatable\("([^"]+)"\)', screen + item))

    def constant(name, value):
        declarations.append(f"const {name}: &str = {json.dumps(value)};")

    item_id = resource_key(source(common/"init/ItemInit.java"), "GDO")
    constant("ITEM", item_id)
    components = source(common/"init/DataComponentInit.java")
    for key in ("IDC", "FREQUENCY"):
        required(rf'getOrDefault\(DataComponentInit\.{key},', item)
        constant(key, resource_key(components, key))
    for name, file in (("OPEN", "ClientboundGDOOpenScreenPacket"), ("UPDATE", "ServerboundGDOUpdatePacket")):
        packet = source(common/"packets"/(file+".java"))
        constant(name, "sgjourney:" + required(r'Type<>\(StargateJourney.sgjourneyLocation\("([^"]+)"', packet)[1])
    from stage_machine_harvest import method
    for name, calls in (("addToCode",("canAppendCode(idc.length())","appendFrequency(frequency,number)","canStoreFrequency(tempFrequency)")),
                       ("removeFromCode",("canRemoveCode(idc.length())","canRemoveFrequency(frequency)","removeFrequency(frequency)"))):
        if any("TransceiverRules."+call not in method(screen,name) for call in calls):
            raise ValueError("Review the Java GDO keypad rule dispatch")
    config = source(common / "config/CommonTransmissionConfig.java")
    radius = int(required(r'defineInRange\("server.max_gdo_transmission_distance", (\d+)', config)[1])
    declarations.append(f"#[cfg(test)] const RADIUS:i32={radius};")
    check = method(item,"checkShieldingState")
    send = method(item,"sendTransmission")
    for body in (check, send):
        if 'Math.ceil(transmissionRadius()/16)' not in body or 'level.getChunk(player.getOnPos().east(16*x).south(16*z))' not in body:
            raise ValueError("Review updated GDO radio scan")
    if ('player.getOnPos().above()' not in check or 'playerPos.distSqr(stargate.getBlockPos())<=transmissionRadiusSqr()' not in check
            or 'Comparator.comparing(stargateA->playerPos.distSqr(stargateA.getBlockPos()))' not in check
            or 'receiver.receiveTransmission(0,getFrequency(stack),getTransmissionMessage(stack))' not in send):
        raise ValueError("Review updated GDO receiver selection")
    iris=source(common/"sgjourney/info/IrisInfo.java")
    numerator=int(required(r'return irisProgress \* (\d+)F / ShieldingState.MAX_PROGRESS;',iris)[1])
    declarations.append(f"const PERCENT:f32={float(numerator)};")
    for key, regex in (("NO_GATE",r'isEmpty\(\)\)\s*\{\s*player.displayClientMessage\(Component.translatable\("([^"]+)"'),
                       ("NOT_CONNECTED",r'!stargate.isConnected\(\)\)\s*\{\s*player.displayClientMessage\(Component.translatable\("([^"]+)"'),
                       ("SHIELDED",r'player.displayClientMessage\(Component.translatable\("([^"]+)"\).append'),
                       ("LABEL_FREQUENCY",r'Component.translatable\("([^"]+)"\).append\(Component.literal\(toggledFrequency')):
        constant(key, required(regex, screen if key=="LABEL_FREQUENCY" else item)[1])
    # Emit each original predicate in source order. Minecraft chat colours map to the
    # SDK's serialized lowercase colour names, including multi-word names.
    conditions = re.findall(r'(?:if\(shieldingProgress (==|<) (\d+)\)|\b(else))\s*formatting = ChatFormatting\.(\w+);', item)
    if not conditions or conditions[-1][2] != "else" or any(row[2] for row in conditions[:-1]):
        raise ValueError("Unrecognized iris percentage display")
    declarations.append("fn shield_color(percent:i32)->&'static str {")
    for op, value, fallback, color in conditions:
        if fallback:
            declarations.append(json.dumps(color.lower()))
        else:
            declarations.append(f'if percent {op} {value} {{return "{color.lower()}"}}')
    declarations.append("}")
    tips = re.findall(r'tooltipComponents.add\(Component.translatable\("([^"]+)"\)(\.append\([^;]+?\))?\.withStyle\(ChatFormatting\.(\w+)\)(\.withStyle\(ChatFormatting.ITALIC\))?\);',item)
    if len(tips)!=4:
        raise ValueError("Review original GDO tooltips")
    declarations.append("const TIPS:&[(&str,&str,bool)]=&["+",".join(
        f'("{label}","{color.lower()}",{str(bool(italic)).lower()})' for label,_,color,italic in tips)+"];")
    def sprite(text):
        path=required(r'sgjourneyLocation\("textures/([^"]+)\.png"',text)[1]
        relative="textures/"+path+".png"
        dest=pack/"assets/sgjourney"/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(resources/"assets/sgjourney"/relative,dest)
        return "sgjourney:"+path
    constant("GUI",sprite(screen))
    widths=[int(required(rf'int image{axis} = (\d+);',screen)[1]) for axis in ("Width","Height")]
    declarations.append(f"const SIZE:[i32;2]={widths};")
    label_positions=re.findall(r'x \+ (\d+), y \+ (\d+), (0x[\da-fA-F]+), false\);',screen)
    scale=required(r'stack.scale\(([\d.]+)F, ([\d.]+)F, [\d.]+F\);',screen)
    if len(label_positions)!=3 or len({p[2] for p in label_positions})!=1:
        raise ValueError("Review updated GDO label styles")
    declarations += ["const LABELS:[[i32;2];3]=["+",".join(f"[{x},{y}]" for x,y,_ in label_positions)+"];",
                     f"const LABEL_COLOR:u32={int(label_positions[0][2],16)|0xff000000};",
                     f"const SCALE:[f32;2]=[{scale[1]},{scale[2]}];"]
    buttons=re.findall(r'new (\w+Button)\(x \+ (\d+), y \+ (\d+), (Component\.\w+\([^)]*\))(?:,\s*(Component\.\w+\([^)]*\)))?,\s*\(button\) -> (\w+)\((\d*)\)\)',screen)
    widgets={}
    for cls in sorted({b[0] for b in buttons}):
        widget=source(java/"client/widgets"/(cls+".java"))
        atlas=sprite(widget)
        size=required(r'super\(WIDGETS_LOCATION, x, y, (\d+), (\d+)(?:, (\d+), (\d+))?, component', widget)
        widgets[cls]=(atlas,*[int(n or "0") for n in size.groups()])
    actions={"removeFromCode":10,"toggleFrequency":11,"sendTransmission":12}
    def action(name,number):
        return int(number) if name=="addToCode" else actions[name]
    def label(expression):
        match=re.search(r'"([^"]+)"',expression)
        return match[1] if match else ""
    if sorted(action(row[-2],row[-1]) for row in buttons)!=list(range(13)):
        raise ValueError("Review updated GDO buttons")
    declarations.append("const BUTTONS:&[(u8,[i32;4],[i32;2],&str,&str,&str)]=&[")
    for cls,x,y,caption,tip,fn,digit in buttons:
        atlas,w,h,u,v=widgets[cls]
        declarations.append(f'({action(fn,digit)},[{x},{y},{w},{h}],[{u},{v}],"{atlas}","{label(caption)}","{label(tip or caption)}"),')
    declarations.append("];")
    key_cases, bindings = keypad_bindings(screen)
    declarations.append("const KEYS:&[(&str,u8)]=&[" + bindings + "];")
    stage_translations(resources/"assets/sgjourney",pack/"assets/sgjourney",labels)
    dest=pack/"src/gdo_generated.rs"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(declarations)+"\n",encoding="utf8")
    return {"item":item_id,"buttons":len(buttons),"keybindings":key_cases,"radio_radius":radius}

