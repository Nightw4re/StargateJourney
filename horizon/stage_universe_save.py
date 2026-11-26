"""Import resolved Java Universe addresses or Stargate network settings into Horizon."""

import argparse
import importlib.util
import json
from pathlib import Path
import re

import nbtlib

from stage_universe_settings import storage_keys

ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / "src/main/java/net/povstalec/sgjourney/common"
DATA = ROOT / "src/main/resources/data"
SPEC = importlib.util.spec_from_file_location("stage_universe", Path(__file__).with_name("stage-universe.py"))
universe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(universe)


def tag(source, field):
    return universe.extract(rf'\bString\s+{field}\s*=\s*"([^"]+)"', source, field)


def migrate(saved, java=JAVA, resources=DATA):
    region_class = universe.read_text(java / "sgjourney/AddressRegion.java")
    galaxy_class = universe.read_text(java / "sgjourney/Galaxy.java")
    universe_class = universe.read_text(java / "data/Universe.java")
    address_class = universe.read_text(java / "sgjourney/Address.java")
    mod_class = universe.read_text(java.parent / "StargateJourney.java")
    mod = tag(mod_class, "MODID")
    constants = universe.symbol_constants(java / "sgjourney")
    templates = universe.indexed_resources(resources, mod, "address_region")
    galaxies = universe.indexed_resources(resources, mod, "galaxy")
    locations = universe.indexed_resources(resources, mod, "space_location")
    divider = tag(address_class, "ADDRESS_DIVIDER")
    origin = constants["point_of_origin"]
    upper = constants["total_symbols"]
    loaded = saved["data"]
    regions = loaded[tag(universe_class, "ADDRESS_REGIONS")]
    memberships = loaded[tag(universe_class, "GALAXIES")]
    location = tag(region_class, "LOCATION")
    generated = tag(region_class, "IS_GENERATED")
    name = tag(region_class, "NAME")
    members = tag(region_class, "SPACE_LOCATIONS")
    address = tag(region_class, "EXTRAGALACTIC_ADDRESS")
    galaxy_regions = tag(galaxy_class, "ADDRESS_REGIONS")

    # These maps store the final addresses after Java has performed randomization and collisions.
    # Fail conversion if a rebase changes which side of the saved galaxy mapping is the region.
    compact=lambda text:re.sub(r"\s+", "", text)
    if ("getExtragalacticAddress().saveToCompoundTag(addressRegionTag,EXTRAGALACTIC_ADDRESS);" not in compact(region_class)
        or "addressRegionsTag.putIntArray(address.toString(),addressRegion.getExtragalacticAddress().toArray())" not in compact(galaxy_class)):
        raise ValueError("Review AddressRegion.serialize and Galaxy.serialize address mapping")

    if "if(!addressRegion.isGenerated)" not in compact(universe_class) or "this.addressRegions.put(addressRegion.getExtragalacticAddress(),addressRegion);" not in compact(universe_class):
        raise ValueError("Review Universe.deserializeAddressRegions generated-region exclusion")
    if "addressRegionTag.putString(NAME,this.name);" not in compact(region_class):
        raise ValueError("Review AddressRegion.serialize name")

    def checked(symbols, length):
        if len(symbols) == length + 1 and symbols[-1] == origin:
            symbols = symbols[:-1]
        if len(symbols) != length or len(set(symbols)) != length or any(
            not origin < symbol < upper for symbol in symbols
        ):
            raise ValueError(f"Invalid saved address {symbols!r}")
        return tuple(symbols)

    def decode(key, length):
        delimiter = re.escape(divider)
        if not re.fullmatch(delimiter + rf"(?:\d+{delimiter})+", key):
            raise ValueError(f"Invalid Java address key {key!r}")
        return checked([int(part) for part in key.split(divider)[1:-1]], length)

    def checked_array(array, length):
        if not isinstance(array, nbtlib.IntArray):
            raise ValueError("Java address is not an NBT int array")
        return checked([int(part) for part in array], length)

    rows = {}
    by_address = {}
    dimension_regions = {}
    glyph_rows = []
    name_rows = {}
    glyph_fields = {kind:tag(region_class, field) for kind,field in (("origin","POINT_OF_ORIGIN"),("symbols","SYMBOLS"))}
    for field in ("POINT_OF_ORIGIN", "SYMBOLS"):
        if not re.search(r"addressRegionTag\.putString\("+field+r",\s*this\.\w+\.location\(\)\.toString\(\)\)",region_class):
            raise ValueError("Review AddressRegion.serialize glyph resources")
    if "galaxyAddressRegions.put(address,addressRegion);" not in compact(galaxy_class) or (
        "this.addressRegions.forEach((address,addressRegion)->addressRegion.addToGalaxy(this,address));" not in compact(galaxy_class)
    ):
        raise ValueError("Review Galaxy.deserialize and membership restoration")
    additional_memberships = []
    imported_datapack_regions = set()
    skipped = {"generated_regions": [], "unregistered_regions": [], "unregistered_galaxies": [],
               "non_template_memberships": []}
    for key, record in regions.items():
        identifier = universe.resource_id(str(record[location]))
        if int(record[generated]):
            skipped["generated_regions"].append(identifier)
            continue
        if identifier not in templates:
            imported_datapack_regions.add(identifier)
        template = templates[identifier][1] if identifier in templates else {}
        original_name = record.get(name)
        if original_name is not None:
            if not isinstance(original_name, nbtlib.String):
                raise ValueError(f"Invalid Java name for region {identifier}")
            if original_name != template.get("name"):
                name_rows[identifier] = str(original_name).encode("utf-8").hex()
        for kind,field in glyph_fields.items():
            current = template.get(field)
            baseline = universe.resource_id(current) if current is not None else None
            saved_glyph = universe.resource_id(str(record[field])) if field in record else None
            if saved_glyph != baseline:
                # The Java deserializer restores null when an optional glyph field is absent.
                glyph_rows.append((kind,identifier,saved_glyph or "-"))
        length = constants["extragalactic_symbols"]
        symbols = checked_array(record[address], length)
        if decode(key, length) != symbols or symbols in by_address or (identifier, "") in rows:
            raise ValueError(f"Inconsistent or duplicate Java region address {identifier}")
        rows[identifier, ""] = symbols
        by_address[symbols] = identifier
        for saved_dimension in record.get(members, ()):
            dimension = universe.resource_id(str(saved_dimension))
            if dimension_regions.setdefault(dimension, identifier) != identifier:
                raise ValueError(f"Java save assigns {dimension} to two regions")
    for galaxy, record in memberships.items():
        if galaxy not in galaxies:
            skipped["unregistered_galaxies"].append(galaxy)
            continue
        used = set()
        for key, array in record[galaxy_regions].items():
            identifier = by_address.get(checked_array(array, constants["extragalactic_symbols"]))
            if identifier is None:
                continue
            template_members = templates[identifier][1]["galactic_addresses"] if identifier in templates else {}
            if identifier not in imported_datapack_regions and galaxy not in {universe.resource_id(value) for value in template_members}:
                additional_memberships.append(f"{galaxy}/{identifier}")
            symbols = decode(key, constants["galactic_symbols"])
            if symbols in used or (identifier, galaxy) in rows:
                raise ValueError(f"Duplicate Java address for {galaxy}/{identifier}")
            rows[identifier, galaxy] = symbols
            used.add(symbols)
    overrides = {
        dimension: region for dimension, region in dimension_regions.items()
        if dimension not in locations or locations[dimension][1].get("address_region") != region
    }
    # A saved galaxy's map is authoritative even if it removed a region's template address.
    # A galaxy absent from the saved data might not have existed in the original world.
    excluded = sorted((region,galaxy) for region in by_address.values() if region in templates
        for galaxy in map(universe.resource_id, templates[region][1]["galactic_addresses"])
        if galaxy in memberships and galaxy in galaxies and (region,galaxy) not in rows)
    cleared_glyphs = any(value == "-" for _,_,value in glyph_rows)
    content = ["sgjourney-regions-v5" if name_rows else "sgjourney-regions-v4" if excluded or cleared_glyphs
               else "sgjourney-regions-v3" if glyph_rows else "sgjourney-regions-v2" if overrides else "sgjourney-regions-v1"]
    content.extend(f"{region}\t{galaxy}\t{','.join(map(str, symbols))}"
                   for (region, galaxy), symbols in sorted(rows.items()))
    content.extend(f"@dimension\t{dimension}\t{region}" for dimension, region in sorted(overrides.items()))
    content.extend(f"@{kind}\t{region}\t{value}" for kind,region,value in sorted(glyph_rows))
    content.extend(f"@omit\t{region}\t{galaxy}" for region,galaxy in excluded)
    content.extend(f"@name\t{region}\t{value}" for region, value in sorted(name_rows.items()))
    return "\n".join(content) + "\n", {
        "additional_galaxy_memberships": sorted(additional_memberships),
        "removed_galaxy_memberships": [f"{g}/{r}" for r,g in excluded],
        "imported_glyph_resources": len(glyph_rows),
        "imported_region_names": len(name_rows),
        "imported_datapack_regions": sorted(imported_datapack_regions),
        "regions": len(by_address), "galactic_addresses": len(rows) - len(by_address),
        "location_memberships": [f"{dimension} -> {region}" for dimension, region in sorted(overrides.items())],
        **{key: sorted(set(value)) for key, value in skipped.items()},
    }


