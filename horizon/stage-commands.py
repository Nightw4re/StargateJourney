"""Stage Horizon registrations backed by the original Java command tree."""

import argparse
import json
import re
from pathlib import Path

from stage_assets import read_json, stage_translations, write_json
from stage_mesh import body, source


DIMENSION_HANDLERS = {
    "getStargates": "ListGates",
    "getTransporters": "ListTransporters",
    "getAddress": "GalacticAddress",
    "getExtragalacticAddress": "ExtragalacticAddress",
}


def command_census(registration, generated, externally_documented):
    executions = re.findall(r"\.executes\s*\(", registration)
    registered = re.findall(r"\.executes\s*\(\s*CommandInit::(\w+)\s*\)", registration)
    if len(registered) != len(executions):
        raise ValueError("Review changed Java command callback syntax")
    callbacks = set(registered)
    if generated - callbacks:
        raise ValueError(f"Generated commands missing an original Java callback: {sorted(generated - callbacks)}")
    blockers = {
        "reloadTransporterNetwork": (
            "TransporterNetwork.reloadNetwork checks every persistent block entity against its original ring family "
            "and synchronously resets and reindexes it before returning success. The pinned "
            "native_block_entity_refs.rs::block_entity only reaches loaded chunks in open worlds. "
            "The transport-rings.tsv v2 registry also has no saved family for the required comparison."
        ),
    }
    deferred = {name: reason for name, reason in blockers.items() if name in callbacks - generated}
    externally_documented = (callbacks - generated) & externally_documented
    partial = {}
    if "printDebugInfo" in generated:
        partial["printDebugInfo"] = (
            "The command prints the converted native network tables. Older active native records may lack an archived UUID. "
            "Active stock and imported regions use the original debug row format and generated flag. Older "
            "imports may lack custom names and Java's HashMap iteration order is not stored. "
            "The optional Java snapshot importer preserves saved IDs and output positions from ConduitNetworks.cableMap. "
            "The snapshot stores no dimensions or member-cable positions. The native graph only caches reachable "
            "cables and does not track Java network identities across topology changes."
        )
    return {
        "source_callbacks": sorted(callbacks),
        "staged_callbacks": sorted(generated),
        "blockers_reported_by_other_converters": sorted(externally_documented),
        "deferred_commands": deferred,
        "deferred_callback_behavior": partial,
        "unhandled_callbacks": sorted(callbacks - generated - externally_documented - deferred.keys()),
    }


