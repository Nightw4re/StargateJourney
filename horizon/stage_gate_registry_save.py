"""Migrate persisted physical gate addresses and routing preferences to Horizon."""

import argparse
import json
from pathlib import Path
import re

import nbtlib

from stage_gate_connection_save import format_gate_address
from stage_gate_profiles import route_profiles
from stage_universe_save import JAVA, ROOT, migrate_primaries, tag, universe


REGISTRY = ROOT / "horizon/native-dev/src/gate_registry.rs"


def migrate(saved, settings=None, java=JAVA, native=REGISTRY):
    def read(path):
        return universe.read_text(java / path)

    entities = read("data/BlockEntityList.java")
    gate = read("../api/stargate/Stargate.java")
    block_gate = read("../api/stargate/BlockEntityStargate.java")
    type_source = read("sgjourney/stargate/StargateType.java")
    gate_source = read("sgjourney/stargate/SGJourneyStargate.java")
    conversion = read("misc/Conversion.java")
    # The registry's key is an address string and the tag type is a registered ID.
    if not all(fragment in re.sub(r"\s+", "", entities) for fragment in (
        "blockEntityList.put(STARGATES,stargates);",
        "StargateType.addTypeToTag(stargate.getStargateType(),stargateTag);",
        "stargates.put(stargateID.toString(),stargateTag);",
    )):
        raise ValueError("Review the original BlockEntityList gate schema")
    if "tag.putString(STARGATE_TYPE, getKey(type).toString());" not in type_source:
        raise ValueError("Review the original StargateType storage")
    if not re.search(r"vecToIntArray\([^)]*\)\s*\{\s*return new int\[\]\s*\{\s*\w+\.getX\(\),\s*"
                     r"\w+\.getY\(\),\s*\w+\.getZ\(\)\s*};", conversion):
        raise ValueError("Review original saved gate coordinate ordering")

    layout = universe.read_text(native)
    header = universe.extract(r'const\s+FORMAT:\s*&str\s*=\s*"([^"]+)"', layout, "native gate registry")
    if (r'{dimension}\t{x}\t{y}\t{z}\t{address}\t{}\t{}\t{}\t{networks}\t{}' not in layout
            or "preference.panel, preference.opened, preference.restricted, preference.family" not in layout):
        raise ValueError("Review the native gate registry row layout")
    mod = tag(read("../StargateJourney.java"), "MODID")
    registered = route_profiles(java, mod, saved_types=True)
    profiles = {profile["saved_type"]: block for block, profile in registered.items()}
    if len(profiles) != len(registered):
        raise ValueError("Original saved gate type maps to multiple blocks")
    coords_key = tag(block_gate, "COORDINATES")
    legacy_coords = {}
    sources = java / "sgjourney/stargate"
    for profile in registered.values():
        files = list(sources.rglob(profile["saved_implementation"] + ".java"))
        if len(files) != 1:
            raise ValueError("Missing or ambiguous registered gate serializer")
        source = universe.read_text(files[0])
        if "tag.putIntArray(COORDINATES, Conversion.blockPosToIntArray(blockPos));" not in source:
            raise ValueError(f"Review the original coordinate writer in {files[0].name}")
        legacy = re.search(r'getIntArray\("([^"]+)"\)', source)
        legacy_coords[profile["saved_type"]] = legacy[1] if legacy else coords_key
    dimension_key, panel_key, opened_key, restricted_key, networks_key = (
        tag(gate, field) for field in ("DIMENSION", "HAS_DHD", "TIMES_OPENED", "NETWORK_RESTRICTIONS", "NETWORKS")
    )
    legacy_net = universe.extract(r'if\(tag.contains\("([^"]+)", Tag.TAG_INT\)\)\s*//[^\n]*\n\s*this.networks',
                                  gate_source, "original legacy gate network key")
    type_key = tag(type_source, "STARGATE_TYPE")
    divider = tag(read("sgjourney/Address.java"), "ADDRESS_DIVIDER")
    limits = universe.symbol_constants(java / "sgjourney")
    maximum = int(universe.extract(r"\bMAX_ADDRESS_LENGTH\s*=\s*(\d+)\s*;",
                                  read("sgjourney/AddressRules.java"), "address length"))
    pattern = re.escape(divider) + rf"(?:[0-9]+{re.escape(divider)})+"
    records = saved["data"][tag(entities, "STARGATES")]
    if not isinstance(records, nbtlib.Compound):
        raise ValueError("Expected the original address-keyed stargates compound")

    def typed(record, key, nbt_type):
        field = record[key]
        if not isinstance(field, nbt_type):
            raise ValueError(f"Invalid NBT field {key}")
        return field

    rows, unresolved = {}, {}
    addresses = set()
    for address, record in sorted(records.items()):
        try:
            if not re.fullmatch(pattern, address):
                raise ValueError("Invalid Java gate registry address")
            canonical = format_gate_address(address.split(divider)[1:-1], divider, maximum, limits)
            type_id = universe.resource_id(str(typed(record, type_key, nbtlib.String)))
            if type_id not in profiles:
                raise ValueError(f"Gate type {type_id} has no converted physical block")
            dimension = universe.resource_id(str(typed(record, dimension_key, nbtlib.String)))
            coords = tuple(map(int, typed(record, coords_key if coords_key in record else legacy_coords[type_id],
                                          nbtlib.IntArray)))
            if len(coords) != 3:
                raise ValueError("Gate must have three block coordinates")
            opened = int(typed(record, opened_key, nbtlib.Int))
            panel = str(bool(typed(record, panel_key, nbtlib.Byte))).lower()
            networks = typed(record, networks_key, nbtlib.IntArray)
            if legacy_net in record and isinstance(record[legacy_net], nbtlib.Int):
                networks = [record[legacy_net]]
            networks = ",".join(map(str, sorted(set(map(int, networks)))))
            restricted = str(bool(typed(record, restricted_key, nbtlib.Byte))
                             if restricted_key in record else False).lower()
        except (KeyError, TypeError, ValueError) as error:
            unresolved[address] = str(error)
            continue
        location = (dimension, *coords)
        if location in rows or canonical in addresses:
            raise ValueError(f"Duplicate physical gate or address: {dimension} {coords}, {canonical}")
        addresses.add(canonical)
        rows[location] = "\t".join((*map(str, location), canonical, panel, str(opened), restricted,
                                    networks, profiles[type_id]))
    report = {"physical_gates": len(rows), "unresolved_gates": unresolved}
    output = [header, *(rows[loc] for loc in sorted(rows))]
    if settings is not None:
        primaries, primary_report = migrate_primaries(settings, java=java, native=native)
        output.extend(primaries.splitlines()[1:])
        report.update(primary_report)
    return "\n".join(output) + "\n", report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Java sgjourney-block_entities.dat")
    parser.add_argument("output", type=Path, help="new Horizon stargates.tsv")
    parser.add_argument("--network-settings", type=Path, help="optional Java network preferences .dat file")
    args = parser.parse_args()
    settings = nbtlib.load(args.network_settings) if args.network_settings else None
    rows, report = migrate(nbtlib.load(args.input), settings)
    if not (report["physical_gates"] or report.get("primary_gates")):
        parser.error("No supported gates to import: " + json.dumps(report["unresolved_gates"]))
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        output.write(rows)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