def migrate_settings(saved, java=JAVA):
    source = universe.read_text(java / "data/StargateNetworkSettings.java")
    settings = saved["data"]
    keys = storage_keys(source)
    legacy = tag(source, "USE_DATAPACK_ADDRESSES")
    randomize = tag(source, "RANDOMIZE_ADDRESSES")
    condition = re.compile(
        r"else if\(tag\.contains\(USE_DATAPACK_ADDRESSES\)\)\s*"
        r"settings\.randomizeAddresses = !tag\.getBoolean\(USE_DATAPACK_ADDRESSES\);"
    )
    if not condition.search(source):
        raise ValueError("Review the original legacy address preference")
    if randomize not in keys:
        raise ValueError("Missing original randomization setting")

    def parse(key):
        value = settings[key]
        if not isinstance(value, nbtlib.Byte):
            raise ValueError(f"Java network setting {key!r} is not an NBT boolean")
        return bool(value)

    values = {key: parse(key) for key in keys if key in settings}
    if randomize not in values and legacy in settings:
        values[randomize] = not parse(legacy)
    primaries = settings.get(tag(source, "PRIMARY_ADDRESSES"), {})
    return "".join(f"{key}\t{str(values[key]).lower()}\n" for key in keys if key in values), {
        "settings": values, "pending_primary_gate_records": sorted(primaries),
    }