def generate(java, stage, report_path=None):
    mod = (java / "StargateJourney.java").read_text(encoding="utf-8-sig")
    registration = (java / "common/init/CommandInit.java").read_text(encoding="utf-8-sig")

    root = re.search(r'\bMODID\s*=\s*"([a-z0-9_]+)"', mod)[1]
    match_command = re.compile(
        r"dispatcher\.register\(Commands\.literal\(StargateJourney\.MODID\)"
        r"\s*\.then\(Commands\.literal\((\w+)\)"
        r'\s*\.then\(Commands\.literal\("([A-Za-z0-9_]+)"\)'
        r"\.requires\(\w+\s*->\s*\w+\.hasPermission\(([0-4])\)\)"
        r'\s*\.then\(Commands\.argument\("([a-z0-9_]+)",\s*DimensionArgument\.dimension\(\)\)'
        r"\s*\.executes\(CommandInit::(\w+)\)\)\)\)\);"
    )
    commands = {}
    for branch_constant, literal, permission, argument, handler in match_command.findall(registration):
        if handler not in DIMENSION_HANDLERS:
            continue
        if handler in commands:
            raise ValueError(f"Duplicate Java Stargate Network command handler: {handler}")
        branch = re.search(rf'\b{branch_constant}\s*=\s*"([A-Za-z0-9_]+)"', registration)[1]
        # The native dimension parser requires a live LevelRef before running the command.
        usage = f"{root} {branch} {literal} <{argument}:id>"
        commands[handler] = (usage, [root, branch, literal], argument, permission)
    missing = DIMENSION_HANDLERS.keys() - commands.keys()
    if missing:
        raise ValueError(f"Missing Java Stargate Network command handlers: {', '.join(sorted(missing))}")

    code = [
        "// Generated from CommandInit.java and StargateJourney.MODID.",
        "#[derive(Clone, Copy)]",
        "pub(super) enum Handler {",
        *(f"    {variant}," for variant in DIMENSION_HANDLERS.values()),
        "}",
        "pub(super) struct DimensionCommand {",
        "    pub usage: &'static str,",
        "    pub path: [&'static str; 3],",
        "    pub argument: &'static str,",
        "    pub permission: u8,",
        "    pub handler: Handler,",
        "}",
        "pub(super) const DIMENSION_COMMANDS: &[DimensionCommand] = &[",
    ]
    for handler, (usage, path, argument, permission) in commands.items():
        code.extend((
            "    DimensionCommand {",
            f"        usage: {json.dumps(usage)},",
            f"        path: {json.dumps(path)},",
            f"        argument: {json.dumps(argument)}, permission: {permission},",
            f"        handler: Handler::{DIMENSION_HANDLERS[handler]},",
            "    },",
        ))
    code.append("];")
    signature = re.search(r"private\s+static\s+int\s+getTransporters\s*\([^{}]+\)\s*(?:throws\s+\w+\s*)?\{", registration)
    method = body(registration, signature.end() - 1)[0] if signature else ""
    if "getTransportersInDimension(dimension)" not in method:
        raise ValueError("Unsupported Java transporter lookup")
    labels = re.findall(r'Component\.translatable\("([^"]+)",\s*dimensionComponent\(dimension\)\)', method)
    lines = re.findall(r'Component\.literal\("([^"]+)"\)', method)
    if len(labels) != 2 or len(lines) != 2 or lines[0] != lines[1]:
        raise ValueError("Unsupported Java transporter list messages")
    transporter = (java / "common/sgjourney/TransporterID.java").read_text(encoding="utf-8-sig")
    divider = re.search(r'\bDIVIDER\s*=\s*"([^"]+)";', transporter)
    if not divider:
        raise ValueError("Missing Java transporter ID divider")
    helper = (java / "common/misc/ComponentHelper.java").read_text(encoding="utf-8-sig")
    coords = re.search(r'coordinate\(double x, double y, double z\)\s*\{\s*return Component\.literal\('
                       r'"([^"]*)"\s*\+\s*x\s*\+\s*"([^"]*)"\s*\+\s*y\s*\+\s*"([^"]*)"\s*\+\s*z'
                       r"""\s*\+\s*'([^'])'\)\.withStyle\(ChatFormatting\.(\w+)\)""", helper)
    clip = re.search(r'getID\(\)\.toComponent\((true|false)\)\.append\("([^"]*)"\)', method)
    id_style = re.search(r'ChatFormatting getChatFormatting\(\)\s*\{\s*return ChatFormatting\.(\w+);', transporter)
    hover = re.search(r'HoverEvent\.Action\.SHOW_TEXT,\s*Component\.translatable\("([^"]+)"\)', transporter)
    dimension_style = re.search(r'dimensionComponent\(ResourceKey<Level> dimension\)\s*\{\s*return '
                                r'Component\.literal\(dimension\.location\(\)\.toString\(\)\)\.withStyle'
                                r'\(ChatFormatting\.(\w+)\)', registration)
    if not all((coords, clip, id_style, hover, dimension_style)) or not re.search(
            r'ClickEvent\.Action\.COPY_TO_CLIPBOARD,\s*this\.toString\(\)', transporter):
        raise ValueError("Unsupported Java transporter command text component")
    bindings = {"RING_HEADER": labels[0], "RING_EMPTY": labels[1], "RING_SEPARATOR": lines[0],
                "RING_ID_DIVIDER": divider[1], "RING_HOVER": hover[1], "RING_LABEL_SPACE": clip[2],
                "RING_ID_COLOR": id_style[1].lower(), "RING_POS_COLOR": coords[5].lower(),
                "DIMENSION_COLOR": dimension_style[1].lower()}
    for name, value in bindings.items():
        code.append(f"pub(super) const {name}: &str = {json.dumps(value, ensure_ascii=False)};")
    code.append(f"pub(super) const RING_COPY: bool = {clip[1]};")
    code.append(f"pub(super) const RING_POS_LABELS: [&str; 4] = {json.dumps(coords.groups()[:4], ensure_ascii=False)};")
    assets = Path(__file__).resolve().parents[1] / "src/main/resources/assets" / root
    address = (java / "common/sgjourney/Address.java").read_text(encoding="utf-8-sig")
    gate_method = registration.partition("private static int getStargates(")[2].partition("return Command.SINGLE_SUCCESS;")[0]
    gate_copy = re.search(r"get9ChevronAddress\(\)\.toComponent\((true|false)\)", gate_method)
    address_style = re.search(r"ADDRESS_9_CHEVRON\(\(byte\)\s*9,\s*ChatFormatting\.(\w+)\)", address)
    address_hover = re.search(r'HoverEvent\.Action\.SHOW_TEXT,\s*Component\.translatable\("([^"]+)"\)', address)
    if not all((gate_copy, address_style, address_hover)) or not re.search(
            r'ClickEvent\.Action\.COPY_TO_CLIPBOARD,\s*this\.toString\(\)', address):
        raise ValueError("Unsupported Java gate listing address component")
    code.append(f"pub(super) const GATE_COPY: bool = {gate_copy[1]};")
    code.append(f"pub(super) const GATE_ADDRESS_COLOR: &str = {json.dumps(address_style[1].lower())};")
    code.append(f"pub(super) const GATE_ADDRESS_HOVER: &str = {json.dumps(address_hover[1])};")
    from stage_universe_settings import commands as network_settings
    setting_code,setting_labels,setting_callbacks=network_settings(registration,root)
    code.extend(setting_code)
    from stage_network_versions import generate as network_versions
    version_code, version_labels, version_callbacks = network_versions(java, registration, root)
    code.extend(version_code)
    stage_translations(assets, stage / "assets" / root, [*labels, hover[1], address_hover[1], *setting_labels, *version_labels])
    from stage_debug_command import generate as debug_command
    code.extend(debug_command(java, registration, root))
    output = stage / "src/commands_generated.rs"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(code) + "\n", encoding="utf-8")
    print(f"Commands: staged {len(commands) + len(version_labels) + 1} original Java query and diagnostic registrations.")
    if report_path:
        report = read_json(report_path)
        protection = report["protection_commands"]
        administration = report.get("stargate_admin_commands", {})
        covered = set(commands) | set(setting_callbacks) | set(version_callbacks) | {"printDebugInfo"}
        covered.update(report["ata"]["java_callbacks"], protection["java_callbacks"], administration.get("handlers", ()))
        registration = source(java / "common/init/CommandInit.java")
        external_blockers = set(protection.get("deferred_commands", {})) | administration.get("deferred_commands", {}).keys()
        census = command_census(registration, covered, external_blockers)
        report["command_registrations"] = census
        write_json(report_path, report)
        print(f"Command coverage: {len(covered)} of {len(census['source_callbacks'])} original callbacks staged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    java = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney"
    generate(java, args.stage, args.report)


if __name__ == "__main__":
    main()
