"""Lower ClassicStargateBlock.upgradeStargate and its creative item bindings."""
import hashlib
import json
import unicodedata
import re

from stage_machine_harvest import method
from stage_mesh import source


def upgrade_policy(common, read=None):
    read = source if read is None else read
    rule = method(read(common/"blocks/stargate/ClassicStargateBlock.java"), "upgradeStargate")
    guard = re.search(r'if\(!CommonStargateConfig\.(\w+)\.get\(\)\)', rule)
    if not guard:
        raise ValueError("Review Classic upgrade configuration guard")
    field = guard[1]
    registered = re.search(r'\b' + re.escape(field) +
                           r'\s*=\s*server[^;]*?\.define\("server\.([\w.-]+)",\s*(true|false)\)',
                           read(common/"config/CommonStargateConfig.java"))
    if not registered:
        raise ValueError("Review Classic upgrade server configuration registration")
    return field, registered[1], registered[2]


def decimal_starts(java):
    """The originating parser iterates Java char, not Unicode code points."""
    addr = source(java / "common/sgjourney/Address.java")
    allowed = method(addr, "isAllowedInAddress")
    scan = method(addr, "canBeTransformedToAddress")
    parse = method(addr, "addressStringToIntArray")
    if (allowed != "returncharacter=='-'||Character.isDigit(character);" or
        not re.search(r'ADDRESS_DIVIDER\s*=\s*"-";', addr) or
        scan != ("String[]segments=addressString.split(ADDRESS_DIVIDER);booleanhasLeadingDash=addressString.startsWith(ADDRESS_DIVIDER);"
                 "if(hasLeadingDash&&segments.length>0&&!segments[0].isEmpty())returnfalse;"
                 "for(inti=hasLeadingDash?1:0;i<segments.length;++i){for(intj=0;j<segments[i].length();++j){"
                 "if(!isAllowedInAddress(segments[i].charAt(j)))returnfalse;}}returntrue;") or
        parse != ("if(addressString==null||!canBeTransformedToAddress(addressString))returnnewint[0];"
                  "String[]segments=addressString.split(ADDRESS_DIVIDER);int[]intArray=newint[0];"
                  "for(inti=addressString.startsWith(ADDRESS_DIVIDER)?1:0;i<segments.length;i++){"
                  "if(!segments[i].isEmpty())intArray=ArrayHelper.growIntArray(intArray,Integer.parseInt(segments[i]));}returnintArray;")):
        raise ValueError("Review the Java UTF-16 Stargate address parser")
    # Exhaustively compared with JDK 21 Character.isDigit(char) and Integer.parseInt.
    # Guard the host Python Unicode version without requiring Java during normal conversion.
    digits = bytes(unicodedata.decimal(chr(cp), -2) + 48 for cp in range(65536))
    if hashlib.sha256(digits).hexdigest() != "39b66a5c7cb5cf7b705bec211b8357a1dd2afd96401351d57d95d21a34e93121":
        raise ValueError("Python BMP decimal digits differ from the verified JDK 21 address alphabet")
    return [i for i, digit in enumerate(digits) if digit == ord("0")]


