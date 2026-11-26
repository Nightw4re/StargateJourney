"""Read the original Java StargateNetwork SavedData for native connection recovery."""

import argparse
import json
from pathlib import Path
import re
from uuid import UUID

import nbtlib

from stage_crystal_memory import match
from stage_universe_save import JAVA, tag, universe


FORMAT = "sgjourney-java-connections-v1"
CLOCKS = ("connectionTime", "openTime", "timeSinceLastTraveler")


def source_layout(java):
    network = universe.read_text(java / "data/StargateNetwork.java")
    connection = universe.read_text(java / "sgjourney/StargateConnection.java")
    address = universe.read_text(java / "sgjourney/Address.java")
    rules = universe.read_text(java / "sgjourney/AddressRules.java")
    keys = {field: tag(connection, field) for field in (
        "DIALING_STARGATE", "DIALED_STARGATES", "USED", "CONNECTION_TYPE", "DO_KAWOOSH",
    )}
    compact = re.sub(r"\s+", "", connection)
    behavior = (
        "tag.put(DIALING_STARGATE,serializeStargate(this.dialingStargate));",
        "dialedStargatesList.add(serializeStargate(dialedStargate));",
        "tag.put(DIALED_STARGATES,dialedStargatesList);",
        "stargate.get9ChevronAddress().saveToCompoundTag(tag,ADDRESS);",
        "tag.putBoolean(USED,this.used);",
        "tag.putString(CONNECTION_TYPE,this.connectionType.toString().toUpperCase());",
        "tag.putBoolean(DO_KAWOOSH,this.doKawoosh);",
        "TypeconnectionType=Type.valueOf(tag.getString(CONNECTION_TYPE));",
    )
    if any(part not in compact for part in behavior) or "StringADDRESS=Address.ADDRESS;" not in compact:
        raise ValueError("Review the Java connection SavedData schema")
    initializer, constructor_body = match(
        r"privateStargateConnection\(UUIDuuid,StargateConnection\.TypeconnectionType,StargatedialingStargate,"
        r"List<Stargate>dialedStargates,booleanused,(.*?)booleandoKawoosh\)\{([^}]+)\}",
        compact, "connection constructor",
    ).groups()
    parameters = re.findall(r"int(\w+),", initializer)
    if (len(parameters) != len(CLOCKS) or set(parameters) != set(CLOCKS)
            or any(f"this.{clock}={clock};" not in constructor_body for clock in CLOCKS)):
        raise ValueError("Review Java connection time initialization")
    body, arguments = match(
        r"staticStargateConnectiondeserialize\(MinecraftServerserver,UUIDuuid,CompoundTagtag\)\{"
        r"(.*?)returnnewStargateConnection\(uuid,connectionType,dialingStargate,dialedStargates,"
        r"used,([\w,]+),doKawoosh\);", compact, "connection deserializer",
    ).groups()
    locals_to_fields = dict(re.findall(r"int(\w+)=tag\.getInt\((\w+)\);", body))
    arguments = arguments.split(",")
    if len(arguments) != len(parameters):
        raise ValueError("Review Java connection time decoding")
    try:
        clock_keys = dict(zip(parameters, (tag(connection, locals_to_fields[name])
                                           for name in arguments)))
    except (KeyError, ValueError) as error:
        raise ValueError("Review Java connection time decoding") from error
    connection_types = universe.extract(r"enum Type implements StringRepresentable\s*\{([^;]+);",
                                        connection, "connection type enum")
    types = set(re.findall(r'(\b[A-Z_]+)\("[a-z_]+",', connection_types))
    if not types:
        raise ValueError("Original connection types are missing")
    maximum = int(universe.extract(r"\bMAX_ADDRESS_LENGTH\s*=\s*(\d+)\s*;", rules, "address length"))
    return (tag(network, "CONNECTIONS"), tag(address, "ADDRESS"), tag(address, "ADDRESS_DIVIDER"),
            keys, clock_keys, types, maximum, universe.symbol_constants(java / "sgjourney"))


def format_gate_address(symbols, divider, maximum, limits):
    origin, upper = limits["point_of_origin"], limits["total_symbols"]
    symbols = list(map(int, symbols))
    if len(symbols) == maximum - 1 and all(origin < symbol < upper for symbol in symbols):
        symbols.append(origin)
    if (len(symbols) != maximum or symbols[-1] != origin
            or len(set(symbols)) != maximum or any(not origin < n < upper for n in symbols[:-1])):
        raise ValueError("invalid unique gate address")
    return divider + divider.join(map(str, symbols)) + divider


