"""Generate the DHD history slot order, feedback ordinals and serialization keys."""
import re
from pathlib import Path

from stage_crystal_memory import literal, match, method, verify
from stage_mesh import source
from stage_manual_dial import redstone_policy
from stage_classic_upgrade import assembly_audit, upgrade_policy
from stage_kawoosh_living import settings as living_policy
from stage_kawoosh_blocks import policy as kawoosh_policy
from stage_universe_dial import rotation_options
from stage_gate_open_time import policy as open_time_policy, rules as open_time_rules


def feedback_members(info):
    enum = match(r"enum\s+Feedback\s*\{([^;]+);", info, "StargateInfo.Feedback")[1]
    rule = r'\s*([A-Z][A-Z0-9_]+)\s*\(-?\d+,\s*FeedbackType\.(\w+),\s*"[^"]+"\)\s*'
    parts = re.split(r'(?<=\)),', enum)
    members = []
    for part in parts:
        parsed = re.fullmatch(rule, part)
        if parsed is None:
            raise ValueError("Unrecognized enum member in StargateInfo.Feedback")
        members.append(parsed.groups())
    return members


def feedback_ordinals(info):
    return {name: i for i, (name, _) in enumerate(feedback_members(info))}


def skippable_feedback(info, dialing):
    severity = match(r"return this\.type == FeedbackType\.(\w+);",
                     method(info, "isSkippable"), "StargateInfo.Feedback.isSkippable")[1]
    preferred = method(dialing, "getPreferredStargate")
    if len(re.findall(r"if\s*\(\s*!\s*feedback\.feedback\(\)\.isSkippable\(\)\s*\)", preferred)) != 2:
        raise ValueError("Review the primary and ordinary candidate retry policy")
    return [i for i, (_, category) in enumerate(feedback_members(info)) if category == severity]


def system_policy(common):
    network = source(common / "data/StargateNetwork.java")
    gate = method(network, "createConnection")
    guard = re.search(
        r'if\(ConnectionRules\.rejectsSystemWideDial\(CommonStargateConfig\.(\w+)\.get\(\),\s*connectionType == StargateConnection\.Type\.SYSTEM_WIDE\)\)\s*'
        r'return StargateInfo\.Feedback\.(\w+)\.withInfo\(\);\s*int gatePairStatus = ConnectionRules\.gatePairStatus\(', gate)
    if not guard:
        raise ValueError("Review StargateNetwork.createConnection system-wide policy or its gate-pair precedence")
    field, feedback = guard.groups()
    config = source(common / "config/CommonStargateConfig.java")
    key, default = match(r'\b' + re.escape(field) + r'\s*=\s*server[^;]*?\.define\("server\.([\w.-]+)",\s*(true|false)\)',config,field).groups()
    info = source(common / "sgjourney/StargateInfo.java")
    severity, suffix = match(r'\b'+re.escape(feedback)+r'\(-?\d+,\s*FeedbackType\.(ERROR|MAJOR_ERROR),\s*"([^"]+)"\)',info,feedback).groups()
    prefix, major, minor = match(r'Component\.translatable\("([^"]+)" \+ feedback,\s*additionalInfo\)\.withStyle\(majorError \? ChatFormatting\.(\w+) : ChatFormatting\.(\w+)\)', info, "StargateInfo.createError").groups()
    return key, default, feedback, prefix+suffix, (major if severity == "MAJOR_ERROR" else minor).lower()