def assembly_audit(common, blocks):
    """Source behavior of the unfinished Classic kit, independent of assembled gate upgrades."""
    base = source(common/"blocks/stargate/ClassicStargateBaseBlock.java")
    use = method(base, "useItemOn")
    choose = re.search(
        r'if\(CommonStargateConfig\.(\w+)\.get\(\)&&stack\.is\(ItemInit\.(\w+)\.get\(\)\)\)\{'
        r'Stringname=stack\.getHoverName\(\)\.getString\(\);if\(address\.fromString\(name\)\.getType\(\)!=Address\.Type\.(\w+)\)', use)
    assignment = re.search(r'if\(address\.getType\(\)==Address\.Type\.(\w+)\)\{stargate\.set9ChevronAddress\(newAddress\.Immutable\(address\)\);'
                           r'if\(!player\.isCreative\(\)\)stack\.shrink\((\d+)\);\}', use)
    block_for = method(base, "getClassicStargateBlock")
    parts = re.fullmatch(r'Blockblock;switch\(part\)\{case([A-Z0-9_,]+)->block=BlockInit\.(\w+)\.get\(\);'
                         r'default->block=BlockInit\.(\w+)\.get\(\);\}returnblock;', block_for)
    checking = method(base, "checkParts")
    if (not choose or not assignment or choose[3] != assignment[1] or not parts or
            "if(BlockEntityList.get(level).containsStargate(address))" not in use or
            "for(Orientationorientation:Orientation.values()){if(checkParts(level,pos,direction,orientation))returnorientation;}" not in method(base, "getPlacementOrientation") or
            "for(StargatePartpart:block.getParts()){if(!part.equals(StargatePart.BASE)&&!(level.getBlockState(part.getRingPos(pos,direction,orientation)).is(getClassicStargateBlock(part))))returnfalse;}" not in checking):
        raise ValueError("Review ClassicStargateBaseBlock assembly and address choice")
    ordered = ("BlockEntityList.get(level).containsStargate(address)", "getPlacementOrientation(level,pos,direction)",
               "level.setBlock(pos,block.defaultBlockState()", "for(StargatePartpart:block.getParts())",
               "BlockInit.CLASSIC_RING.get().defaultBlockState()", "stargate.set9ChevronAddress(",
               "stack.shrink(", "stargate.symbolInfo().setPointOfOrigin(PointOfOrigin.randomPointOfOrigin(level.getServer(),level.dimension()))",
               "stargate.symbolInfo().setSymbols(Symbols.fromDimension(level.getServer(),level.dimension()))",
               "stargate.displayID()", "stargate.addStargateToNetwork()")
    offsets = [use.find(fragment) for fragment in ordered]
    if min(offsets) < 0 or offsets != sorted(offsets):
        raise ValueError("Review Classic kit assembly order and side effects")
    effects = re.findall(r'player.displayClientMessage\(Component.translatable\("([^"]+)"\),true\);returnItemInteractionResult.FAIL;', use)
    if len(effects) != 3:
        raise ValueError("Review Classic kit rejection semantics")
    setting = re.search(r'\b'+choose[1]+r'\s*=\s*server[^;]*?\.define\("([^"]+)",\s*(true|false)\)',
                        source(common/"config/CommonStargateConfig.java"))
    enums = re.findall(r'\b[A-Z_]+\("([^"]+)",\s*-?\d+,\s*-?\d+\)', source(common/"blockstates/Orientation.java"))
    registered = dict(re.findall(r'\b(\w+)\s*=\s*registerBlock\("([^"]+)"', blocks))
    crystal = re.search(r'\b'+choose[2]+r'\s*=\s*ITEMS\.register\("([^"]+)"', source(common/"init/ItemInit.java"))
    if not setting or not enums or not crystal:
        raise ValueError("Review Classic kit settings or material registrations")
    base_id = re.search(r'DeferredBlock<ClassicStargateBaseBlock>\s+\w+\s*=\s*registerBlock\("([^"]+)"', blocks)[1]
    return {
        "base_block":base_id,
        "source": "ClassicStargateBaseBlock.useItemOn/checkParts/getClassicStargateBlock/getPlacementOrientation",
        "setting": setting[1], "default": setting[2] == "true", "crystal": crystal[1],
        "address_type": choose[3], "survival_cost": int(assignment[2]), "check_order": effects,
        "orientation_order": enums, "chevron_parts": parts[1].split(","),
        "chevron_block": registered[parts[2]], "other_ring_block": registered[parts[3]],
        "runtime": "The unfinished base checks the original parts and orientations; when enabled, a literal control crystal name selects the unique address. Original failure messages and creative/survival payment are preserved.",
        "sdk_gaps": {"translated_item_name": "The pinned ItemsClientHost::hover_name and ConfigClientHost::translate are client-only. The server can parse literal CUSTOM_NAME/ITEM_NAME, but cannot resolve arbitrary rich or translated names as Java getHoverName().getString() does. Unsupported names fail before any world change."},
    }


