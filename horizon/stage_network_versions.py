"""Project the original network-version commands and their displayed schema revisions."""

import json
import re

from stage_mesh import body, source


def generate(java, registration, root):
    compact = re.sub(r"\s+", "", registration)
    events = source(java / "common/events/ForgeEvents.java")
    startup = re.search(r"void onServerStarting\([^{}]+\)\s*\{", events)
    startup_body = body(events, startup.end() - 1)[0] if startup else ""
    lines = ["pub(super) const NETWORK_VERSIONS: &[(&str, u8, i32, &str, &str, &str)] = &["]
    labels = []
    callbacks = []
    for handler, network, update in (("getStargateNetworkVersion", "StargateNetwork", "stellarUpdate"),
                                     ("getTransportereNetworkVersion", "TransporterNetwork", "reloadNetwork")):
        command = re.search(
            r'dispatcher\.register\(Commands\.literal\(StargateJourney\.MODID\)'
            r'\.then\(Commands\.literal\((\w+)\)\.then\(Commands\.literal\("([\w]+)"\)'
            r'\.requires\(\w+->\w+\.hasPermission\(([0-4])\)\)'
            rf'\.executes\(CommandInit::{handler}\)\)\)\);', compact)
        signature = re.search(rf"private static int {handler}\([^{{]+\{{", registration)
        version_source = source(java / "common/data" / f"{network}.java")
        version = re.search(r"\bUPDATE_VERSION\s*=\s*(\d+)\s*;", version_source)
        if not command or not signature or not version:
            raise ValueError(f"Review the Java {network} version command and source version")
        branch = re.search(rf'\b{command[1]}\s*=\s*"([\w]+)"', registration)
        method = body(registration, signature.end() - 1)[0]
        update_signature = re.search(r"void updateNetwork\(\)\s*\{", version_source)
        update_body = body(version_source, update_signature.end() - 1)[0] if update_signature else ""
        migrate_signature = re.search(rf"void {update}\(\)\s*\{{", version_source)
        migrate_body = body(version_source, migrate_signature.end() - 1)[0] if migrate_signature else ""
        if (f"{network}.get(server).updateNetwork();" not in startup_body
                or "if(getVersion() == UPDATE_VERSION)" not in update_body
                or f"{update}();" not in update_body or "updateVersion();" not in migrate_body):
            raise ValueError(f"Review the Java {network} startup version lifecycle")
        response = re.search(
            r'Component\.translatable\("([^"]+)"\)\.append\(Component\.literal\("([^"]*)"\s*\+\s*version\)\)'
            r'\.withStyle\(ChatFormatting\.(\w+)\),\s*false\);', method)
        if (not branch or not response or f"{network}.get(level).getVersion()" not in method
                or not re.search(r"void updateVersion\(\)\s*\{\s*this\.version = UPDATE_VERSION;", version_source)
                or not re.search(r"int getVersion\(\)\s*\{\s*return this\.version;", version_source)):
            raise ValueError(f"Review the Java {network} version lookup and response")
        usage = json.dumps(f"{root} {branch[1]} {command[2]}")
        label, prefix, color = map(json.dumps, (response[1], response[2], response[3].lower()))
        lines.append(f"    ({usage}, {command[3]}, {version[1]}, {label}, {prefix}, {color}),")
        labels.append(response[1])
        callbacks.append(handler)
    return [*lines, "];"], labels, callbacks
