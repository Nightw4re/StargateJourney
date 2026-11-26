"""Extract the entity selection, reverse-travel and shielding identifiers the Java uses."""
import json
import re
from stage_mesh import source
from stage_machine_harvest import method


def match(rx,text):
    found=re.search(rx,text)
    if not found:raise ValueError("Changed Java traveler policy: "+rx)
    return found[1]


def ring_trigger(java):
    common=java/"common"
    namespace=match(r'MODID\s*=\s*"([^"]+)"',source(java/"StargateJourney.java"))
    identifier=match(r'\bTRANSPORT_CRITERION_TRIGGER\s*=\s*TRIGGER_TYPES\.register\("([^"]+)"',source(common/"init/AdvancementInit.java"))
    connection=source(common/"sgjourney/TransporterConnection.java")
    kinds=dict(re.findall(r'\b([A-Z][A-Z_]+)\("([a-z_]+)"\s*,',connection))
    if not {"DIMENSIONAL","SYSTEM_WIDE"}<=kinds.keys():raise ValueError("Changed Java transporter connection types")
    return namespace+":"+identifier,kinds


def travel_options(common):
    stargate = source(common / "sgjourney/StargateConnection.java")
    wormhole = source(common / "sgjourney/Wormhole.java")
    config = source(common / "config/CommonStargateConfig.java")
    info = source(common / "sgjourney/StargateInfo.java")
    enum = match(r"enum\s+WormholeTravel\s*\{([^;]+);", info)
    modes = tuple(part.strip() for part in enum.split(","))
    if len(modes) != 3 or set(modes) != {"DISABLED", "CREATIVE_ONLY", "ENABLED"}:
        raise ValueError("Review the Java wormhole travel modes")
    inbound = match(r'dialedStargate\.doWormhole\(this,\s*true,\s*CommonStargateConfig\.(\w+)\.get\(\)\)', stargate)
    killed = match(r'if\(CommonStargateConfig\.(\w+)\.get\(\)\)', method(wormhole, "handleReverseWormhole"))

    builder = r'server\s*(?:\.comment\(\s*"[^"]*"\s*\)\s*)*'
    modes_config = re.search(rf'\b{re.escape(inbound)}\s*=\s*{builder}\.defineEnum\("server\.([\w.-]+)",\s*WormholeTravel\.(\w+)\)', config)
    deaths_config = re.search(rf'\b{re.escape(killed)}\s*=\s*{builder}\.define\("server\.([\w.-]+)",\s*(true|false)\)', config)
    if not modes_config or modes_config[2] not in modes or not deaths_config:
        raise ValueError("Review the original server settings for reverse wormhole travel")
    return (*modes_config.groups(), modes), (deaths_config[1], deaths_config[2] == "true")


def stage(java, out):
    common=java/"common"
    wormhole=source(common/"sgjourney/Wormhole.java")
    candidates=method(source(common/"block_entities/stargate/AbstractStargateEntity.java"),"findWormholeCandidates")
    if "getEntitiesOfClass(Entity.class,localBox,entity->entity.isAlive()&&" not in candidates:
        raise ValueError("Changed Java wormhole candidate selection")
    reverse=method(wormhole,"handleReverseWormhole")
    tags=source(common/"init/TagInit.java");damage=source(common/"init/DamageSourceInit.java")
    ns=match(r'MODID\s*=\s*"([^"]+)"',source(java/"StargateJourney.java"))
    def tag(body):
        field=match(r'getType\(\)\.is\(TagInit\.Entities\.(\w+)\)',body)
        return ns+":"+match(r'\b'+field+r'\s*=\s*tag\("([^"]+)"\)',tags)
    def damage_id(function):
        field=match(r'DamageSourceInit.damageSource\(server,DamageSourceInit\.(\w+)\)',method(wormhole,function))
        return ns+":"+match(r'\b'+field+r'\s*=\s*[^;]+?sgjourneyLocation\("([^"]+)"\)',damage)
    entry=method(wormhole,"shouldWormhole")
    if "traveler.isPassenger()||" not in entry:raise ValueError("Java no longer excludes riders on entry")
    messages = re.findall(r'Component.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.(\w+)\)', reverse)
    if len(messages) != 2 or messages[0] != messages[1]:
        raise ValueError("Review Java reverse travel messages for protected and nonlethal travelers")
    reverse_message, reverse_color = messages[0]
    rows={"IGNORE":tag(candidates),"NO_TRAVEL":tag(entry),"IGNORE_REVERSE":tag(method(wormhole,"wormholeEntity")),
          "REVERSE_DAMAGE":damage_id("handleReverseWormhole"),"IRIS_DAMAGE":damage_id("handleShielding"),
          "REVERSE_MESSAGE":reverse_message,"REVERSE_MESSAGE_COLOR":reverse_color.lower()}
    stats=source(common/"init/StatisticsInit.java")
    entries=re.findall(r'\b(\w+)\s*=\s*STATISTICS\.register\("([^"]+)",\s*\(\)\s*->\s*register(?:Default|Distance)Statistic\("([^"]+)"\)\)',stats)
    if not entries or any(a!=b for _,a,b in entries):raise ValueError("Invalid Java custom stat declaration")
    registered={name:ns+":"+ident for name,ident,_ in entries}
    for java_type,func,output in ((wormhole,"transportPlayer","GATE"),(source(common/"sgjourney/Transporting.java"),"transportPlayer","RING")):
        body=method(java_type,func)
        rows[output+"_USES"]=registered[match(r'player.awardStat\(StatisticsInit\.(\w+).get\(\)\);',body)]
        rows[output+"_DISTANCE"]=registered[match(r'player.awardStat\(StatisticsInit\.(\w+).get\(\),\(int\)distanceTraveled\*100\);',body)]
    rows["IRIS_HITS"]=registered[match(r'player.awardStat\(StatisticsInit\.(\w+).get\(\)\);',method(wormhole,"handleShielding"))]
    rows["REVERSE_HITS"]=registered[match(r'player.awardStat\(StatisticsInit\.(\w+).get\(\)\);',reverse)]
    rows["RING_TRIGGER"],kinds=ring_trigger(java)
    for name in ("DIMENSIONAL","SYSTEM_WIDE"):rows["RING_"+name]=kinds[name]
    out.write_text("// Generated from Java Wormhole, TagInit and DamageSourceInit.\n"
                   + "".join(f"pub(crate) const {k}:&str={json.dumps(v)};\n" for k,v in rows.items())
                   + "pub(crate) const CUSTOM_STATS:&[&str]=&"+json.dumps(list(registered.values()))+";\n",
                   encoding="utf-8")

