"""Compile the original StargateNetwork chunk search into an ordered perimeter table."""
from pathlib import Path
import re
import json
from stage_mesh import source
from stage_dhd_memory import feedback_ordinals
from stage_generation_config import load_generation_settings


def generate(common, output, config_file=None):
    network=(common/"data/StargateNetwork.java").read_text(encoding="utf-8")
    config=(common/"config/CommonGenerationConfig.java").read_text(encoding="utf-8")
    compact=re.sub(r"\s+", "", network)
    if "shouldPreLoadStargateStructures()&&getStargatesInDimension(dimension).isEmpty()" not in compact:
        raise ValueError("Changed Java gate preload eligibility")
    search=re.search(r"findNearestMapStructure\(structureTag,newBlockPos\(xOffset\*(\d+),0,zOffset\*\1\),(\d+),false\)",compact)
    rings=re.search(r"for\(intradius=0;radius<=(\d+);radius\+\+\)\{searchEdges",compact)
    if not search or not rings:
        raise ValueError("Changed Java nearest structure or scan radius")
    size,radius=map(int,search.groups())
    settings=load_generation_settings(common,config_file)
    field, enabled, disabled = re.search(r"findStargatesInLevel\(level,CommonGenerationConfig\.(\w+)\.get\(\)\?TagInit\.Structures\.(\w+):TagInit\.Structures\.(\w+)\);",compact).groups()
    tags = source(common/"init/TagInit.java").split("class Structures",1)[1]
    def tag(name):
        value = re.search(r"TagKey<Structure>\s+"+re.escape(name)+r'\s*=\s*tag\("([^"]+)"\)',tags)[1]
        if "StargateJourney.sgjourneyLocation(name)" not in tags: raise ValueError("Changed structure tag namespace")
        namespace=re.search(r'\bMODID\s*=\s*"([^"]+)"',source(common.parent/"StargateJourney.java"))[1]
        return namespace+":"+value
    selected=tag(enabled if settings.value(field) else disabled)
    dialing=re.sub(r"\s+","",source(common/"sgjourney/Dialing.java"))
    if "ConnectionRules.searchesRegionalStructures(mustBeLoaded,StargateNetwork.get(server).hasStargatesInRegion(dialedRegion.getResourceKey()))" not in dialing or "StargateNetwork.findStargatesInLevel(" not in dialing: raise ValueError("Changed regional search eligibility")
    info=source(common/"sgjourney/StargateInfo.java")
    ordinals=feedback_ordinals(info)
    def feedback(condition):
        name=re.search(re.escape(condition)+r"returnresetStargate\(action,dialingStargate,StargateInfo.Feedback\.(\w+)\)",dialing)[1]
        severity,suffix=re.search(r"\b"+name+r'\(-?\d+, FeedbackType\.(\w+), "([^"]+)"\)',info).groups()
        prefix,major,minor=re.search(r'Component\.translatable\("([^"]+)" \+ feedback,\s*additionalInfo\)\.withStyle\(majorError \? ChatFormatting\.(\w+) : ChatFormatting\.(\w+)\)',info).groups()
        return f'({ordinals[name]},{json.dumps(prefix+suffix)},{json.dumps((major if severity=="MAJOR_ERROR" else minor).lower())})'
    member_walk = ("for(SpaceLocationspaceLocation:dialedRegion.getSpaceLocations()){"
                   "ResourceKey<Level>levelKey=spaceLocation.getDimension();if(server.levelKeys().contains(levelKey)){"
                   "StargateNetwork.findStargatesInLevel(Objects.requireNonNull(server.getLevel(levelKey)));dimensions++;}}")
    if member_walk not in dialing or "returngetPreferredStargate(server,dialingStargate,dialedRegion,addressType,doKawoosh,mustBeLoaded,action);" not in dialing:
        raise ValueError("Review the original search dimension traversal and retry")
    errors={"NO_DIMS":feedback("if(dimensions==0)"),"NO_GATES":feedback("if(stargates.isEmpty())")}
    center=[]
    for axis in ("x","z"):
        key=re.search(r"int"+axis+r"Offset=CommonGenerationConfig\.(\w+)\.get\(\);",compact)[1]
        center.append(size*settings.value(key))
    method=compact.split("voidsearchEdges(")[1].split("publicstaticvoidfindStargatesInLevel(")[0]
    if "if(radius==0)addStargatesFromChunk(level,xCenter,yCenter,stargates)" not in method:
        raise ValueError("Changed search center")
    expressions=re.findall(r"for\(int([xy])=([^;]+);\1(<=|>=)([^;]+);\1(\+\+|--)\)\{if\(addStargatesFromChunk\(level,([^,]+),([^,]+),stargates\)\)return;",method)
    if len(expressions)!=4 or "stargates.add(stargate);returntrue;" not in compact:
        raise ValueError("Changed original chunk perimeter or first gate selection")
    rows=[(0,0,0)]
    for ring in range(1,int(rings[1])+1):
        variables={"xMin":-ring,"yMin":-ring,"xMax":ring,"yMax":ring}
        def evaluate(expr):
            match=re.fullmatch(r"(\w+?)([+-]\d+)?",expr)
            return variables[match[1]]+int(match[2] or 0)
        for var,start,cmp,stop,inc,x,y in expressions:
            step=1 if inc=="++" else -1
            if (step==1)!=(cmp=="<="): raise ValueError("Unsupported Java search increment")
            for value in range(evaluate(start),evaluate(stop)+step,step):
                variables[var]=value
                rows.append((ring,evaluate(x),evaluate(y)))
    if len({(x,z) for _,x,z in rows}) != (int(rings[1])*2+1)**2:
        raise ValueError("Java search no longer covers unique concentric chunk perimeters")
    output.write_text(f'pub(super) const DIAL_TAG:&str={json.dumps(selected)};\n'
                      + "".join(f"pub(super) const {k}:(i32,&str,&str)={v};\n" for k,v in errors.items())
                      +f"pub(super) const RADIUS:i32={radius};\npub(super) const ORIGIN:[i32;3]=[{center[0]},0,{center[1]}];\n"
                      +f"pub(super) const SIZE:i32={size};\npub(super) const CELLS:&[(i32,i32,i32)]=&{rows!r};\n",encoding="utf-8")
    return {"dial_tag":selected,"config_key":settings.fields[field].key,"search_radius":radius,"origin":[center[0],0,center[1]],"perimeter_cells":len(rows)}
