"""Convert Java's Stargate Network administrator command registrations."""
import json
import re

from stage_assets import stage_translations
from stage_mesh import source
from stage_machine_harvest import method


def stage(java, assets, pack):
    mod = source(java / "StargateJourney.java")
    namespace = re.search(r'\bMODID\s*=\s*"([^"]+)"', mod)[1]
    common = java / "common"
    commands = source(common / "init/CommandInit.java")
    normalized = re.sub(r"\s+throws\s+CommandSyntaxException\s*\{", "{", commands)
    network = source(common / "data/StargateNetwork.java")
    parser = source(common / "command/AddressArgumentType.java")
    error = re.search(r'ERROR_NOT_COMPLETE\s*=\s*new SimpleCommandExceptionType\(Component.translatable\("([^"]+)"\)', parser)[1]
    if method(parser.replace(" throws CommandSyntaxException", ""),"parse") != ("Address.Immutableaddress=Address.Immutable.read(reader);"
            "if(addressType==Address.Type.ADDRESS_INVALID&&address.getType()!=Address.Type.ADDRESS_INVALID)returnaddress;"
            "if(address.getType()==addressType)returnaddress;throwERROR_NOT_COMPLETE.createWithContext(reader);"):
        raise ValueError("Review original admin address argument parser")
    if method(network,"setPrimaryAddressForDimension") != ("AddressRegionaddressRegion=Universe.get(server).getAddressRegionFromDimension(dimension);"
            "if(addressRegion==null)returnfalse;returnsetPrimaryAddressForAddressRegion(addressRegion.getResourceKey(),primaryAddress);"):
        raise ValueError("Review Java primary address dimension lookup")
    if method(network,"setPrimaryAddressForAddressRegion") != (
            "if(primaryAddress!=null&&primaryAddress.getType()!=Address.Type.ADDRESS_9_CHEVRON)returnfalse;"
            "RegionStargatesregionStargates=this.regionStargates.get(addressRegionKey);if(regionStargates==null)returnfalse;"
            "StargateNetworkSettingssettings=StargateNetworkSettings.get(server);if(primaryAddress==null){regionStargates.primaryStargate=null;"
            "settings.setPrimaryAddress(addressRegionKey,null);}elseif(primaryAddress.equals(settings.getPrimaryAddress(addressRegionKey)))returnfalse;"
            "else{regionStargates.primaryStargate=regionStargates.findStargate(primaryAddress);settings.setPrimaryAddress(addressRegionKey,primaryAddress);}returntrue;"):
        raise ValueError("Review original primary mutation, including unknown addresses and repeated assignment")
    mutation=method(network,"setPrimaryAddressForAddressRegion")
    # Preserve the original rejection order. The adapter supplies only registry facts.
    facts={
        "primaryAddress!=null&&primaryAddress.getType()!=Address.Type.ADDRESS_9_CHEVRON":"!valid",
        "regionStargates==null":"!allocated",
        "primaryAddress.equals(settings.getPrimaryAddress(addressRegionKey))":"repeated",
    }
    guards=re.findall(r'if\(((?:[^()]|\([^()]*\)|\([^()]*\([^()]*\)[^()]*\))+)\)returnfalse;',mutation)
    if set(guards)!=set(facts):
        raise ValueError("Unrecognized Java primary mutation guards")
    predicate=" ".join("if "+facts[g]+" {return false}" for g in guards)
    output = [f'const ARG_ERROR:&str={json.dumps(error)};',
              f'pub(crate) fn can_set_primary(allocated:bool,valid:bool,repeated:bool)->bool{{{predicate} true}}',
              f'const ADDRESS_NINE:&str="{namespace}:address_9_chevron";',
              'const SPECS:&[Spec]=&[']
    handlers = {"disconnectStargate":"Disconnect", "setPrimaryStargate":"SetPrimary", "unsetPrimaryStargate":"UnsetPrimary", "getPrimaryStargate":"GetPrimary"}
    registered = set()
    labels = {error}
    for tree in commands.split("dispatcher.register(")[1:]:
        tree = tree.split(";")[0]
        handler = re.search(r"\.executes\(CommandInit::(\w+)\)", tree)
        if not handler or handler[1] not in handlers:
            continue
        handler = handler[1]
        path = []
        for value in re.findall(r"Commands.literal\(([^()]+)\)", tree):
            if value == "StargateJourney.MODID":
                path.append(namespace)
            elif value.startswith('"'):
                path.append(json.loads(value))
            else:
                path.append(re.search(r"\b" + re.escape(value) + r'\s*=\s*"([^"]+)"', commands)[1])
        permission = int(re.search(r"hasPermission\((\d+)\)", tree)[1])
        if handler == "disconnectStargate":
            address = re.search(r'Commands.argument\("([^"]+)",\s*new AddressArgumentType\(Address.Type.ADDRESS_9_CHEVRON\)\)', tree)[1]
            bypass = re.search(r'Commands.argument\("([^"]+)",\s*BoolArgumentType.bool\(\)\)', tree)[1]
            body = method(normalized,handler)
            if not (tree.count("Commands.argument(")==2 and f'AddressArgumentType.getAddress(context,"{address}")' in body
                    and f'BoolArgumentType.getBool(context,"{bypass}")' in body
                    and 'StargateNetwork.get(level).getStargate(stargateAddress)' in body
                    and 'feedback=bypass?stargate.bypassDisconnectStargate(StargateInfo.Feedback.CONNECTION_ENDED_BY_DISCONNECT.withInfo()):stargate.disconnectStargate(StargateInfo.Feedback.CONNECTION_ENDED_BY_DISCONNECT.withInfo())' in body):
                raise ValueError("Review disconnect source selection or bypass behavior")
            messages = re.findall(r'Component.translatable\("([^"]+)"\).*?\.withStyle\(ChatFormatting\.(\w+)\),true\)',body)
            if len(messages)!=2 or 'feedback.getMessageComponent()' not in body:
                raise ValueError("Review disconnect feedback")
            usage=" ".join(path+[f"<{address}:{namespace}:address_9_chevron>",f"<{bypass}:boolean>"])
            rows=",".join('('+json.dumps(key)+','+json.dumps(color.lower())+')' for key,color in messages)
            output.append('Spec{usage:'+json.dumps(usage)+',path:&'+json.dumps(path)+',permission:'+str(permission)+',dim:"",address:'+json.dumps(address)+',flag:'+json.dumps(bypass)+',action:Action::Disconnect,messages:&['+rows+']},')
            labels.update(key for key,color in messages)
            registered.add(handler)
            continue
        args = re.findall(r'Commands.argument\("([^"]+)",\s*(DimensionArgument.dimension\(\)|new AddressArgumentType\(Address.Type.ADDRESS_9_CHEVRON\))\)',tree)
        if len(args) != tree.count("Commands.argument(") or len(args) != (2 if handler=="setPrimaryStargate" else 1):
            raise ValueError(f"Review Java {handler} signature")
        usage = path + ["<"+name+":"+("id" if arg.startswith("Dimension") else f"{namespace}:address_9_chevron")+">" for name,arg in args]
        java_body = method(normalized,handler)
        target_method = "getPrimaryAddressFromDimension(dimension)" if handler=="getPrimaryStargate" else (
            "setPrimaryAddressForDimension(dimension,"+("address)" if handler=="setPrimaryStargate" else "null)"))
        if target_method not in java_body or f'DimensionArgument.getDimension(context,"{args[0][0]}").dimension()' not in java_body:
            raise ValueError(f"Review Java {handler} dispatch")
        if len(args)>1 and f'AddressArgumentType.getAddress(context,"{args[1][0]}")' not in java_body:
            raise ValueError(f"Review Java {handler} address binding")
        messages=re.findall(r'Component.translatable\("([^"]+)"\)(?:\.append\(Component\.literal\(":"\)\.append\(address\.toComponent\(true\)\)\))?\.withStyle\(ChatFormatting\.(\w+)\),true\)',java_body)
        if len(messages)!=(2 if handler=="getPrimaryStargate" else 1):
            raise ValueError(f"Review Java {handler} feedback components")
        labels.update(key for key,color in messages)
        rows=", ".join('('+json.dumps(key)+','+json.dumps(color.lower())+')' for key,color in messages)
        output.append("Spec{usage:"+json.dumps(" ".join(usage))+",path:&"+json.dumps(path)+",permission:"+str(permission)+","
                      "dim:"+json.dumps(args[0][0])+",address:"+json.dumps(args[1][0] if len(args)>1 else "")+","
                      "flag:\"\",action:Action::"+handlers[handler]+",messages:&["+rows+"]},")
        registered.add(handler)
    if registered != handlers.keys():
        raise ValueError("Missing Java primary command registration")
    output.append("];")
    from stage_dhd_memory import feedback_ordinals
    fallback = method(source(java / "api/stargate/BlockEntityStargate.java"),"noStargateBlockEntity")
    name = re.search(r"returnStargateInfo.Feedback\.(\w+)\.withInfo\(\);",fallback)[1]
    ordinal = feedback_ordinals(source(java / "common/sgjourney/StargateInfo.java"))[name]
    output.append(f"pub(crate) const UNREACHABLE_FEEDBACK:i32={ordinal};")
    target=pack/"src/gate_admin_generated.rs"
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text("\n".join(output)+"\n",encoding="utf8")
    stage_translations(assets,pack/"assets"/namespace,labels)
    return {
        "handlers": sorted(registered),
        "custom_address_argument": f"{namespace}:address_9_chevron",
        "deferred_commands": {"dialStargate": "AbstractStargateEntity.instaDial resets the physical gate, directly engages every symbol with individual feedback and returns the final synchronous engage result. Native Dialling::route can require asynchronous destination tickets after RunModCommandEvent ends. The issuing command source and its result callback cannot be retained through Commands::feedback."},
        "disconnect_limits": ["The physical registry does not represent Java spawner-backed virtual gates. A native unloaded or recovery-reserved physical endpoint returns the original unreachable-block feedback while its state cannot be authenticated."],
    }



