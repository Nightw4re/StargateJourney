"""Lower the source ring's dial callback and TransporterConnection.Result codec."""
import json
import re

from stage_mesh import source


def one(pattern, text):
    match = re.search(pattern, text, re.S)
    if not match:
        raise ValueError(f"Unsupported Java transport-ring history rule: {pattern}")
    return match[1]


def generate(java, stage):
    common = java / "common"
    read = lambda path: source(common / path)
    entity = read("block_entities/transporter/AbstractTransportRingsEntity.java")
    parent = read("block_entities/transporter/AbstractTransporterEntity.java")
    for kind, java_type, value in (("ID", "IDResult", "otherID"), ("Coordinates", "CoordsResult", "coords")):
        expected = f'saveDialAttempt(new TransporterConnectionEntry.{kind}("", getLevel().getGameTime(), new TransporterConnection.{java_type}({value}, feedback.feedback())));'
        if expected not in entity or f"onDialAttempt(this.recentFeedback, {value})" not in parent:
            raise ValueError(f"Unsupported source ring dial callback: {kind}")
    if not all(s in entity for s in ("crystalCache.memoryCrystals().getSlots()", "crystalItemHandler.getStackInSlot(slot.index)",
                                     "memoryCrystal.saveCompound(stack, entry, true)", "if(entry == null)", "new CrystalCache.Generic9<>(this, CrystalCache.ALL)")):
        raise ValueError("Unsupported source ring memory crystal spill order")
    conn = read("sgjourney/TransporterConnection.java")
    entry = read("sgjourney/memory_entry/TransporterConnectionEntry.java")
    literal = lambda name, code: one(r'String\s+' + name + r'\s*=\s*"([^"]+)"', code)
    keys = {"RESULT": literal("TRANSPORTER_CONNECTION_RESULT", entry),
            "ID": literal("TRANSPORTER_ID", read("sgjourney/TransporterID.java")),
            "COORDS": literal("COORDS", conn)}
    id_result, coords_result = conn.split("class IDResult", 1)[1].split("class CoordsResult", 1)
    for kind, code, writer in (("ID", id_result, "transporterID.saveToCompoundTag(tag, TRANSPORTER_ID)"),
                              ("COORDS", coords_result, "tag.putIntArray(COORDS, Conversion.vecToIntArray(coords))")):
        if writer not in code or "tag.putInt(FEEDBACK, feedback.ordinal())" not in code or entry.count("tag.put(TRANSPORTER_CONNECTION_RESULT, entry.save())") != 2:
            raise ValueError("Unsupported Java transport ring result codec")
        keys[kind + "_FEEDBACK"] = literal("FEEDBACK", code)
    if "TRANSPORTER_ID = TransporterID.TRANSPORTER_ID" not in id_result:
        raise ValueError("Unsupported Java ring ID result field")

    info = read("sgjourney/TransporterInfo.java")
    enumeration = one(r'enum\s+Feedback\s*\{([^;]+);', info)
    fields = re.findall(r'\b(\w+)\s*\(\s*-?\d+\s*,\s*TransporterInfo.FeedbackType\.\w+\s*,\s*"[^"]+"\s*\)', enumeration)
    if len(fields) != enumeration.count("(") or not fields:
        raise ValueError("Unknown Java transporter feedback enum member")
    dialing = read("sgjourney/Dialing.java")
    network = read("data/TransporterNetwork.java")
    rules = {
        "SYSTEM_SUCCESS": (network, r'case SYSTEM_WIDE -> TransporterInfo.Feedback\.(\w+)'),
        "NO_INTERSTELLAR": (network, r'if\(connectionType == null\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "SOURCE_NO_INTERDIMENSIONAL": (network, r'if\(!initiatingTransporter.allowInterdimensionalTransport\(\)\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "TARGET_NO_INTERDIMENSIONAL": (network, r'if\(!targetTransporter.allowInterdimensionalTransport\(\)\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "SUCCESS": (network, r'case DIMENSIONAL -> TransporterInfo.Feedback\.(\w+)'),
        "NO_ID": (dialing, r'if\(target == null\)\s*return dialingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "NO_COORDS": (dialing, r'if\(target == null\)\s*return dialingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "SELF": (network, r'if\(initiatingTransporter.equals\(targetTransporter\)\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "TARGET_BUSY": (network, r'if\(targetTransporter.isConnected\(\)\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "SOURCE_POWER": (network, r'if\(!TransporterConnection.canExtract\(initiatingTransporter, transportEnergyCostA\)\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "TARGET_POWER": (network, r'if\(!TransporterConnection.canExtract\(targetTransporter, transportEnergyCostB\)\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "SOURCE_RESTRICTED": (dialing,r'if\(initiatingTransporter.isNetworkRestricted\(targetTransporter.getNetworks\(\)\)\)\s*return TransporterInfo.Feedback\.(\w+)'),
        "TARGET_RESTRICTED": (read("sgjourney/transporter/SGJourneyTransporter.java"),r'if\(isNetworkRestricted\([^;{}]+?\)\)\s*return TransporterInfo.Feedback\.(\w+)'),
        "SOURCE_BLOCKED": (read("sgjourney/transporter/SGJourneyTransporter.java"),r'if\(isObstructed\(\)\)\s*return resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
        "TARGET_BLOCKED": (network,r'if\(targetTransporter.isObstructed\(\)\)\s*return initiatingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)'),
    }
    transporter = read("sgjourney/transporter/SGJourneyTransporter.java")
    for argument in ("TransporterID","Vec3i"):
        if not re.search(r"FeedbackMessage dialTransporter\("+argument+r" \w+\)\s*\{\s*if\(isObstructed\(\)\)\s*return resetTransporter\(TransporterInfo.Feedback.SELF_OBSTRUCTED\);",transporter):
            raise ValueError("Review source obstruction precedence for " + argument)
    rules["NO_COORDS"] = (dialing.split("FeedbackMessage dialTransporterCoords", 1)[1], rules["NO_COORDS"][1])
    # Convert Dialing.dialTransporterCoords' two error exits independently. The captured enum
    # names may diverge after a rebase even though this release uses one diagnostic for both.
    coordinate = dialing.split("FeedbackMessage dialTransporterCoords",1)[1].split("private static TransporterInfo.FeedbackMessage connectionAttempt",1)[0]
    compact = re.sub(r"\s+","",coordinate)
    lookup = re.search(r"BlockEntityblockEntity=dialingTransporter.getLevel\(\).getBlockEntity\(newBlockPos\(coords\)\);"
                       r"if\(blockEntityinstanceofAbstractTransporterEntity<\?>transporterEntity\)\{"
                       r"Transportertarget=transporterEntity.getTransporter\(\);if\(target==null\)"
                       r"returndialingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)\);"
                       r"returnconnectionAttempt\(dialingTransporter,target,mustBeLoaded\);\}"
                       r"elsereturndialingTransporter.resetTransporter\(TransporterInfo.Feedback\.(\w+)\);",compact)
    if not lookup:
        raise ValueError("Review original coordinate target resolution")
    getter = re.sub(r"\s+","",read("block_entities/transporter/AbstractTransporterEntity.java"))
    if "TransportergetTransporter(){returnTransporterNetwork.get(level).getTransporter(this.transporterID);}" not in getter:
        raise ValueError("Review original coordinate block entity network lookup")
    outcomes = {role: one(pattern, code) for role, (code, pattern) in rules.items()}
    lines = [f"pub(super) const {key}: &str = {json.dumps(value)};" for key, value in keys.items()]
    lines.extend(f"pub(crate) const {key}: i32 = {fields.index(value)};" for key, value in outcomes.items())
    lines.extend(["pub(super) fn coordinate_lookup<T>(block:bool,lookup:impl FnOnce()->Option<T>)->Result<T,i32>{",
                  f"    if block{{lookup().ok_or({fields.index(lookup[1])})}}else{{Err({fields.index(lookup[2])})}}", "}"])
    errors = re.findall(r'\b(\w+)\s*\(\s*-?\d+\s*,\s*TransporterInfo.FeedbackType\.(ERROR|MAJOR_ERROR)\s*,\s*"([^"]+)"\s*\)', enumeration)
    prefix = one(r'createError\(String feedback, boolean majorError, Object\.\.\. additionalInfo\)\s*\{\s*return Component.translatable\("([^"]+)" \+ feedback', info)
    lines.append("pub(crate) fn error_key(code:i32) -> Option<(&'static str,&'static str)> { match code {")
    for name, kind, label in errors:
        color = "dark_red" if kind == "MAJOR_ERROR" else "red"
        lines.append(f'    {fields.index(name)} => Some(("{prefix}{label}","{color}")),')
    lines.extend(["    _ => None,", "} }"])
    from stage_ring_region_type import project
    lines.extend(project(conn, source(java/"api/transporter/Transporter.java"), read("data/Universe.java")))
    dest = stage / "src/ring_history_generated.rs"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"coordinateLookup": "Read the transporter block entity at the dialed coordinates and follow its saved ID to the registered transporter. Horizon waits for the original coordinate chunk before lookup.", "feedback": outcomes, "componentFields": keys,
            "relay": "TransporterConnection.isRelayed returns false in the original Java. A missing connection type uses NO_INTERSTELLAR_TRANSPORT.",
            "regions": "The effective universe registry supplies dimension membership and common galaxies from converted templates and imported Java saves. Distinct dimensions in one saved region use SYSTEM_WIDE. Different regions require the original relay policy.",
            "deferred_feedback": ["Launcher chunk-ticket failures and expired or replaced devices have no Java dial result",
                                  "Source already busy is a native precondition"]}

