"""Stage the transceiver's Java registry, radio configuration, keypad and original GUI sprites."""
import json
import re
import shutil

from stage_assets import stage_translations, write_json
from stage_machine_harvest import method
from stage_mesh import source


def radio_routes(common):
    connection = source(common / "sgjourney/StargateConnection.java")
    sender = "if(address.equals(this.dialingStargate.get9ChevronAddress()))"
    args = "(transmissionJumps,frequency,transmission);"
    send = method(connection, "sendStargateTransmission")
    if send != (sender + "{for(StargatedialedStargate:this.dialedStargates){dialedStargate.forwardTransmission"
                + args + "}}elsethis.dialingStargate.forwardTransmission" + args):
        raise ValueError("Review Java radio forwarding direction and traversal order")
    if method(connection, "checkStargateShieldingState") != (sender + "returngetDialedStargate().checkStargateShieldingState();"
            "elsereturnthis.dialingStargate.checkStargateShieldingState();"):
        raise ValueError("Review Java radio shield read direction")
    main = re.fullmatch(r"if\(dialedStargates\.isEmpty\(\)\)returnnull;returndialedStargates\.get\((\d+)\);",
                        method(connection, "getDialedStargate"))
    if not main:
        raise ValueError("Review original primary receiver selection")
    # Native endpoints contain the sender before Java's ordered dialedStargates list.
    primary = int(main[1]) + 1
    return f"""pub(crate) fn radio_targets(index:usize,count:usize)->std::ops::Range<usize> {{
    if count < 2 || index >= count {{ 0..0 }} else if index == 0 {{ 1..count }} else {{ 0..1 }}
}}
pub(crate) fn shield_target(index:usize,count:usize)->Option<usize> {{
    let target=if index == 0 {{ {primary} }} else {{ 0 }};
    (count >= 2 && index < count && target < count).then_some(target)
}}
"""


def radio_options(common):
    """Resolve each consumer's configured field before reading its NeoForge key and bounds."""
    from stage_creative_settings import Settings
    options = Settings(common)
    consumers = {
        "gdo": "items/GDOItem.java",
        "transceiver": "block_entities/tech/TransceiverEntity.java",
        "gate": "block_entities/stargate/AbstractStargateEntity.java",
    }
    keys = {}
    for role, path in consumers.items():
        getter = method(source(common / path), "transmissionRadius")
        field = re.fullmatch(r"returnCommonTransmissionConfig\.(\w+)\.get\(\);", getter)
        if not field:
            raise ValueError(f"Review {path} transmissionRadius()")
        keys[role] = options.reference("CommonTransmissionConfig", field[1])
    relay = method(source(common / consumers["gate"]), "receiveTransmission")
    bound = re.fullmatch(r"if\(transmissionJumps<CommonTransmissionConfig\.(\w+)\.get\(\)\)"
                         r"StargateNetwork\.get\(level\)\.sendStargateTransmission\(this,connectionID,"
                         r"transmissionJumps\+1,frequency,transmission\);", relay)
    if not bound:
        raise ValueError("Review Java gate transmission jump limit")
    keys["jumps"] = options.reference("CommonTransmissionConfig", bound[1])
    return options, keys