def disconnect_policy(common):
    gate = source(common / "block_entities/stargate/AbstractStargateEntity.java")
    verify(gate, "dhdDisconnectStargate", "return disconnectStargate(feedback);")
    body = re.sub(r"\s+", "", method(gate, "disconnectStargate"))
    result = r"returnsetRecentFeedback\(StargateInfo\.Feedback\.(\w+)\.withInfo\(\)\);"
    guard = re.fullmatch(r"if\(this\.isConnected\(\)\)\{if\(!CommonStargateConfig\.(\w+)\.get\(\)&&!this\.isDialingOut\(\)\)"
                         + result + r"elseif\(this\.getOpenTime\(\)(<=|<)(\d+)\)" + result
                         + r"\}returnbypassDisconnectStargate\(feedback\);", body)
    if not guard:
        raise ValueError("Review Java disconnect side, timing and feedback precedence")
    field, side, op, ticks, forming = guard.groups()
    from stage_creative_settings import Settings
    schema = Settings(common)
    key = schema.reference("CommonStargateConfig", field)
    ordinals = feedback_ordinals(source(common / "sgjourney/StargateInfo.java"))
    code = (f"pub const BOTH_ENDS_KEY:&str=\"{key}\";\n"
            f"pub const BOTH_ENDS_DEFAULT:bool={str(bool(schema.rows[key][1])).lower()};\n"
            "pub fn disconnect_denial(outgoing:bool,both_ends:bool,open_ticks:i64)->Option<i32> {\n"
            f"    if !both_ends && !outgoing {{ Some({ordinals[side]}) }}\n"
            f"    else if open_ticks {op} {ticks} {{ Some({ordinals[forming]}) }} else {{ None }}\n}}")
    dhd_api = source(common.parent / "api/dhd/DHD.java")
    verify(dhd_api, "receiveStargateFeedback", "if(feedback.feedback().isError()) messageNearbyPlayers(feedback.getMessageComponent());")
    dhd = source(common / "block_entities/dhd/AbstractDHDEntity.java")
    verify(dhd, "sendMessageToNearbyPlayers", """
        AABB localBox = new AABB(getBlockPos()).inflate(distance);
        level.getEntitiesOfClass(Player.class, localBox).forEach((player) -> player.displayClientMessage(message, true));
    """)
    relay = source(common / "sgjourney/dhd/SGJourneyBlockEntityDHD.java")
    radius = match(r"sendMessageToNearbyPlayers\(message,\s*AbstractDHDEntity\.(\w+)\)", method(relay, "messageNearbyPlayers"), "disconnect message radius")[1]
    distance = match(r"int\s+" + re.escape(radius) + r"\s*=\s*(\d+);", dhd, radius)[1]
    return key, code + f"\npub const DISCONNECT_MESSAGE_RADIUS:f64={distance}.0;\n"


def import_policy(common, original, output):
    from stage_gate_break_policy import policy as break_policy
    from stage_gate_obstruction import obstruction_options
    from stage_wormhole_travelers import travel_options

    try:
        import tomllib as toml
    except ModuleNotFoundError:
        import tomli as toml
    (return_key, _, return_modes), (reverse_death_key, _) = travel_options(common)
    ranges = {key: (lo, hi) for key, _, lo, hi in (*obstruction_options(common), open_time_policy(common))}
    assembly = assembly_audit(common, source(common / "init/BlockInit.java"))
    address_choice_key = assembly["setting"].removeprefix("server.")
    bool_keys = (system_policy(common)[0], upgrade_policy(common,source)[1], disconnect_policy(common)[0],
                 kawoosh_policy(common)[0], living_policy(common)[0], redstone_policy(common)[0],
                 reverse_death_key, break_policy(common)[0], *(key for key, _ in rotation_options(common)),
                 address_choice_key)
    keys = (*bool_keys, return_key, *ranges)
    with original.open("rb") as stream:
        server = toml.load(stream).get("server")
    if not isinstance(server,dict) or not any(key in server for key in keys):
        raise ValueError("Expected at least one registered Stargate policy in the NeoForge server table")
    rows = []
    for key in keys:
        if key not in server:
            continue
        value = server[key]
        if key == return_key:
            if not isinstance(value, str) or value.upper() not in return_modes:
                raise ValueError(f"Expected a Java wormhole mode at server.{key}: {', '.join(return_modes)}")
            rows.append(f"{key}\t{value.upper()}\n")
            continue
        if key in ranges:
            lower, upper = ranges[key]
            if type(value) is not int or not lower <= value <= upper:
                raise ValueError(f"Expected an integer from {lower} to {upper} at server.{key}")
            rows.append(f"{key}\t{value}\n")
            continue
        if type(value) is not bool:
            raise ValueError(f"Expected boolean server.{key} in NeoForge configuration")
        rows.append(f"{key}\t{str(value).lower()}\n")
    with output.open("x",encoding="utf-8",newline="\n") as stream:
        stream.writelines(rows)