def migrate_primaries(saved, java=JAVA, native=ROOT / "horizon/native-dev/src/gate_registry.rs"):
    source = universe.read_text(java / "data/StargateNetworkSettings.java")
    rules = universe.read_text(java / "sgjourney/AddressRules.java")
    addresses = universe.read_text(java / "sgjourney/Address.java")
    row_type = universe.extract(r'const\s+FORMAT:\s*&str\s*=\s*"([^"]+)"',
                                universe.read_text(native), "Horizon gate registry format")
    limits = universe.symbol_constants(java / "sgjourney")
    origin = limits["point_of_origin"]
    upper = limits["total_symbols"]
    size = int(universe.extract(r"\bMAX_ADDRESS_LENGTH\s*=\s*(\d+)\s*;", rules, "address length"))
    divider = tag(addresses, "ADDRESS_DIVIDER")
    table = saved["data"].get(tag(source, "PRIMARY_ADDRESSES"), {})
    rows = [row_type]
    ignored = []
    for raw_region, address in sorted(table.items()):
        region = universe.resource_id(raw_region)
        if not isinstance(address, nbtlib.IntArray):
            raise ValueError(f"Java primary gate address for {region!r} is not an NBT int array")
        symbols = list(map(int, address))
        if len(symbols) == size - 1 and symbols[-1] != origin:
            symbols.append(origin)
        regular = symbols[:-1] if symbols and symbols[-1] == origin else symbols
        if len(symbols) != size or len(set(regular)) != len(regular) or any(
            not origin < symbol < upper for symbol in regular
        ):
            ignored.append(region)
            continue
        encoded = divider + divider.join(map(str, symbols)) + divider
        rows.append(f"primary\t{region}\t{encoded}")
    return "\n".join(rows) + "\n", {"primary_gates": len(rows) - 1, "ignored_addresses": ignored}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Java SavedData .dat file or NeoForge Common TOML")
    parser.add_argument("output", type=Path, help="new native world-data or Common config file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--settings", action="store_true",
                      help="convert stargate network settings instead of Universe addresses")
    mode.add_argument("--primaries", action="store_true",
                      help="copy primary gate preferences to a new Horizon gate registry")
    mode.add_argument("--common-config", action="store_true",
                      help="import the original NeoForge Common network options to the Horizon config directory")
    opts = parser.parse_args()
    if opts.common_config:
        from stage_creative_settings import import_config
        options, _ = universe.network_options(JAVA / "config")
        import_config(options.rows, opts.input, opts.output)
        return
    if opts.settings:
        convert, report_key = migrate_settings, "settings"
    elif opts.primaries:
        convert, report_key = migrate_primaries, "primary_gates"
    else:
        convert, report_key = migrate, "regions"
    contents, report = convert(nbtlib.load(opts.input))
    if not report[report_key]:
        parser.error("No supported entries to import.")
    with opts.output.open("x", encoding="utf-8", newline="\n") as target:
        target.write(contents)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