def stage(java, resources, pack):
    common = java / "common"
    entity = source(common / "block_entities/tech/TransceiverEntity.java")
    block = source(common / "blocks/tech/TransceiverBlock.java")
    screen = source(java / "client/screens/TransceiverScreen.java")
    schema, radio_keys = radio_options(common)
    def find(pattern, text):
        match = re.search(pattern, text, re.S)
        if not match:
            raise ValueError(f"Unexpected original transceiver definition: {pattern}")
        return match
    def field(file, pattern):
        return find(pattern, source(common / "init" / (file+".java")))[1]
    block_id = field("BlockInit",r'TRANSCEIVER\s*=\s*registerBlock\("([^"]+)",\s*\(\) -> new TransceiverBlock')
    entity_id = field("BlockEntityInit",r'TRANSCEIVER\s*=\s*BLOCK_ENTITIES.register\("([^"]+)",\s*\(\) -> BlockEntityType.Builder.of\(TransceiverEntity::new, BlockInit.TRANSCEIVER.get\(\)')
    menu = field("MenuInit",r'TRANSCEIVER\s*=\s*registerMenuType\(TransceiverMenu::new, "([^"]+)"\)')
    names = dict(BLOCK="sgjourney:"+block_id, ENTITY="sgjourney:"+entity_id, MENU="sgjourney:"+menu)
    for name in ("IDC","FREQUENCY","EDIT_FREQUENCY"):
        names[name]=find(rf'String {name} = "([^"]+)"',entity)[1]
    receiving = source(common / "blockstates/Receiving.java")
    powers = {name:(state,int(power)) for name,state,power in re.findall(r'([A-Z_]+)\("([^"]+)", (\d+)\)',receiving)}
    correct,incorrect = find(r'if\(codeIsCorrect\)level.setBlock\(pos,state.setValue\(RECEIVING,Receiving\.(\w+)\),3\);elselevel.setBlock\(pos,state.setValue\(RECEIVING,Receiving\.(\w+)\),3\);level.scheduleTick\(pos,this,TICKS_ACTIVE\);',method(block,"receiveTransmission")).groups()
    idle = find(r'level.setBlock\(pos,state.setValue\(RECEIVING,Receiving\.(\w+)\),3\);',method(block,"tick"))[1]
    names["IDLE"], names["CORRECT"], names["INCORRECT"] = (powers[k][0] for k in (idle,correct,incorrect))
    rules = source(common / "sgjourney/TransceiverRules.java")
    limits = dict(RECEIVE_TICKS=int(find(r'TICKS_ACTIVE = (\d+);',block)[1]),
                  SEND_TICKS=int(find(r'MAX_TRANSMISSION_TICKS = (\d+);',entity)[1]),
                  IDC_LIMIT=int(find(r'IDC_LIMIT\s*=\s*(\d+);', rules)[1]))
    menu_source = source(common / "menu/TransceiverMenu.java")
    if (method(menu_source, "getCurrentCode") != "returnblockEntity.getCurrentCode();"
            or method(entity, "getCurrentCode") != "returnidc;"
            or "idc=tag.getString(IDC);" not in method(entity, "loadAdditional")):
        raise ValueError("Review original transceiver menu code and saved string mapping")
    additions, removals = method(entity, "addToCode"), method(entity, "removeFromCode")
    if (not all(f"TransceiverRules.{signature}" in additions for signature in (
            "canAppendCode(idc.length())", "appendFrequency(frequency,number)", "canStoreFrequency(tempFrequency)"))
            or not all(f"TransceiverRules.{signature}" in removals for signature in (
                "canRemoveCode(idc.length())", "canRemoveFrequency(frequency)", "removeFrequency(frequency)"))):
        raise ValueError("Review the Java transceiver keypad rule dispatch")
    if "receiver.receiveTransmission(0,getFrequency(),getCurrentCode());" not in method(entity,"sendTransmission"):
        raise ValueError("Changed transceiver broadcast")
    text = "".join(f"const {k}:&str={json.dumps(v)};\n" for k,v in names.items())
    text += "".join(f"const {k}:i32={v};\n" for k,v in limits.items())
    from stage_gdo import keypad_bindings
    _, key_bindings = keypad_bindings(screen)
    text += "const KEY_ACTIONS:&[(&str,i32)]=&[" + key_bindings + "];\n"
    text += radio_routes(common)
    text += schema.rust() + "\n"
    sorted_keys = sorted(schema.rows)
    text += "fn radio_ranges(v:&crate::common_config::Values)->RadioRanges { RadioRanges {\n"
    for role, key in radio_keys.items():
        text += f"    {role}: v.value(&OPTIONS[{sorted_keys.index(key)}]) as i32,\n"
    text += "} }\n"
    text += "const POWER:&[(&str,i32)]=&["+ ",".join(f'("{s}",{p})' for s,p in powers.values())+"];\n"
    assets = resources/"assets/sgjourney"
    size = find(r'this.imageWidth = (\d+);\s*this.imageHeight = (\d+);',screen).groups()
    text += f"const SIZE:[f32;2]=[{float(size[0])},{float(size[1])}];\n"
    labels = re.findall(r'x \+ (\d+), y \+ (\d+), (0x[\da-fA-F]+), false\);',screen)
    scale = find(r'stack.scale\(([\d.]+)F, ([\d.]+)F, [\d.]+F\);',screen)
    if len(labels)!=3 or any(rgb != labels[0][2] for _,_,rgb in labels): raise ValueError("Review transceiver display coordinates")
    text += "const LABELS:[[i32;2];3]=["+",".join(f"[{x},{y}]" for x,y,_ in labels)+"];\n"
    text += f"const LABEL_COLOR:u32={int(labels[0][2],16)|0xff000000};\nconst SCALE:[f32;2]=[{scale[1]},{scale[2]}];\n"
    new_buttons = re.findall(r'new (Transceiver(?:Large)?Button)\(x \+ (\d+), y \+ (\d+), (Component\.\w+\([^)]*\))(?:,\s*(Component\.\w+\([^)]*\)))?,\s*\(button\) -> (\w+)\((\d*)\)\)',screen)
    paths={}
    widgets={}
    translations=set(re.findall(r'Component.translatable\("([^"]+)"\)',screen+block))
    for classname in {b[0] for b in new_buttons}:
        widget=source(java/"client/widgets"/(classname+".java"))
        match=find(r'sgjourneyLocation\("textures/(.+?)\.png"\), x, y, (\d+), (\d+)(?:, (\d+), (\d+))?, component',widget)
        paths['WIDGETS']=match[1]
        widgets[classname]=tuple(map(float,[match[2],match[3],match[4] or 0,match[5] or 0]))
    paths['GUI']=find(r'sgjourneyLocation\("textures/(.+?)\.png"\)',screen)[1]
    buttons=[]
    for cls,x,y,caption,tip,action,num in new_buttons:
        code=int(num) if action=="addToCode" else {"removeFromCode":10,"toggleFrequency":11,"sendTransmission":12}[action]
        def label(value):
            match=re.search(r'"([^"]*)"',value)
            return match[1] if match else ""
        w,h,u,v=widgets[cls]
        buttons.append((code,x,y,w,h,u,v,label(caption),label(tip or caption)))
    if sorted(row[0] for row in buttons)!=list(range(13)):
        raise ValueError("Unsupported original transceiver keypad")
    for k,path in paths.items():
        dest=pack/"assets/sgjourney/textures"/(path+".png")
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(assets/"textures"/(path+".png"),dest)
        text+=f'const {k}:&str="sgjourney:{path}";\n'
    text += "const BUTTONS:&[(i32,[f32;4],[f32;2],&str,&str)]=&[\n"
    for code,x,y,w,h,u,v,caption,tip in buttons:
        text+=f'({code},[{float(x)},{float(y)},{w},{h}],[{u},{v}],{json.dumps(caption)},{json.dumps(tip)}),\n'
    text+="];\n"
    stage_translations(assets,pack/"assets/sgjourney",translations)
    dest=pack/"src/transceiver_generated.rs"
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(text,encoding="utf8")
    write_json(pack / f"data/sgjourney/horizon/menu/{menu}.json",
               {"slots": 1, "data_slots": 4 + limits["IDC_LIMIT"]})
    return {"block":names["BLOCK"],"block_entity":names["ENTITY"],"menu":names["MENU"],"keypad":len(buttons),
            "chunk_broadcast_radius":schema.rows[radio_keys["transceiver"]][1],
            "gate_relay_radius":schema.rows[radio_keys["gate"]][1], "runtime_radio_options":radio_keys,
            "deferred_optional_computercraft":["The Java optional ComputerCraft peripheral has no installed Horizon counterpart."]}


