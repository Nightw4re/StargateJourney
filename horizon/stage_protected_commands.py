"""Convert both registered protection commands and audit destructive Stellar Update prerequisites."""
import json
import re
from stage_assets import stage_translations
from stage_mesh import source
from stage_machine_harvest import method
from stage_protected_explosions import classes


def stage(java,assets,pack):
    mod=source(java/"StargateJourney.java")
    ns=re.search(r'\bMODID\s*=\s*"([^"]+)"',mod)[1]
    common=java/"common"
    commands=source(common/"init/CommandInit.java")
    blocks=classes(common/"block_entities")
    for _,_,c in blocks.values():
        if re.search(r'public\s+void\s+setProtected\(',c) and method(c,"setProtected")!="this.isProtected=isProtected;":
            raise ValueError("Review updated Java protective state mutation")
    registered=re.findall(r'dispatcher.register\(Commands.literal\(StargateJourney.MODID\)\s*'
        r'\.then\(Commands.literal\("([^"]+)"\)\.requires\(\w+\s*->\s*\w+\.hasPermission\((\d+)\)\)\s*'
        r'\.then\(Commands.literal\("([^"]+)"\)\s*\.then\(Commands.argument\("([^"]+)",\s*BlockPosArgument.blockPos\(\)\)\s*'
        r'\.executes\(CommandInit::(\w+)\)',commands)
    records=[]
    callbacks=[]
    keys=[]
    deny=set()
    for branch,level,action,arg,handler in registered:
        run=method(re.sub(r"\s+throws\s+CommandSyntaxException\s*\{","{",commands),handler)
        if "instanceofProtectedBlock" not in run:continue
        parsed=re.fullmatch(r'ServerLevellevel=context.getSource\(\).getLevel\(\);'
            r'BlockPospos=BlockPosArgument.getLoadedBlockPos\(context,"([^"]+)"\);BlockStatestate=level.getBlockState\(pos\);'
            r'if\(state.getBlock\(\)instanceofProtectedBlockprotectedBlock\)\{ProtectedBlockEntityblockEntity=protectedBlock.getProtectedBlockEntity\(level,pos,state\);'
            r'if\(context.getSource\(\).isPlayer\(\)&&blockEntity.hasPermissions\(context.getSource\(\).getPlayer\(\),true\)\)\{'
            r'blockEntity.setProtected\((true|false)\);context.getSource\(\).sendSuccess\(\(\)->Component.translatable\("([^"]+)"\).withStyle\(ChatFormatting.(\w+)\),true\);\}\}'
            r'elsecontext.getSource\(\).sendSuccess\(\(\)->Component.translatable\("([^"]+)"\).withStyle\(ChatFormatting.(\w+)\),true\);returnCommand.SINGLE_SUCCESS;',run)
        if not parsed or parsed[1]!=arg:raise ValueError(f"Changed Java command {handler}")
        records.append((branch,action,arg,int(level),*parsed.groups()[1:]))
        callbacks.append(handler)
    if {r[4] for r in records}!={"true","false"}:raise ValueError("Missing original protection operations")
    for _,_,c in blocks.values():
        if not re.search(r'public\s+boolean\s+hasPermissions\(',c):continue
        deny.update(re.findall(r'displayClientMessage\(Component.translatable\("([^"]+)"\).withStyle\(ChatFormatting.(\w+)\),true\)',method(c,"hasPermissions")))
    if len(deny)!=1:raise ValueError("Review per-device denial messages")
    denied,color=deny.pop();keys.append(denied)
    rows=[]
    for branch,action,arg,level,value,yes,yc,no,nc in records:
        path=[ns,branch,action]
        usage=" ".join(path)+f" <{arg}:block_pos>"
        keys.extend([yes,no])
        rows.append(f'    CommandSpec {{usage:{json.dumps(usage)}, path:&{json.dumps(path)}, argument:{json.dumps(arg)}, permission:{level},'
            f' value:{value}, changed:({json.dumps(yes)},{json.dumps(yc.lower())}), unsupported:({json.dumps(no)},{json.dumps(nc.lower())})}},')
    rows+=["];",f'const DENIED:(&str,&str)=({json.dumps(denied)},{json.dumps(color.lower())});']
    (pack/"src/protected_commands_generated.rs").write_text("const COMMANDS:&[CommandSpec]=&[\n"+"\n".join(rows)+"\n",encoding="utf8")
    stage_translations(assets,pack/"assets"/ns,keys)
    report={"protected_commands":[" ".join([ns,r[0],r[1]]) for r in records],"java_callbacks":callbacks,
            "sdk_gaps":["Command feedback is routed to its issuing source. The prepared Commands facade has no sendSuccess admin broadcast flag.", "The prepared command event supplies the originating player, console, function or block. Its resolved execute-as entity is not exposed, so redirected command ownership can differ from Java CommandSourceStack.getPlayer()."]}
    if "CommandInit::forceStellarUpdate" in commands:
        data=source(common/"data/StargateNetwork.java")
        operations=["terminate(server,StargateInfo.Feedback.CONNECTION_ENDED_BY_NETWORK.withInfo())",
            "eraseUniverseInfo()","generateUniverseInfo()","eraseNetwork()","resetStargates()","updateVersion()","preloadStargates()","this.setDirty()"]
        update=method(data,"stellarUpdate")
        positions=[update.find(step) for step in operations]
        if -1 in positions or sorted(positions)!=positions:
            raise ValueError("Changed ordered Stellar Update operations; re-evaluate command support")
        generation=method(source(common/"data/Universe.java"),"generateNewAddressRegion")
        if "dimension.hashCode()" not in generation:
            raise ValueError("Stellar Update no longer needs the original ResourceKey identity; re-evaluate native regeneration")
        report["deferred_commands"]={"forceStellarUpdate":"Java terminates live connections, erases and regenerates Universe regions, clears the network, resets and validates saved block entities and interfaces, updates its version and preloads stargates. Regeneration samples original JVM ResourceKey.hashCode and can yield different galaxies or origins for the same persisted dimension. The command is not offered before all prerequisites are reproducible."}
    return report