def stage(project_root, stage_dir):
    from stage_gate_break_policy import policy as break_policy, rules as break_rules
    from stage_gate_obstruction import obstruction_options
    from stage_wormhole_travelers import travel_options

    common = project_root / "src/main/java/net/povstalec/sgjourney/common"
    dhd = source(common / "block_entities/dhd/CrystalDHDEntity.java")
    verify(dhd,"onDialAttempt","""
        CompoundTag entry = new StargateConnectionEntry("", getLevel().getGameTime(), new StargateConnection.Result(address, feedback.feedback())).save();
        for(var slot : crystalCache.memoryCrystals().getSlots()) {
            ItemStack stack = crystalHandler.getStackInSlot(slot.index);
            if(stack.getItem() instanceof MemoryCrystalItem memoryCrystal)
                entry = memoryCrystal.saveCompound(stack, entry, true);
            if(entry == null) break;
        }
    """)
    fetch = method(dhd,"fetchCrystals")
    span = match(r"for\(int i = (\d+); i < (\d+); i\+\+\)", fetch, "CrystalDHDEntity.fetchCrystals").groups()
    if "crystalCache.addCrystal(i, crystal)" not in fetch:
        raise ValueError("Unrecognized DHD crystal discovery order")
    result = source(common / "sgjourney/StargateConnection.java")
    value = re.split(r"class\s+Result\s*\{",result)[1]
    verify(value,"save","CompoundTag tag = new CompoundTag(); address.saveToCompoundTag(tag, ADDRESS); tag.putInt(FEEDBACK, feedback.ordinal()); return tag;")
    wrapper = source(common / "sgjourney/memory_entry/StargateConnectionEntry.java")
    verify(wrapper, "saveEntry", "tag.put(STARGATE_CONNECTION_RESULT, entry.save());")
    info = source(common / "sgjourney/StargateInfo.java")
    enum = feedback_ordinals(info)
    network = source(common / "data/StargateNetwork.java")
    dialing = source(common / "sgjourney/Dialing.java")
    gate = source(common / "block_entities/stargate/AbstractStargateEntity.java")
    incomplete = re.findall(r"return StargateInfo\.Feedback\.(\w+)\.withInfo\(", method(gate,"incompleteAddress"))
    if len(incomplete) != 2 or len(set(incomplete)) != 1:
        raise ValueError("Unrecognized Java incomplete address feedback branches")
    feedback = r"StargateInfo\.Feedback\.(\w+)"
    mapped = {"INCOMPLETE_ADDRESS": incomplete[0]}
    for key,code,guard in (
        ("INVALID_ADDRESS",method(dialing,"getStargateFromAddress"),r"if\(stargate == null\)\s*return resetStargate\(action, dialingStargate, "),
        ("SELF_DIAL",network,r"if\(gatePairStatus == ConnectionRules.SELF_DIAL\)\s*return "),
        ("ALREADY_CONNECTED",network,r"if\(gatePairStatus == ConnectionRules.TARGET_BUSY\)\s*return "),
        ("TARGET_OBSTRUCTED",network,r"if\(dialedStargate.isObstructed\(\)\)\s*return "),
        ("SELF_OUTSIDE_STARGATE_NETWORK",dialing,r"if\(!SpaceLocation.fromDimension\(server, dialingStargate.getDimension\(\)\).isInStargateNetwork\(\)\)\s*return resetStargate\(action, dialingStargate, "),
        ("TARGET_OUTSIDE_STARGATE_NETWORK",dialing,r"if\(!SpaceLocation.fromDimension\(server, dialedStargate.getDimension\(\)\).isInStargateNetwork\(\)\)\s*return "),
    ):
        mapped[key] = match(guard + feedback, code, key)[1]
    for key, text, guard in (
        ("DISCONNECT", gate, r"return disconnectStargate\(makeDialAttempt\("),
        ("SELF_OBSTRUCTED", gate, r"return resetStargate\(makeDialAttempt\("),
        ("SELF_RESTRICTED", dialing, r"if\(dialingStargate\.isNetworkRestricted\(dialedStargate\.getNetworks\(\)\)\)\s*return "),
        ("TARGET_RESTRICTED", source(common / "sgjourney/stargate/SGJourneyStargate.java"),
         r"if\(isNetworkRestricted\(dialingStargate\.getNetworks\(\)\)\)\s*return "),
        ("SAME_REGION", dialing, r"if\(dialedRegion\.equals\(currentRegion\)\)\s*return resetStargate\(action, dialingStargate, "),
        ("INVALID_EIGHT", network, r"if\(!ConnectionRules\.allowsEightChevronDial\([^;]*?\)\)\s*return "),
    ):
        mapped[key] = match(guard + feedback, text, key)[1]
    config_key, allow_by_default, system_feedback, message, color = system_policy(common)
    mapped["SYSTEM_WIDE_DENIED"] = system_feedback
    actions = {}
    for a, default, feedback in re.findall(r"(?:case\s+(SYSTEM_WIDE|INTERSTELLAR)|(default))\s*->\s*StargateInfo.Feedback\.(\w+)\.withInfo\(\);",network):
        actions[a or default] = feedback
    if set(actions) != {"SYSTEM_WIDE","INTERSTELLAR","default"}:
        raise ValueError("Unknown successful Stargate connection types")
    lines = [f"pub const SLOTS: std::ops::Range<u32> = {span[0]}..{span[1]};",
             f'pub const RESULT: &str = "{literal(wrapper, "STARGATE_CONNECTION_RESULT")}";',
             f'pub const FEEDBACK: &str = "{literal(value, "FEEDBACK")}";']
    pulse_key,pulse_default=kawoosh_policy(common)
    lines.extend([f'pub const KAWOOSH_BLOCKS_KEY:&str="{pulse_key}";',f'pub const KAWOOSH_BLOCKS_DEFAULT:bool={str(pulse_default).lower()};'])
    living_key,living_default=living_policy(common)
    lines.extend([f'pub const KAWOOSH_LIVING_KEY:&str="{living_key}";',f'pub const KAWOOSH_LIVING_DEFAULT:bool={str(living_default).lower()};'])
    redstone_key, redstone_default = redstone_policy(common)
    lines.extend([f'pub const REDSTONE_KEY:&str="{redstone_key}";',
                  f'pub const REDSTONE_DEFAULT:bool={str(redstone_default).lower()};'])
    _, disconnect = disconnect_policy(common)
    lines.append(disconnect)
    _, upgrade_key, upgrade_default = upgrade_policy(common,source)
    lines.extend([f'pub const CLASSIC_UPGRADE_KEY:&str="{upgrade_key}";', f'pub const CLASSIC_UPGRADE_DEFAULT:bool={upgrade_default};'])
    assembly = assembly_audit(common, source(common / "init/BlockInit.java"))
    address_choice_key = assembly["setting"].removeprefix("server.")
    lines.extend([f'pub const ADDRESS_CHOICE_KEY:&str="{address_choice_key}";',
                  f'pub const ADDRESS_CHOICE_DEFAULT:bool={str(assembly["default"]).lower()};'])
    (return_key, return_default, return_modes), (reverse_death_key, reverse_death_default) = travel_options(common)
    variant = return_default.title().replace("_", "")
    break_key, break_default = break_policy(common)
    obstruction = obstruction_options(common)
    lines.extend([
        f'pub const RETURN_MODE_KEY:&str="{return_key}";',
        f"pub(crate) const RETURN_MODE_DEFAULT:policy::ReturnMode=policy::ReturnMode::{variant};",
        f'pub const REVERSE_DEATH_KEY:&str="{reverse_death_key}";',
        f"pub const REVERSE_DEATH_DEFAULT:bool={str(reverse_death_default).lower()};",
        f'pub const BREAK_CONNECTED_KEY:&str="{break_key}";',
        f"pub const BREAK_CONNECTED_DEFAULT:bool={str(break_default).lower()};",
        break_rules(common),
    ])
    for name, (key, _, lower, upper) in zip(("OBSTRUCTION", "TOLLAN_OBSTRUCTION"), obstruction):
        lines.append(f'pub const {name}:(&str,usize,usize)=("{key}",{lower},{upper});')
    rotation = rotation_options(common)
    for name, (key, default) in zip(("UNIVERSE_FAST_ROTATION", "UNIVERSE_BEST_DIRECTION"), rotation):
        lines.append(f'pub const {name}:(&str,bool)=("{key}",{str(default).lower()});')
    open_time_key, open_time_default, open_time_min, open_time_max = open_time_policy(common)
    lines.append(f'pub const WORMHOLE_OPEN_TIME:(&str,i32,i32,i32)=("{open_time_key}",{open_time_default},{open_time_min},{open_time_max});')
    lines.append(open_time_rules(common))
    lines.extend([f'pub const ALLOW_SYSTEM_WIDE_DEFAULT:bool={allow_by_default};',f'pub const SYSTEM_WIDE_KEY:&str="{config_key}";',
                  f'pub const SYSTEM_WIDE_MESSAGE:(&str,&str)=("{message}","{color}");'])
    lines.extend(f"pub const {role}: i32 = {enum[key]};" for role,key in mapped.items())
    skippable = skippable_feedback(info, dialing)
    lines.append(f"pub const SKIPPABLE_FEEDBACK: &[i32] = &{skippable};")
    for key,feedback in actions.items():
        lines.append(f"pub const OK_{key.upper()}: i32 = {enum[feedback]};")
    module = "src/dhd_memory_generated.rs"
    dest = stage_dir / module
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text("\n".join(lines)+"\n",encoding="utf-8")
    return {"generatedModule": module, "slots": list(range(*map(int,span))),
            "feedbackOrdinals": {key:enum[key] for key in (*mapped.values(),*actions.values())},
            "skippableFeedbackOrdinals": skippable,
            "redstoneDialingConfig": {"serverKey":redstone_key,"default":redstone_default,"worldFile":"stargate-system-policy.tsv"},
            "returnTravelConfig": {"serverKey":return_key,"default":return_default,"modes":return_modes,"worldFile":"stargate-system-policy.tsv"},
            "reverseTravelDeathConfig": {"serverKey":reverse_death_key,"default":reverse_death_default,"worldFile":"stargate-system-policy.tsv"},
            "connectedGateBreakConfig": {"serverKey":break_key,"default":break_default,"worldFile":"stargate-system-policy.tsv"},
            "apertureConfig": {key: {"default": default, "min": lower, "max": upper}
                               for key, default, lower, upper in obstruction},
            "universeRotationConfig": {key: {"default": default, "worldFile": "stargate-system-policy.tsv"}
                                       for key, default in rotation},
            "wormholeOpenTimeConfig": {"serverKey": open_time_key, "default": open_time_default,
                                       "min": open_time_min, "max": open_time_max,
                                       "worldFile": "stargate-system-policy.tsv"},
            "systemWideConfig": {"serverKey":config_key,"default":allow_by_default=="true","worldFile":"stargate-system-policy.tsv"},
            "deferred_history": ["Regions without converted templates or supported save mappings; randomized addresses in registered templates use the saved values"],
            "native_preparation_diagnostics": ["Cancellation while streaming the destination", "The Horizon host could not prepare the destination"]}


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Import the original gate dialing and Classic upgrade settings for a Horizon world.")
    parser.add_argument("--import-config",type=Path,required=True)
    parser.add_argument("--settings-output",type=Path,required=True)
    args=parser.parse_args()
    import_policy(Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney/common",args.import_config,args.settings_output)