def state_port(java_blocks, initializer):
    from itertools import product
    from stage_block_states import BlockStatePort, directional_properties
    block = source(java_blocks/"tech/TransceiverBlock.java")
    rotations = source(java_blocks.parent/"misc/VoxelShapeProvider.java")
    props = re.search(r'registerDefaultState\([^;]+?setValue\(FACING, Direction\.(\w+)\)\s*\.setValue\(RECEIVING, Receiving\.(\w+)\).setValue\(TRANSMITTING, (true|false)\)',block)
    if not props or "context.getHorizontalDirection().getOpposite()" not in block:
        raise ValueError("Original transceiver defaults or placement changed")
    box = re.findall(r'new Tuple<Vector3d, Vector3d>\(new Vector3d\(([^)]+)\), new Vector3d\(([^)]+)\)\)',block)
    rule=method(rotations,"yRotationFromDirection")
    by_face=dict(re.findall(r'case(\w+)->newMatrix3d\(\).rotate\(Axis.YP.rotationDegrees\((\d+)\)\);',rule))
    if not box or 'caseNORTH->newMatrix3d();' not in rule or set(by_face)!={"EAST","WEST","SOUTH"}:
        raise ValueError("Cannot project original transceiver voxel boxes")
    by_face["NORTH"]="0"
    values={}
    for side, degrees in by_face.items():
        rot = int(degrees)//90
        if int(degrees)%90: raise ValueError("Non-quadrant transceiver rotation")
        shapes=[]
        for start,end in box:
            low,high=([float(n.strip().rstrip("DFdf"))/16 for n in point.split(",")] for point in (start,end))
            corners=[]
            for x,y,z in product(*zip(low,high)):
                for step in range(rot): x,z=z,1-x
                corners.append((x,y,z))
            shapes.append([min(v) for v in zip(*corners)]+[max(v) for v in zip(*corners)])
        values[side.lower()]=shapes
    receiving = dict(re.findall(r'([A-Z_]+)\("([^"]+)", \d+\)',source(java_blocks.parent/"blockstates/Receiving.java")))
    key = {"facing":set(values),"receiving":set(receiving.values()),"transmitting":{"true","false"}}
    return BlockStatePort("minecraft:white_glazed_terracotta",key,{
        "state_properties":{"receiving":{"type":"enum","values":sorted(key["receiving"])},"transmitting":{"type":"boolean"}},
        "properties":directional_properties(initializer),
        "default_state":{"facing":props[1].lower(),"receiving":receiving[props[2]],"transmitting":props[3]},
        "shapes":{"properties":["facing"],"values":values}},"")



if __name__ == "__main__":
    import argparse
    from pathlib import Path
    from stage_creative_settings import import_config
    parser = argparse.ArgumentParser(description="Import radio ranges and relay limit from the original Java Common config.")
    parser.add_argument("--import-config", type=Path, required=True)
    parser.add_argument("--settings-output", type=Path, required=True)
    args = parser.parse_args()
    common = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"
    schema, _ = radio_options(common)
    import_config(schema.rows, args.import_config, args.settings_output)
