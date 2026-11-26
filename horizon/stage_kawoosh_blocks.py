"""Convert AbstractStargateEntity's physical kawoosh columns and the Java opening window."""
import json
import math
import re

from stage_assets import write_json
from stage_creative_settings import Settings
from stage_machine_harvest import method
from stage_mesh import source


def capture(pattern, text):
    m=re.fullmatch(pattern,text)
    if m is None: raise ValueError("Review upstream kawoosh block rule: "+text[:110])
    return m.groups()


def policy(common):
    gate=source(common/"block_entities/stargate/AbstractStargateEntity.java")
    call=re.search(r"if\(CommonStargateConfig\.(\w+)\.get\(\)\)destroyBlocks\(frontMultiplier,axisDirection,direction\);",method(gate,"doKawoosh"))
    if not call:raise ValueError("Review original kawoosh block destruction policy")
    schema=Settings(common)
    key=schema.reference("CommonStargateConfig",call[1])
    kind, default, _, _=schema.rows[key]
    if kind!="Bool":raise ValueError("Expected Java BooleanValue for kawoosh block destruction")
    return key, bool(default)


def stage(root, pack):
    common=root/"src/main/java/net/povstalec/sgjourney/common"
    gate=source(common/"block_entities/stargate/AbstractStargateEntity.java")
    conn=source(common/"sgjourney/StargateConnection.java")
    iris=source(common/"block_entities/stargate/IrisStargateEntity.java")
    opening=method(gate,"doWhileConnecting")
    if not (opening.startswith("if(!doKawoosh)return;") and opening.endswith("if(connectionTime>=kawooshStartTicks)doKawoosh();")
            and method(iris,"doKawoosh")=="if(!irisInfo().isIrisClosed())super.doKawoosh();"
            and "kawooshTime=getKawooshTime();if(kawooshTime>StargateConnection.KAWOOSH_DURATION)return;" in method(gate,"doKawoosh")
            and "intkawooshTime=this.connectionTime-kawooshStartTicks;returnMath.max(kawooshTime,0);" in method(conn,"getKawooshTime")):
        raise ValueError("Review original opening tick, cancellation or iris guard")
    amplitude,=capture(r"return(\d+(?:\.\d+)?)\*Math.sin\(Math.PI\*\(double\)kawooshTime/StargateConnection.KAWOOSH_DURATION\);",method(gate,"kawooshFunction"))
    duration=int(re.search(r"\bKAWOOSH_DURATION\s*=\s*(\d+);",conn)[1])
    depths=[math.floor(float(amplitude)*math.sin(math.pi*t/duration)+0.5) for t in range(duration+1)]
    axis=re.search(r"axisDirection=getDirection\(\)\.getAxis\(\)==Direction.Axis.([XZ])\?Direction.(\w+):Direction.(\w+);",method(gate,"doKawoosh"))
    if not axis or "direction=Orientation.getForwardDirection(getDirection(),getOrientation());" not in method(gate,"doKawoosh"):
        raise ValueError("Review Java kawoosh direction")
    raw=method(gate,"destroyBlocks")
    width_lo,width_hi,height_lo,height_hi,origin,tag,drops=capture(
        r"BlockPoscenterPos=getCenterPos\(\);for\(intwidth=(-?\d+);width<=(-?\d+);width\+\+\)\{"
        r"for\(intheight=(-?\d+);height<=(-?\d+);height\+\+\)\{"
        r"BlockPospos=centerPos.relative\(axisDirection,width\).relative\(Orientation.getCenterDirection\(getDirection\(\),getOrientation\(\)\),height\);"
        r"BlockStatestate=level.getBlockState\(pos\);if\(\(!\(state.getBlock\(\)instanceof(\w+)\)\)\)\{"
        r"for\(inti=0;i<\(int\)Math.round\(frontMultiplier\);i\+\+\)\{BlockPosrelativePos=pos.relative\(direction,i\);"
        r"if\(!level.getBlockState\(relativePos\).is\(Blocks.AIR\)\)\{BlockStaterelativeState=level.getBlockState\(relativePos\);"
        r"if\(!relativeState.is\(TagInit.Blocks.(\w+)\)\)level.destroyBlock\(relativePos,(true|false)\);\}\}\}\}\}",raw)
    center=re.search(r"mainBlockPos.relative\(centerDirection,(-?\d+)\);",method(gate,"getCenterPos"))
    if not center:raise ValueError("Review Java gate center cell")
    tags=source(common/"init/TagInit.java").split("class Blocks",1)[1].split("class ",1)[0]
    immune="sgjourney:"+re.search(rf'\b{tag}\s*=\s*tag\("([\w/-]+)"\)',tags)[1]
    parents={}
    for f in (common/"blocks").rglob("*.java"):
        m=re.search(r"\bclass\s+(\w+)(?:<[^{}]*?>)?\s+extends\s+(\w+)",source(f))
        if m:parents[m[1]]=m[2]
    def protected(cls):
        while cls in parents:
            if cls==origin:return True
            cls=parents[cls]
        return False
    ids=[f"sgjourney:{id}" for _,id,cls in re.findall(r'\b(\w+)\s*=\s*(?:BLOCKS\.register|register\w*)\("([\w/-]+)",\s*\(\)\s*->\s*new\s+(\w+)\(',source(common/"init/BlockInit.java")) if protected(cls)]
    if not ids or not all(isinstance(i,int) and i>=0 for i in depths):raise ValueError("Unsupported Java gate classes / depth")
    from stage_gate_frames import DIRECTIONS
    out=f"""const DEPTHS:&[i32]=&{depths};
const WIDTH:std::ops::RangeInclusive<i32>={width_lo}..={width_hi};
const HEIGHT:std::ops::RangeInclusive<i32>={height_lo}..={height_hi};
const CENTER:i32={center[1]};
const AXIS_X:bool={str(axis[1]=="X").lower()};
const ACROSS:[[i32;3];2]=[{list(DIRECTIONS[axis[2].lower()])},{list(DIRECTIONS[axis[3].lower()])}];
const PROTECTED_ORIGINS:&[&str]=&{json.dumps(sorted(set(ids)))};
const IMMUNE:&str={json.dumps(immune)};
const DROPS:bool={drops};
"""
    dest=pack/"src/kawoosh_blocks_generated.rs";dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(out,encoding="utf8")
    from stage_kawoosh_living import stage as stage_living
    living = stage_living(common, pack, [float(amplitude)*math.sin(math.pi*t/duration) for t in range(duration+1)])
    return {"living":living,"java":"AbstractStargateEntity.destroyBlocks","depth_by_tick":depths,"width":[int(width_lo),int(width_hi)],"height":[int(height_lo),int(height_hi)],
            "protected_column_roots":sorted(set(ids)),"immunity_tag":immune,"drops":drops=="true","config":policy(common)[0]}
