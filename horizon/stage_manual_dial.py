"""Export manual dialing from entities actually accepted by Java's rotating-block instanceof check."""
import json
import re
from stage_mesh import source, body
from stage_assets import stage_sounds


def match(pattern,text):
    got=re.search(pattern,text,re.S)
    if not got:raise ValueError("Changed manual gate source: "+pattern)
    return got


def method(text,name):
    head=match(r"\b(?:int|void|boolean) "+name+r"\([^)]*\)\s*\{",text)
    return body(text,head.end()-1)[0]


def symbol_function(entity,rotating,units,count):
    text=method(entity if "int getCurrentSymbol()" in entity else rotating,"getCurrentSymbol")
    text=text.replace("this.","").replace("stepsPerSymbol",str(units//count)).replace("symbolAddition",str(units//count//2)).replace("totalSymbols",str(count))
    text=re.sub(r"\bint (\w+) =","let "+r"\1 =",text)
    text=re.sub(r"if\(([^()]+)\)\s*(return -?\d+;)",r"if \1 { \2 }",text)
    if not re.fullmatch(r"[\w\s=+*/%(){};<|>-]+",text):
        raise ValueError("Changed manual symbol indexing expressions")
    return text


def edge_function(java_body):
    """Translate nested Java if/else statements over signal inputs to a pure native decision."""
    text=re.sub(r"if\(!this.level.isClientSide\(\)\)\s*updateClient\(\);","",java_body)
    calls={"openChevron();":"Open","closeChevron();":"Close",
           "directEngageSymbol(getCurrentSymbol(), true, StargateInfo.ChevronSound.ENGAGE);":"Encode",
           "disconnectStargate(StargateInfo.Feedback.CONNECTION_ENDED_BY_POINT_OF_ORIGIN.withInfo());":"Disconnect"}
    for call,action in calls.items():text=text.replace(call,f"return Edge::{action};")
    text=text.replace("this.previousSignalStrength","previous").replace("this.signalStrength","current")
    text=text.replace("getCurrentSymbol()","symbol").replace("getAddress().getLength()", "length").replace("isConnected()","connected")
    text=text.strip()
    def statement(rest):
        rest=rest.lstrip()
        if rest.startswith("{"):
            nested,end=body(rest,0)
            return sequence(nested),rest[end:].lstrip()
        test=re.match(r"if\s*\(",rest)
        if test:
            start=test.end()
            depth=1
            for end in range(start,len(rest)):
                depth+=(rest[end]=="(")-(rest[end]==")")
                if depth==0:break
            if depth:raise ValueError("Unbalanced Java manual condition")
            condition=rest[start:end]
            if not re.fullmatch(r"[\d\s!=<>&|()]+|(?:current|previous|symbol|length|connected|[\d\s!=<>&|()])+",condition):
                raise ValueError("Unexpected Java manual condition "+condition)
            yes,rest=statement(rest[end+1:])
            out=f"if {condition} {{{yes}}}"
            if rest.startswith("else"):
                no,rest=statement(rest[4:]);out+=f" else {{{no}}}"
            return out,rest
        action=re.match(r"return Edge::\w+;",rest)
        if not action:raise ValueError("Unsupported Java manual statement "+rest[:100])
        return action[0],rest[action.end():].lstrip()
    def sequence(rest):
        out=[]
        while rest.strip():
            piece,rest=statement(rest)
            out.append(piece)
        return "\n".join(out)
    return sequence(text)+"\nEdge::Nothing"


def redstone_policy(common):
    """Follow the upstream setting tested before RotatingStargateEntity records the input."""
    from stage_creative_settings import Settings
    update = method(source(common/"block_entities/stargate/RotatingStargateEntity.java"), "updateSignal")
    guard = re.match(r"\s*if\s*\(\s*!CommonStargateConfig\.(\w+)\.get\(\)\s*\)\s*return;\s*if\s*\(this\.signalMap\.containsKey\(part\)\)", update)
    if not guard:
        raise ValueError("Review RotatingStargateEntity.updateSignal configuration guard")
    settings = Settings(common)
    key = settings.reference("CommonStargateConfig", guard[1])
    kind, default, _, _ = settings.rows[key]
    if kind != "Bool":
        raise ValueError("Expected a boolean redstone dialing setting")
    return key, bool(default)


def stage(java,pkg):
    c=java/"common"
    rotating=source(c/"block_entities/stargate/RotatingStargateEntity.java")
    directions=source(c/"sgjourney/RotationDirection.java")
    rotate=method(rotating,"rotate")
    # rotateToTarget precedes the zero-argument rotate overload.
    direction=match(r"signalStrength > (\d+) && this.signalStrength < (\d+)\).*?signalStrength > (\d+)\)\s*rotate\(RotationDirection\.(\w+)\);\s*else\s*rotate\(RotationDirection\.(\w+)\)",rotate)
    lo,hi,turn=map(int,direction.groups()[:3])
    signs={key:int(n) for key,n in re.findall(r"(\w+)\(true, \(byte\) (-?\d+)\)",directions)}
    step=int(match(r"return (\d+);",method(rotating,"rotationStep"))[1])
    generic_edge=match(r"signalStrength == (\d+) && this.previousSignalStrength != this.signalStrength",method(rotating,"manualDialing"))
    info=source(c/"sgjourney/StargateInfo.java")
    lines=[f"pub const ENCODE_SIGNAL:i32={generic_edge[1]};",
           f"pub fn direction(signal:i32)->i32{{if signal<={lo} || signal>={hi}{{0}}else if signal>{turn}{{{signs[direction[4]]}}}else{{{signs[direction[5]]}}}}}"]
    for key in ["SYMBOL_ENCODED","SYMBOL_IN_ADDRESS","INVALID_ADDRESS","SYMBOL_OUT_OF_BOUNDS","INCOMPLETE_ADDRESS","CHEVRON_OPENED","CHEVRON_ALREADY_OPENED","CHEVRON_ALREADY_CLOSED","CONNECTION_ENDED_BY_POINT_OF_ORIGIN"]:
        value=match(r"\b"+key+r"\((-?\d+),",info)[1]
        lines.append(f"pub const {key}:i32={value};")
    blocks=source(c/"init/BlockInit.java")
    dialing=source(c/"sgjourney/Dialing.java")
    order=match(r"DEFAULT_CHEVRON_CONFIGURATION\s*=\s*(\w+);",dialing)[1]
    nums=[int(i) for i in re.findall(r"\d+",match(order+r" = new int \[\] \{([^}]+)\};",dialing)[1])]
    lines.append(f"pub const DEFAULT_CHEVRONS:&[usize]=&{nums};")
    rows=[]
    converted=set()
    for f in sorted((c/"block_entities/stargate").glob("*StargateEntity.java")):
        entity=source(f)
        if not re.search(r"class \w+ extends RotatingStargateEntity<",entity):continue
        family=f.stem.removesuffix("StargateEntity")
        pair=[]
        for suffix,base in [("Block","BaseBlock"),("RingBlock","RingBlock")]:
            cls=family+"Stargate"+suffix
            code=source(c/f"blocks/stargate/{cls}.java")
            if f"extends RotatingStargate{base}" not in code:break
            link=match(r'(?:register\w+Block|BLOCKS\.register)\("([^"]+)",\s*\(\)\s*->\s*new '+cls+r"\(",blocks)[1]
            pair.append("sgjourney:"+link)
        if len(pair)!=2:continue
        units=int(match(r"MAX_ROTATION = (\d+);",entity)[1])
        count=int(match(r"TOTAL_SYMBOLS = (\d+);",entity)[1])
        fn=family.lower()+"_symbol"
        lines.append(f"fn {fn}(rotation:i32)->i32{{{symbol_function(entity,rotating,units,count)}}}")
        manual_step=step
        if "int rotationStep()" in entity:
            fast=match(r"FAST_ROTATION \? \(this.rotationDirection.isRotating \? (\d+) : (\d+)\) : (\d+)",method(entity,"rotationStep"))
            if fast[2]!=fast[3]:raise ValueError("Review manual Universe speed configuration")
            manual_step=int(fast[2])
        release="void manualDialing()" in entity
        if release:
            pulse=method(entity,"manualDialing")
            if f"signalStrength == {generic_edge[1]} && (getCurrentSymbol() != 0 || getAddress().getLength() > 0)" not in pulse or not re.search(r"signalStrength == 0 && this.previousSignalStrength == "+generic_edge[1]+r"\)\s*closeChevron\(\);",pulse):
                raise ValueError("Changed release-to-encode manual gate")
        mode=family.lower()+"_edge" if release else "rotating_edge"
        if mode not in converted:
            action=edge_function(method(entity if release else rotating,"manualDialing"))
            lines.append(f"fn {mode}(previous:i32,current:i32,connected:bool,symbol:i32,length:usize)->super::Edge{{use super::Edge;{action}}}")
            converted.add(mode)
        base_id,ring_id=pair
        assets=java.parents[3]/"resources/assets/sgjourney"
        label=base_id.split(":")[1].removesuffix("_stargate")
        variant=json.loads((assets/f"sgjourney/stargate_variant/{label}/{label}.json").read_text())
        def sound(key):
            field=variant.get(key,{}).get("default")
            return f"Some({json.dumps(field)})" if field else "None"
        events={variant[n]["default"] for n in ("chevron_engaged_sounds","chevron_open_sounds","chevron_close_sounds") if n in variant}
        stage_sounds(assets,pkg/"assets/sgjourney",events)
        rows.append(f'Profile{{base:{json.dumps(base_id)},ring:{json.dumps(ring_id)},units:{units},count:{count},step:{manual_step},symbol:{fn},edge:{mode},'
                    +f'release:{str(release).lower()},lock:{sound("chevron_engaged_sounds")},open:{sound("chevron_open_sounds")},close:{sound("chevron_engaged_sounds")}}}')
    if not rows:raise ValueError("No original manually rotating gate")
    lines.append("pub const PROFILES:&[Profile]=&["+ ",\n".join(rows)+"];")
    (pkg/"src/manual_dial_generated.rs").write_text("\n".join(lines)+"\n",encoding="utf-8")
    return len(rows)
