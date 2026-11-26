"""Translate original receiver address reset and its per-family buffer assignments."""
import json
import re
from stage_mesh import source
from stage_machine_harvest import method
from stage_dhd_memory import feedback_ordinals

def generate(common):
    folder=common/"block_entities/stargate"
    read=lambda name:source(folder/(name+"StargateEntity.java"))
    gate=read("Abstract")
    dial=source(common/"sgjourney/Dialing.java")
    original=source(common/"sgjourney/StargateConnection.java")
    creation=method(original,"create")
    path=re.search(r'if\(action\.simulate\(\)\)returnstargateConnection;for\(StargatedialedStargate:dialedStargates\)\{dialedStargate\.resetStargate\(StargateInfo\.Feedback\.(\w+)\);\}dialingStargate\.connectStargate',creation)
    if not path:raise ValueError("Review original receiving gate reset and simulation guard")
    keys=feedback_ordinals(source(common/"sgjourney/StargateInfo.java"))
    lines=[f'pub(crate) const INCOMING_RESET_FEEDBACK:i32={keys[path[1]]};']
    assignment=re.search(r'this\.engagedChevrons=Dialing\.(\w+);',method(gate,"resetAddress"))[1]
    alias=re.search(r'\b'+assignment+r'\s*=\s*(\w+);',dial)[1]
    numbers=[int(v) for v in re.search(r'\b'+alias+r'\s*=\s*new int\s*\[\]\s*\{([^}]+)\}',dial)[1].split(',')]
    root=method(gate,"resetAddress")
    for expect in ("this.address.reset();","this.encodedSymbols.reset();","this.symbolMap.reset();"):
        if expect not in root:raise ValueError("Review original common gate address reset")
    def name(code,field):
        return re.search(r'\b'+field+r'\s*=\s*"([^"]+)"',code)[1]
    for field in ("ADDRESS","ENCODED_SYMBOLS","ENGAGED_CHEVRONS"):
        lines.append(f"pub(crate) const RESET_{field}:&str={json.dumps(name(gate,field))};")
    symbols=source(common/"sgjourney/SymbolMap.java")
    if "symbolMap=null;" not in method(symbols,"reset"):raise ValueError("Review original symbol-map reset")
    lines += [f'pub(crate) const RESET_MAP:&str={json.dumps(name(symbols,"SYMBOL_MAP"))};',
              f'pub(crate) const RESET_CHEVRONS:&[i32]=&{numbers};']
    registrations=source(common/"init/BlockEntityInit.java")
    blocks=source(common/"init/BlockInit.java")
    namespace=re.search(r'MODID\s*=\s*"([^"]+)"',source(common.parent/"StargateJourney.java"))[1]
    rows=[]
    for cls,constant in re.findall(r'Builder.of\((\w+StargateEntity)::new,\s*BlockInit\.(\w+)\.get\(\)\)',registrations):
        current=cls.removesuffix("StargateEntity")
        values=[]
        seen=set()
        while current not in ("Abstract","") and current not in seen:
            seen.add(current)
            code=read(current)
            if "void resetAddress()" in code:
                commands=method(code,"resetAddress").split(";")
                if commands[-2]!="super.resetAddress()":raise ValueError("Review inherited Java receiver reset")
                for stmt in commands[:-2]:
                    assignment=re.fullmatch(r'(\w+)=(-?\d+|false|CanEngage\.NO)',stmt)
                    field,value=assignment.groups() if assignment else (None,None)
                    if not field:
                        if stmt!="addressBuffer.reset()":raise ValueError("Review Java receiver reset assignment "+stmt)
                        values.append((name(code,"ADDRESS_BUFFER"),"Clear"));continue
                    # A native transient wait counter has a dedicated field in Universe motion.
                    if field=="waitTicks": key="sgjourney_universe_wait" if current=="Universe" else "wait_ticks"
                    else:key=name(code,{"symbolBuffer":"SYMBOL_BUFFER","canEngage":"CAN_ENGAGE","currentSymbol":"CURRENT_SYMBOL"}[field])
                    values.append((key,"Byte(0)" if value in ("false","CanEngage.NO") else f"Int({int(value)})"))
            ext=re.search(r'\bextends\s+(\w*StargateEntity)\b',code)
            if not ext:raise ValueError(f"Review original {current} gate hierarchy")
            current=ext[1].removesuffix("StargateEntity")
        id=re.search(r'\b'+constant+r'\s*=\s*register\w*Block\("([^"]+)"',blocks)[1]
        rows.append('('+json.dumps(namespace+":"+id)+',&['+','.join('('+json.dumps(k)+',ResetValue::'+v+')' for k,v in values)+'])')
    milky=read("MilkyWay")
    if "if(this.isChevronOpen){this.isChevronOpen=false;chevronSound(getCurrentChevron(),StargateInfo.ChevronSound.CLOSE);}" not in method(milky,"resetStargate"):
        raise ValueError("Review the original Milky Way incoming reset sound")
    if not rows:raise ValueError("No original Stargate block entities for incoming resets")
    lines.append('pub(crate) const RESET_FAMILIES:&[(&str,&[(&str,ResetValue)])]=&['+','.join(rows)+'];')
    return lines