def stage(java, package):
    common = java / "common"
    namespace = re.search(r'MODID\s*=\s*"([^"]+)"', source(java/"StargateJourney.java"))[1]
    block = source(common/"blocks/stargate/ClassicStargateBlock.java")
    rule = method(block, "upgradeStargate")
    item = source(common/"items/StargateUpgradeItem.java")
    items = source(common/"init/ItemInit.java")
    blocks = source(common/"init/BlockInit.java")
    components = source(common/"init/DataComponentInit.java")
    tabs = source(common/"init/TabInit.java")

    def need(pattern, text):
        found = re.search(pattern, text)
        if not found:
            raise ValueError("Review original Classic upgrade rule: " + pattern)
        return found

    def rid(value):
        return namespace + ":" + value

    kinds = {f: rid(i) for f, i in re.findall(r'\b(\w+)\s*=\s*registerStargateBlock\("([^"]+)"', blocks)}
    old = rid(need(r'DeferredBlock<ClassicStargateBlock>\s+\w+\s*=\s*registerStargateBlock\("([^"]+)"', blocks)[1])
    crystal = rid(need(r'DeferredItem<StargateUpgradeItem>\s+\w+\s*=\s*ITEMS.register\("([^"]+)"', items)[1])
    field = need(r'ResourceLocationlocation=stack.get\(DataComponentInit\.(\w+)\);',
                 method(item, "getStargateBaseBlock"))[1]
    component = rid(need(r'\b' + field + r'\s*=\s*register\("([^"]+)"', components)[1])
    config, config_key, enabled = upgrade_policy(common)
    groups = need(r'if\(CommonStargateConfig\.'+config+r'\.get\(\)\)\s*\{([^{}]*)\}', tabs)
    offered = [kinds[field] for field in re.findall(r'items\.accept\(StargateUpgradeItem\.stargateType\(BlockInit\.(\w+)\.get\(\)\)\);', groups[1])]
    if not offered or len(offered) != groups[1].count("items.accept("):
        raise ValueError("Unknown Java upgrade creative entry")
    tab = rid(re.findall(r'CREATIVE_MODE_TABS.register\("([^"]+)"', tabs[:groups.start()])[-1])
    hints = re.findall(r'Component.translatable\("([^"]+)"\)', method(item,"appendHoverText"))
    if len(hints) != 2:
        raise ValueError("Review StargateUpgradeItem tooltip")
    guards = [
        (r'!CommonStargateConfig\.'+config+r'\.get\(\)', "!enabled"),
        (r'!baseBlock.isPresent\(\)', "!valid"),
        (r'stargate.isConnected\(\)', "connected"),
    ]
    rows = []
    for guard, rust in guards:
        matched = need(r'if\('+guard+r'\)\{player.displayClientMessage\(Component.translatable\("([^"]+)"\),true\);returntrue;\}', rule)
        rows.append((matched.start(), f"    if {rust} {{ return Some({json.dumps(matched[1])}); }}\n"))
    space = need(r'if\(!part.equals\(StargatePart.BASE\)&&\(!partState.canBeReplaced\(\)&&!\(partState.getBlock\(\)instanceofAbstractStargateBlock\)\)\)\{player.displayClientMessage\(Component.translatable\("([^"]+)"\),true\);returntrue;\}', rule)[1]
    read = method(source(common/"block_entities/stargate/AbstractStargateEntity.java"), "deserializeStargateInfo")
    upgraded = need(r'if\(isUpgraded\)(\w+)=true;elseif\(tag.contains\((\w+)\)\)\1=tag.getBoolean\(\2\);',read)[2]
    consts = source(common/"block_entities/stargate/AbstractStargateEntity.java")+source(java/"api/stargate/Stargate.java")
    flag = need(r'\b'+upgraded+r'\s*=\s*"([^"]+)"',consts)[1]
    # Translate mutations in their original order. A new callback, setter or condition
    # within this region needs its own host operation before it can be staged.
    clear = r'for\(StargatePartpart:oldBaseBlock.getParts\(\)\)\{level.setBlock\(part.getRingPos\(pos,direction,orientation\),Blocks.AIR.defaultBlockState\(\),3\);\}'
    place = r'for\(StargatePartpart:baseBlock.get\(\).getParts\(\)\)\{if\(!part.equals\(StargatePart.BASE\)\)\{level.setBlock\(part.getRingPos\(pos,direction,orientation\),baseBlock.get\(\).getRing\(\).defaultBlockState\(\).setValue\(AbstractStargateRingBlock.PART,part\).setValue\(AbstractStargateRingBlock.FACING,direction\).setValue\(AbstractStargateRingBlock.ORIENTATION,orientation\),3\);\}\}'
    base = r'level.setBlock\(pos,baseBlock.get\(\).defaultBlockState\(\).setValue\(AbstractStargateRingBlock.FACING,direction\).setValue\(AbstractStargateRingBlock.ORIENTATION,orientation\),3\);'
    restore = r'BlockEntitynewEntity=level.getBlockEntity\(pos\);if\(newEntityinstanceofAbstractStargateEntity<\?>stargate\)\{if\(!level.isClientSide\(\)\)\{stargate.deserializeStargateInfo\(tag,level.getServer\(\).registryAccess\(\),true\);stargate.addStargateToNetwork\(\);\}\}'
    body = rule[need(r'if\(level.getBlockState\(pos\).getBlock\(\)instanceofAbstractStargateBaseBlockoldBaseBlock\)\{', rule).end():]
    steps = []
    while not body.startswith("BlockEntitynewEntity="):
        for action, pattern in (("ClearClassic", clear), ("PlaceRings", place), ("PlaceBase", base)):
            entry = re.match(pattern, body)
            if entry and action not in steps:
                steps.append(action)
                body = body[entry.end():]
                break
        else:
            raise ValueError("Unknown Classic upgrade rule while replacing the multiblock")
    if len(steps) != 3:
        raise ValueError("Incomplete Classic upgrade rule for multiblock")
    consume = need(r'^'+restore+r'if\((!?)player.isCreative\(\)\)stack.shrink\(1\);', body)[1]
    need(r'tag=stargate.serializeStargateInfo\(newCompoundTag\(\),level.getServer\(\).registryAccess\(\)\)',rule)
    need(r'stargate.markItemAsDropped\(\);',rule)
    constants={"CLASSIC":old,"CRYSTAL":crystal,"COMPONENT":component,"CREATIVE_TAB":tab,"NO_SPACE":space,
               "UPGRADED":flag,"TYPE_HINT":hints[0],"DESCRIPTION":hints[1]}
    out = "// Generated from ClassicStargateBlock.upgradeStargate, StargateUpgradeItem and TabInit.\n"
    out += ''.join(f"const {key}: &str = {json.dumps(value)};\n" for key,value in constants.items())
    out += f"const CREATIVE_TARGETS:&[&str]=&{json.dumps(offered)};\n"
    out += "fn refusal(enabled:bool,valid:bool,connected:bool)->Option<&'static str>{\n"
    out += ''.join(row for _,row in sorted(rows))+"    None\n}\n"
    out += "fn can_replace(is_base:bool, replaceable:bool, gate:bool)->bool { is_base || replaceable || gate }\n"
    out += "fn upgrade_steps()->[Step;3]{ [" + ", ".join("Step::" + step for step in steps) + "] }\n"
    out += f"fn consumes(creative:bool)->bool{{ {consume}creative }}\n"
    # TabInit contributes only stacks carrying the target component. The native creative
    # hook appends to declarative items, so the inventory stage's plain crystal must be removed.
    tab_file = package/"data"/namespace/"horizon/creative_tab/items.json"
    if tab_file.exists():
        tab_data = json.loads(tab_file.read_text(encoding="utf-8-sig"))
        tab_data["items"] = [entry for entry in tab_data["items"] if entry != crystal]
        from stage_assets import write_json
        write_json(tab_file, tab_data)
    kit = assembly_audit(common, blocks)
    enum = source(common/"blockstates/StargatePart.java")
    names = dict(re.findall(r'\b([A-Z0-9_]+)\("([a-z0-9_]+)",', enum))
    entity = source(common/"block_entities/stargate/AbstractStargateEntity.java")
    display = re.search(r'\bDISPLAY_ID\s*=\s*"([^"]+)"', entity)[1]
    def array(values):
        return "&["+", ".join(map(json.dumps,values))+"]"
    values = {key: rid(kit[field]) for key,field in (("KIT_BASE","base_block"),("KIT_CHEVRON","chevron_block"),
                                                       ("KIT_RING","other_ring_block"),("KIT_CRYSTAL","crystal"))}
    for key,value in dict(values, DISPLAY_ID=display).items():
        out += f"const {key}: &str = {json.dumps(value)};\n"
    for key,value in (("KIT_CHEVRONS",[names[p] for p in kit["chevron_parts"]]),("KIT_ORIENTATIONS",kit["orientation_order"]),
                      ("KIT_ERRORS",kit["check_order"])):
        out += f"const {key}: &[&str] = {array(value)};\n"
    out += "const KIT_DECIMAL_STARTS: &[u16] = &" + json.dumps(decimal_starts(java)) + ";\n"
    out += f'const KIT_PAYMENT: u32 = {kit["survival_cost"]};\n'
    (package/"src/classic_upgrade_generated.rs").write_text(out,encoding="utf8")
    return {"crystal":crystal,"creative_targets":offered,"enabled":enabled=="true","server_key":config_key,
            "initial_assembly":kit}