def migrate(saved, java=JAVA):
    table, address_key, divider, keys, clock_keys, types, maximum, limits = source_layout(java)
    source = saved["data"][table]
    if not isinstance(source, nbtlib.Compound):
        raise ValueError("Expected the Java UUID-keyed connections compound")

    def address(record):
        value = record[address_key]
        if not isinstance(value, nbtlib.IntArray):
            raise ValueError("gate address is not an NBT int array")
        return format_gate_address(value, divider, maximum, limits)

    def integer(record, key, tag_type):
        value = record[key]
        if not isinstance(value, tag_type):
            raise ValueError(f"invalid NBT type for {key}")
        return int(value)

    rows, ignored = [FORMAT], {}
    for name, record in sorted(source.items()):
        try:
            uuid = str(UUID(name))
            kind = str(record[keys["CONNECTION_TYPE"]])
            if kind not in types:
                raise ValueError("unknown Java connection type")
            sender = address(record[keys["DIALING_STARGATE"]])
            ordered = record[keys["DIALED_STARGATES"]]
            if not isinstance(ordered, nbtlib.List) or not ordered:
                raise ValueError("empty or invalid receiver list")
            receivers = [address(member) for member in ordered]
            if len(set([sender, *receivers])) != len(receivers) + 1:
                raise ValueError("duplicate gate address within connection")
            used, kawoosh = (str(bool(integer(record, keys[flag], nbtlib.Byte))).lower()
                             for flag in ("USED", "DO_KAWOOSH"))
            times = [str(integer(record, clock_keys[name], nbtlib.Int)) for name in CLOCKS]
            rows.append("\t".join((uuid, kind, sender, ";".join(receivers), used, *times, kawoosh)))
        except (KeyError, TypeError, ValueError) as error:
            ignored[name] = str(error)
    return "\n".join(rows) + "\n", {"connections": len(rows) - 1, "ignored_connections": ignored}


def opening_timings(config, java=JAVA):
    """Preserve the source world's configured receiving delays for in-flight dials."""
    try:
        import tomllib as toml
    except ModuleNotFoundError:
        import tomli as toml
    settings = universe.read_text(java / "config/CommonStargateConfig.java")
    info = universe.read_text(java / "sgjourney/StargateInfo.java")
    registry = universe.read_text(java / "init/BlockInit.java")
    speed = universe.extract(r"enum ChevronLockSpeed\s*\{([^;]+);", info, "chevron lock speeds")
    multipliers = {key: int(value) for key, value in re.findall(r"(\w+)\((\d+)\)", speed)}
    ticks = int(universe.extract(r"return this.multiplier \* (\d+);", info, "chevron wait interval"))
    steps = int(universe.extract(r"return getChevronWaitTicks\(\) \* (\d+);", info, "chevron schedule length"))
    defaults = re.findall(r'\.defineEnum\("server\.([a-z_]+_chevron_lock_speed)",\s*ChevronLockSpeed\.(\w+)\)', settings)
    if not defaults or len(set(key for key, _ in defaults)) != len(defaults):
        raise ValueError("Review original Stargate chevron settings")
    with config.open("rb") as stream:
        values = toml.load(stream).get("server", {})
    timings = {}
    for name, default in defaults:
        gate = name.removesuffix("_chevron_lock_speed") + "_stargate"
        if not re.search(r'\bregisterStargateBlock\("' + re.escape(gate) + r'"', registry):
            raise ValueError(f"Unknown original gate for {name}")
        value = values.get(name, default)
        if not isinstance(value, str) or value not in multipliers:
            raise ValueError(f"Unknown original chevron speed for server.{name}: {value}")
        timings[f"sgjourney:{gate}"] = multipliers[value] * ticks * steps
    return timings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Java StargateNetwork SavedData .dat file")
    parser.add_argument("output", type=Path, help="new Horizon java-connections.tsv path")
    parser.add_argument("--server-config", type=Path, help="original sgjourney-common.toml for opening delays")
    options = parser.parse_args()
    rows, report = migrate(nbtlib.load(options.input))
    if not report["connections"]:
        parser.error(f"No supported connections: {json.dumps(report['ignored_connections'])}")
    if options.server_config:
        try:
            timings = opening_timings(options.server_config)
        except (OSError, TypeError, ValueError) as error:
            parser.error(str(error))
        rows += "".join(f"opening-delay\t{gate}\t{ticks}\n" for gate, ticks in sorted(timings.items()))
        report["opening_delays"] = timings
    with options.output.open("x", encoding="utf-8", newline="\n") as output:
        output.write(rows)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

