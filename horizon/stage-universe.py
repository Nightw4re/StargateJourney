"""Generate typed Horizon templates from the Java mod's built-in Universe registries."""

import argparse
import json
import math
import re
from pathlib import Path

from stage_creative_settings import Settings


def indexed_resources(source, mod_id, registry):
    resources = {}
    for path in sorted(source.glob(f"*/{mod_id}/{registry}/**/*.json")):
        namespace = path.relative_to(source).parts[0]
        name = path.relative_to(source / namespace / mod_id / registry).with_suffix("").as_posix()
        identifier = resource_id(f"{namespace}:{name}")
        resources[identifier] = (path.relative_to(source).as_posix(), json.loads(path.read_text(encoding="utf-8-sig")))
    if not resources:
        raise ValueError(f"missing original {registry} resources")
    return resources


def resource_id(value):
    if not isinstance(value, str):
        raise ValueError(f"invalid resource ID {value!r}")
    namespace, separator, path = value.partition(":")
    if not separator:
        namespace, path = "minecraft", namespace
    if not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", f"{namespace}:{path}"):
        raise ValueError(f"invalid resource ID {value!r}")
    return f"{namespace}:{path}"


def read_text(path):
    return path.read_text(encoding="utf-8-sig")


def extract(pattern, source, description):
    match = re.search(pattern, source)
    if match is None:
        raise ValueError(f"Java declaration changed for {description}")
    return match[1]


def symbol_constants(java):
    address = read_text(java / "Address.java")
    rules = read_text(java / "AddressRules.java")
    return {
        "point_of_origin": int(extract(r"\bPOINT_OF_ORIGIN\s*=\s*(\d+)\s*;", rules, "point of origin")),
        "total_symbols": int(extract(r"\bTOTAL_SYMBOLS\s*=\s*(\d+)\s*;", rules, "address symbol count")),
        "galactic_symbols": int(extract(r"\bADDRESS_7_CHEVRON\(\(byte\)\s*(\d+)", address, "galactic length")) - 1,
        "extragalactic_symbols": int(extract(r"\bADDRESS_8_CHEVRON\(\(byte\)\s*(\d+)", address, "extragalactic length")) - 1,
    }


def network_options(java):
    options = Settings(java.parent)
    fields = ("randomize_addresses", "generate_random_address_regions", "random_addresses_from_seed",
              "primary_stargate", "disable_dhd_preference", "disable_stargate_generation_preference")
    keys = {field: options.reference("CommonStargateNetworkConfig", field) for field in fields}
    eight = "allow_interstellar_8_chevron_addresses"
    keys[eight] = options.reference("CommonStargateConfig", eight)
    if len(set(keys.values())) != len(keys) or any(row[0] != "Bool" for row in options.rows.values()):
        raise ValueError("Expected distinct boolean options for the original Stargate network")
    return options, keys


def network_defaults(java, configured=None):
    options, keys = configured or network_options(java)
    defaults = {field: bool(options.rows[key][1]) for field, key in keys.items()}
    common = java.parent
    entity = read_text(common / "block_entities/stargate/MilkyWayStargateEntity.java")
    defaults["milky_way_network"] = int(extract(r'TOTAL_SYMBOLS,\s*(-?\d+),\s*MAX_ROTATION\)', entity, "Milky Way default network"))
    registration = read_text(common / "init/StargateInit.java")
    generation = extract(r'STARGATE_TYPES\.register\("milky_way",\s*\(\)\s*->\s*new StargateType<>\(StargateInfo.Gen\.(\w+),',
                         registration, "Milky Way gate generation")
    info = read_text(common / "sgjourney/StargateInfo.java")
    members = extract(r'enum Gen\s*\{([^;]+);', info, "generation order")
    defaults["milky_way_generation"] = re.findall(r'\b(\w+)\s*\(\s*\d+\s*\)', members).index(generation)
    return defaults


def write_network_options(output, options, keys, saved_source):
    from stage_universe_settings import BINDINGS
    destinations = {
        "randomizeAddresses": "randomize_addresses",
        "generateRandomAddressRegions": "generate_random_address_regions",
        "randomAddressFromSeed": "random_addresses_from_seed",
        "prioritizePrimaryStargates": "primary_stargate",
    }
    fields = {key: i for i, key in enumerate(sorted(options.rows))}
    assignments = "\n".join(f"    cfg.{field} = values.value(&OPTIONS[{fields[key]}]) != 0;"
                            for field, key in keys.items())
    overrides = []
    for i, getter in enumerate(BINDINGS):
        upstream = re.search(
            rf"\bboolean\s+{getter}\s*\(\)\s*\{{\s*if\s*\(\s*{getter}\s*==\s*null\s*\)"
            rf"\s*return\s+CommonStargateNetworkConfig\.(\w+)\.get\(\);\s*return\s+{getter};\s*\}}",
            saved_source,
        )
        if not upstream or upstream[1] not in keys:
            raise ValueError(f"Review the Java saved-value precedence for {getter}")
        overrides.append(f"    cfg.{destinations[getter]} = saved[{i}].unwrap_or(common.{upstream[1]});")
    output.write_text(options.rust() + "\n\n"
                      "fn apply_common(values: &CommonValues) -> NetworkDefaults {\n"
                      "    let mut cfg = NETWORK_DEFAULTS;\n" + assignments +
                      "\n    cfg\n}\n\n"
                      "fn effective(common: NetworkDefaults, saved: Option<Values>) -> NetworkDefaults {\n"
                      "    let saved = saved.unwrap_or_default();\n"
                      "    let mut cfg = common;\n" + "\n".join(overrides) +
                      "\n    cfg\n}\n", encoding="utf-8")


def integer(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"expected integer from {minimum} through {maximum}, got {value!r}")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError(f"expected a boolean, got {value!r}")
    return value


def text(value):
    if not isinstance(value, str) or any(ord(character) < 32 for character in value):
        raise ValueError(f"expected a string without control characters, got {value!r}")
    return value


def list_of(value, check):
    if not isinstance(value, list):
        raise ValueError(f"expected a list, got {value!r}")
    return [check(item) for item in value]


def optional_id(record, field):
    return resource_id(record[field]) if field in record else None


def codec_boolean(source, field):
    return extract(rf"Codec\.BOOL\.optionalFieldOf\({field},\s*(true|false)\)", source, field) == "true"


def live_registry_schema(java, mod_id, galaxy_types, constants):
    """Emit the source codec's keys and defaults for order-independent live registration."""
    from stage_unity_growth import compact

    def registry(source):
        return extract(r'REGISTRY_KEY=ResourceKey\.createRegistryKey\(StargateJourney\.sgjourneyLocation\("([^"]+)"\)\)',
                       source, "Universe live registry")

    def keys(source, fields):
        bindings = {}
        for field, codec in fields.items():
            extract(f'({codec})', source, f"Universe live {field} codec")
            bindings[field] = extract(r'String' + field + r'="([^"]+)";', source, f"Universe live {field} key")
        return bindings

    galaxy = compact(read_text(java / "sgjourney/Galaxy.java"))
    region = compact(read_text(java / "sgjourney/AddressRegion.java"))
    address = compact(read_text(java / "sgjourney/Address.java"))
    universe = compact(read_text(java / "data/Universe.java"))
    extract(r'(galaxyTemplate=galaxyRegistry\.get\(galaxyKey\);.*?galaxy=galaxyTemplate\.copyTemplateWithKey\(galaxyKey,galaxyAddressRegions\))',
            galaxy, "saved Galaxy membership with current datapack metadata")
    extract(r'(if\(randomizeAddresses\(\)&&templateRegion\.extragalacticAddress\.isRandomizable\(\)\)'
            r'extragalacticAddress=generateExtragalacticAddress\(templateRegion\.symbolPrefix<=0\?Galaxy\.DEFAULT_SYMBOL_PREFIX:templateRegion\.symbolPrefix,'
            r'generateRandomAddressSeed\(addressRegionKey\.location\(\)\.toString\(\)\)\);)',
            universe, "live extragalactic RNG arguments")
    extract(r'(if\(randomizeAddresses\(\)&&randomizableAddress\.isRandomizable\(\)\)\{'
            r'longsystemValue=generateRandomAddressSeed\(addressRegionKey\.location\(\)\.toString\(\)\);'
            r'galacticAddress=generateAddressInGalaxy\(galaxy,galaxy\.type\.size\(\),systemValue\);)',
            universe, "live galactic RNG arguments")
    extract(r'(voidaddAddressRegion\(Address\.ImmutablegalacticAddress,AddressRegionaddressRegion\)\{'
            r'this\.addressRegions\.put\(galacticAddress,addressRegion\);addressRegion\.addToGalaxy\(this,galacticAddress\);)',
            galaxy, "Java registry-order-dependent fixed galactic address replacement")
    galaxy_keys = keys(galaxy, {
        "NAME": r'Codec\.STRING\.fieldOf\(NAME\)',
        "TYPE": r'GalaxyInit\.CODEC\.fieldOf\(TYPE\)',
        "DEFAULT_SYMBOLS": r'Symbols\.RESOURCE_KEY_CODEC\.fieldOf\(DEFAULT_SYMBOLS\)',
        "SYMBOL_PREFIX": r'Codec\.intRange\(1,Address\.MAX_SYMBOL\)\.optionalFieldOf\(SYMBOL_PREFIX,DEFAULT_SYMBOL_PREFIX\)',
        "POINT_OF_ORIGIN_TABLE": r'PointOfOriginTable\.RESOURCE_KEY_CODEC\.optionalFieldOf\(POINT_OF_ORIGIN_TABLE\)',
        "CAN_GENERATE_ADDRESS_REGIONS": r'Codec\.BOOL\.optionalFieldOf\(CAN_GENERATE_ADDRESS_REGIONS,(?:true|false)\)',
    })
    region_keys = keys(region, {
        "NAME": r'Codec\.STRING\.fieldOf\(NAME\)',
        "POINT_OF_ORIGIN": r'PointOfOrigin\.RESOURCE_KEY_CODEC\.optionalFieldOf\(POINT_OF_ORIGIN\)',
        "SYMBOLS": r'Symbols\.RESOURCE_KEY_CODEC\.optionalFieldOf\(SYMBOLS\)',
        "SYMBOL_PREFIX": r'Codec\.intRange\(1,Address\.MAX_SYMBOL\)\.optionalFieldOf\(SYMBOL_PREFIX,Galaxy\.DEFAULT_SYMBOL_PREFIX\)',
        "EXTRAGALACTIC_ADDRESS": r'Address\.Randomizable\.codec\(Address\.Immutable\.CODEC\)\.fieldOf\(EXTRAGALACTIC_ADDRESS\)',
        "GALACTIC_ADDRESSES": r'Codec\.unboundedMap\(Galaxy\.RESOURCE_KEY_CODEC,Address\.Randomizable\.codec\(Address\.Immutable\.CODEC\)\.fieldOf\(Address\.ADDRESS\)\.codec\(\)\)\.fieldOf\(GALACTIC_ADDRESSES\)',
    })
    address_keys = keys(address, {"SYMBOLS": r'Codec\.INT\.listOf\(\)\.fieldOf\(SYMBOLS\)'})
    address_keys["ADDRESS"] = extract(r'StringADDRESS="([^"]+)";', address, "nested galactic address field")
    address_keys["RANDOMIZABLE"] = extract(r'Codec\.BOOL\.fieldOf\("([^"]+)"\)\.codec\(\)\.decode\(ops,addressPair\.getSecond\(\)\)',
                                          address, "required Java RandomizableCodec flag")
    paths = {"DATA_DIR": mod_id, "GALAXY_DIR": registry(galaxy), "REGION_DIR": registry(region)}
    values = {**paths, **{f"GALAXY_{name}": value for name, value in galaxy_keys.items()},
              **{f"REGION_{name}": value for name, value in region_keys.items()},
              **{f"ADDRESS_{name}": value for name, value in address_keys.items()}}
    code = "".join(f"const {name}: &str = {json.dumps(value)};\n" for name, value in values.items())
    default_generation = str(codec_boolean(galaxy, "CAN_GENERATE_ADDRESS_REGIONS")).lower()
    code += f"const GALAXY_GENERATION_DEFAULT: bool = {default_generation};\n"
    code += f"const DEFAULT_SYMBOL_PREFIX: u8 = {constants['default_symbol_prefix']};\n"
    code += f"const MAX_SYMBOL: u8 = {constants['total_symbols'] - 1};\n"
    code += "const GALAXY_TYPES: &[(&str, u8)] = &[\n"
    code += "".join(f"    ({json.dumps(key)}, {size}),\n" for key, size in sorted(galaxy_types.items()))
    return code + "];\n"


def address(record, length, constants, path, unknown_fields):
    note_unknown_fields(record, {"symbols", "randomizable"}, path, unknown_fields)
    origin = constants["point_of_origin"]
    symbols = list_of(record["symbols"], lambda value: integer(value, origin, constants["total_symbols"] - 1))
    if symbols and symbols[-1] == origin:
        symbols.pop()
    if len(symbols) != length or origin in symbols or len(set(symbols)) != length:
        raise ValueError(f"expected {length} distinct regular address symbols at {path}")
    return {"symbols": symbols, "randomizable": boolean(record["randomizable"])}


def note_unknown_fields(value, known, path, unknown_fields):
    if not isinstance(value, dict):
        raise ValueError(f"expected an object at {path}")
    extra = sorted(value.keys() - known)
    if extra:
        unknown_fields[path] = extra


def read_galaxy(record, constants, default_generation, galaxy_types):
    kind = resource_id(record["type"])
    if kind not in galaxy_types:
        raise ValueError(f"unknown registered galaxy type {kind}")
    return {
        "name": text(record["name"]),
        "kind": kind,
        "symbol_limit": galaxy_types[kind],
        "default_symbols": resource_id(record["default_symbols"]),
        "point_of_origin_table": optional_id(record, "point_of_origin_table"),
        "symbol_prefix": integer(record.get("symbol_prefix", constants["default_symbol_prefix"]), 1, constants["total_symbols"] - 1),
        "can_generate_address_regions": boolean(record.get("can_generate_address_regions", default_generation)),
    }


def read_region(record, constants, galaxies, path, unknown_fields):
    memberships = []
    addresses = record["galactic_addresses"]
    if not isinstance(addresses, dict):
        raise ValueError("galactic_addresses must be an object")
    for key, membership in addresses.items():
        galaxy = resource_id(key)
        if galaxy not in galaxies or any(entry["galaxy"] == galaxy for entry in memberships):
            raise ValueError(f"missing or repeated galaxy {galaxy}")
        note_unknown_fields(membership, {"address"}, f"{path}/galactic_addresses/{key}", unknown_fields)
        memberships.append({
            "galaxy": galaxy,
            "address": address(membership["address"], constants["galactic_symbols"], constants, f"{path}/galactic_addresses/{key}/address", unknown_fields),
        })
    return {
        "name": text(record["name"]),
        "point_of_origin": optional_id(record, "point_of_origin"),
        "symbols": optional_id(record, "symbols"),
        "symbol_prefix": integer(record.get("symbol_prefix", constants["default_symbol_prefix"]), 1, constants["total_symbols"] - 1),
        "extragalactic_address": address(record["extragalactic_address"], constants["extragalactic_symbols"], constants, f"{path}/extragalactic_address", unknown_fields),
        "galactic_addresses": memberships,
    }


def read_location(record, defaults, regions, galaxies, path, unknown_fields, preload_field, navigation):
    region = optional_id(record, navigation["REGION"])
    if region is not None and region not in regions:
        raise ValueError(f"unknown address region {region}")
    pattern = None
    if "template_info" in record:
        info = record["template_info"]
        note_unknown_fields(info, {"prefix", "generate_address_region", "galaxies"}, f"{path}/template_info", unknown_fields)
        galactic_keys = list_of(info["galaxies"], resource_id) if "galaxies" in info else None
        if galactic_keys is not None and any(key not in galaxies for key in galactic_keys):
            raise ValueError("unknown galaxy in a SpaceLocation template")
        pattern = {
            "prefix": text(info["prefix"]),
            "generate_address_region": boolean(info["generate_address_region"]),
            "galaxies": galactic_keys,
        }
    gravity = record.get("parent_gravity", defaults["parent_gravity"])
    if type(gravity) not in (int, float) or not math.isfinite(gravity) or gravity < 0:
        raise ValueError(f"invalid parent gravity {gravity!r}")
    return {
        "address_region": region,
        "pattern": pattern,
        "in_stargate_network": boolean(record.get(navigation["NETWORK"], defaults["in_stargate_network"])),
        "point_of_origin": optional_id(record, navigation["ORIGIN"]),
        "symbols": optional_id(record, navigation["SYMBOLS"]),
        "point_of_origin_table": optional_id(record, navigation["ORIGIN_TABLE"]),
        "parent_gravity": float(gravity),
        "unity_crystals_grow": boolean(record.get("unity_crystals_grow", defaults["unity_crystals_grow"])),
        "generate_in_address_tables": boolean(record.get(navigation["ADDRESS_TABLE"], defaults["generate_in_address_tables"])),
        "preload_stargate_structures": list_of(record.get(preload_field, []), resource_id),
    }


def prefix_locations(source, locations):
    """Order prefix matches using the specificity comparison in SpaceLocation.java."""
    from stage_unity_growth import prefer_longer_prefix
    longest = prefer_longer_prefix(source)
    rows = [(row["pattern"]["prefix"], key) for key, row in locations.items() if row["pattern"] is not None]
    if len({prefix for prefix, _ in rows}) != len(rows):
        raise ValueError("Conflicting space location templates with the same dimension prefix")
    return sorted(rows, key=lambda entry: len(entry[0]), reverse=longest)


def check_unique_addresses(regions):
    seen = {}
    for key, region in regions.items():
        paths = [("extragalactic", region["extragalactic_address"]["symbols"])]
        paths.extend((membership["galaxy"], membership["address"]["symbols"]) for membership in region["galactic_addresses"])
        for domain, symbols in paths:
            index = (domain, tuple(symbols))
            if index in seen:
                raise ValueError(f"ambiguous built-in address in {domain}: {seen[index]} and {key}")
            seen[index] = key


def parse_records(resources, fields, parse, unknown_fields):
    parsed = {}
    for key, (path, record) in resources.items():
        try:
            note_unknown_fields(record, fields, path, unknown_fields)
            parsed[key] = {"id": key, **parse(record, path)}
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{path}: {error}") from error
    return parsed


def rust_value(value):
    if value is None:
        return "None"
    return json.dumps(value, ensure_ascii=False)


def rust_option(value, render=rust_value):
    return "None" if value is None else f"Some({render(value)})"


def rust_struct(name, fields):
    return f"{name} {{ " + ", ".join(f"{key}: {value}" for key, value in fields.items()) + " }"


def rust_record(name, record, **overrides):
    fields = {key: rust_value(value) for key, value in record.items() if key not in overrides}
    return rust_struct(name, {**fields, **overrides})


def rust_region(record):
    memberships = [
        rust_record("GalacticMembership", membership, address=rust_record("AddressTemplate", membership["address"]))
        for membership in record["galactic_addresses"]
    ]
    return rust_record(
        "RegionTemplate", record,
        point_of_origin=rust_option(record["point_of_origin"]),
        symbols=rust_option(record["symbols"]),
        extragalactic_address=rust_record("AddressTemplate", record["extragalactic_address"]),
        galactic_addresses="&[" + ", ".join(memberships) + "]",
    )


def rust_location(record):
    def pattern(value):
        return rust_record("LocationPattern", value, galaxies=rust_option(value["galaxies"], lambda keys: "&" + rust_value(keys)))

    return rust_record(
        "SpaceLocationTemplate", record,
        **{field: rust_option(record[field]) for field in ("address_region", "point_of_origin", "symbols", "point_of_origin_table")},
        pattern=rust_option(record["pattern"], pattern),
        preload_stargate_structures="&" + rust_value(record["preload_stargate_structures"]),
    )


def rust_table(name, record_type, records, render):
    rows = "\n".join(f"    {render(value)}," for value in records.values())
    return f"pub(super) const {name}: &[{record_type}] = &[\n{rows}\n];\n"


def network_tags(java):
    gate = read_text(java / "block_entities/stargate/AbstractStargateEntity.java")
    keys = {name: extract(rf'public static final String {name}\s*=\s*"([^"]+)"', gate, name)
            for name in ("NETWORKS", "RESTRICT_NETWORK")}
    keys["LEGACY_NETWORK"] = extract(r'if\s*\(tag\.contains\("([^"]+)",\s*Tag\.TAG_INT\)\)[^\n]*\s*networks\s*=',
                                     gate, "legacy gate network")
    return keys


def address_routes(dialing):
    """Map the original address dispatcher to the three Horizon lookup operations."""
    calls = dict(re.findall(r'case ADDRESS_([789])_CHEVRON\s*->\s*(\w+)\(server,\s*dialingStargate,\s*address,', dialing))
    implementations = {"get7ChevronStargate": ("Galactic", "getSameGalaxyAddressRegion"),
                       "get8ChevronStargate": ("Extragalactic", "getAddressRegionFromExtragalacticAddress"),
                       "get9ChevronStargate": ("Direct", "getStargateFromAddress")}
    routes = {}
    for size in "789":
        handler = calls.get(size)
        if handler not in implementations:
            raise ValueError(f"Unsupported Java {size}-chevron route: {handler}")
        signature = re.search(rf'private static StargateInfo\.FeedbackMessage {handler}\([^{{]+\)\s*\{{', dialing)
        if not signature:
            raise ValueError(f"Missing Java route method: {handler}")
        # The lookup is performed in the first statements, before any nested blocks.
        prefix = dialing[signature.end():].split("}", 1)[0]
        route, lookup = implementations[handler]
        if lookup + "(" not in prefix:
            raise ValueError(f"Unsupported Java {handler} lookup")
        routes[size] = route
    return routes


def generate(source, java, output, config_file=None):
    mod_id = extract(r'\bMODID\s*=\s*"([a-z0-9_]+)"', read_text(java.parent / "StargateJourney.java"), "mod ID")
    constants = symbol_constants(java / "sgjourney")
    from stage_universe_settings import storage
    settings_java=read_text(java/"data/StargateNetworkSettings.java")
    settings_keys=storage(settings_java)
    region_java=read_text(java / "data/Universe.java")
    if "return Objects.hash(seed, name.hashCode());" not in region_java or region_java.count("seed += i;")!=2:
        raise ValueError("Upstream Universe address seed or retry policy changed")
    if "randomAddress(prefix, 7, Address.ADDRESS_GENERATION_SYMBOLS, seed)" not in region_java or "randomAddress(6, maxAddressSymbol, seed)" not in region_java:
        raise ValueError("Upstream Universe random address arguments changed")
    constants["generation_limit"]=int(extract(r"\bADDRESS_GENERATION_SYMBOLS\s*=\s*(\d+)",read_text(java/"sgjourney/Address.java"),"address generation limit"))
    galaxy_source = read_text(java / "sgjourney/Galaxy.java")
    location_source = read_text(java / "sgjourney/SpaceLocation.java")
    from stage_unity_growth import address_table_fields, navigation_fields, preload_field
    address_table_key, codec_address_table, default_address_table = address_table_fields(location_source)
    navigation, network_default, _ = navigation_fields(location_source)
    navigation["ADDRESS_TABLE"] = address_table_key
    galaxy_init = read_text(java / "init/GalaxyInit.java")
    constants["default_symbol_prefix"] = int(extract(r"\bDEFAULT_SYMBOL_PREFIX\s*=\s*(\d+)\s*;", galaxy_source, "default galaxy prefix"))
    galaxy_types = {
        f"{mod_id}:{name}": integer(int(size), 1, 255)
        for name, size in re.findall(r'GALAXY_TYPES\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*new GalaxyType\((\d+)\)\)', galaxy_init)
    }
    from stage_gate_profiles import route_profiles
    profiles = route_profiles(java, mod_id)
    network_config = network_options(java / "config")
    defaults = network_defaults(java / "config", network_config)
    region_generation = codec_boolean(galaxy_source, "CAN_GENERATE_ADDRESS_REGIONS")
    location_defaults = {
        "in_stargate_network": network_default == "true",
        "unity_crystals_grow": codec_boolean(location_source, "UNITY_CRYSTALS_GROW"),
        "generate_in_address_tables": codec_address_table == "true",
        "parent_gravity": float(extract(r"optionalFieldOf\(PARENT_GRAVITY,\s*(\d+\.\d+)\)", location_source, "parent gravity")),
    }
    preload_key = preload_field(location_source)
    resources = {kind: indexed_resources(source, mod_id, kind) for kind in ("galaxy", "address_region", "space_location")}
    unknown_fields = {}
    galaxies = parse_records(
        resources["galaxy"], {"name", "type", "default_symbols", "symbol_prefix", "point_of_origin_table", "can_generate_address_regions"},
        lambda record, _: read_galaxy(record, constants, region_generation, galaxy_types), unknown_fields,
    )
    regions = parse_records(
        resources["address_region"], {"name", "point_of_origin", "symbols", "symbol_prefix", "extragalactic_address", "galactic_addresses"},
        lambda record, path: read_region(record, constants, galaxies, path, unknown_fields), unknown_fields,
    )
    locations = parse_records(
        resources["space_location"], {"template_info", "parent_gravity", "unity_crystals_grow", preload_key,
                                     *navigation.values()},
        lambda record, path: read_location(record, location_defaults, regions, galaxies, path, unknown_fields,
                                           preload_key, navigation), unknown_fields,
    )
    check_unique_addresses(regions)
    prefixes = prefix_locations(location_source, locations)
    routes = address_routes(read_text(java / "sgjourney/Dialing.java"))
    gate_tags = network_tags(java)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.with_name("universe_live_generated.rs").write_text(live_registry_schema(java, mod_id, galaxy_types, constants), encoding="utf-8")
    write_network_options(output.with_name("universe_config_generated.rs"), *network_config, settings_java)
    from stage_parent_gravity import stage as stage_gravity
    stage_gravity(java, output.with_name('parent_gravity_generated.rs'))
    from stage_gate_preload import generate as preload_policy
    preload=preload_policy(java, output.with_name("gate_preload_generated.rs"), config_file)
    output.write_text(
        "// Generated from the original Universe datapack registries and Java defaults.\n"
        "use super::{AddressTemplate, GalacticMembership, GalaxyTemplate, LocationPattern, NetworkDefaults, RegionTemplate, SpaceLocationTemplate};\n\n"
        f"{settings_keys}\n"
        "pub(super) fn region_seed(world:i64,id:&str)->i64 { let hash=id.encode_utf16().fold(0i32,|a,c|a.wrapping_mul(31).wrapping_add(i32::from(c))); let seed=(world^(world>>32)) as i32; i64::from(31i32.wrapping_add(seed).wrapping_mul(31).wrapping_add(hash)) }\n"
        "pub(super) fn collision_seed(seed:i64,attempt:i64)->i64 { seed.wrapping_add(attempt) }\n"
        f"pub(super) const DEFAULT_PREFIX:u8={constants['default_symbol_prefix']};\n"
        f"pub(super) const GENERATION_LIMIT:u8={constants['generation_limit']};\n"
        f"pub(super) const POINT_OF_ORIGIN: u8 = {constants['point_of_origin']};\n"
        f"pub(super) const GALACTIC_SYMBOLS: usize = {constants['galactic_symbols']};\n"
        f"pub(super) const EXTRAGALACTIC_SYMBOLS: usize = {constants['extragalactic_symbols']};\n"
        f"pub(super) const DEFAULT_GENERATED_ADDRESS_TABLE: bool = {default_address_table};\n"
        f"pub(super) const DEFAULTS: NetworkDefaults = {rust_record('NetworkDefaults', defaults)};\n"
        + "pub(super) const GATE_PROFILES: &[super::GateProfile] = &[\n"
        + "".join("    super::" + rust_record("GateProfile", {"block": block, **profile}) + ",\n" for block, profile in profiles.items())
        + "];\n"
        + "".join(f"pub(crate) const GATE_{name}: &str = {rust_value(tag)};\n" for name, tag in gate_tags.items())
        + "".join(f"pub(super) const ROUTE_{size}: super::AddressRoute = super::AddressRoute::{route};\n" for size, route in routes.items())
        + rust_table("GALAXIES", "GalaxyTemplate", galaxies, lambda record: rust_record("GalaxyTemplate", record, point_of_origin_table=rust_option(record["point_of_origin_table"])))
        + rust_table("REGIONS", "RegionTemplate", regions, rust_region)
        + rust_table("SPACE_LOCATIONS", "SpaceLocationTemplate", locations, rust_location)
        + "pub(super) const PREFIX_LOCATIONS: &[(&str, &str)] = &[\n"
        + "".join(f"    ({rust_value(prefix)}, {rust_value(key)}),\n" for prefix, key in prefixes)
        + "];\n",
        encoding="utf-8",
    )
    return {
        "galaxies": len(galaxies),
        "address_regions": len(regions),
        "space_locations": len(locations),
        "dimension_memberships": sum(location["address_region"] is not None and location["pattern"] is None for location in locations.values()),
        "space_location_patterns": sum(location["pattern"] is not None for location in locations.values()),
        "network_defaults": defaults,
        "network_common_settings": network_config[1],
        "gate_route_profiles": profiles,
        "gate_preload": preload,
        "source_resources": [path for records in resources.values() for path, _ in records.values()],
        "converted_registry_sources": [path for records in resources.values() for path, _ in records.values()],
        "unhandled_fields": unknown_fields,
        "saved_region_addresses": "Native world storage retains resolved template regions, galaxy-specific addresses and collision retries across restarts",
        "gate_selection": "All six original families register assembled gates and have wired portal rendering, connection state and player transit. Five ported families still require in-game verification.",
        "deferred_runtime": {
            "address_generation": "Fresh generation uses world seed plus JVM ResourceKey identity to draw the galaxy, fallback symbol prefix when no galaxy exists, and point of origin. With one eligible galaxy its ID and prefix are fixed. With no origin table the Java fallback is fixed; with one distinct origin the outcome is fixed. The converted baseline point-of-origin report lists distinct outcomes per table. Multi-outcome draws cannot be derived from the Horizon dimension ID.",
            "space_locations": "The NBT migration imports persisted region addresses and dimension assignments. Effective SpaceLocation datapacks can assign registered regions by direct definition or prefix template. Live Galaxy definitions supply the original point-of-origin table even when an existing ID is overridden. New AddressRegion definitions admit fixed glyphs and uncontested first samples from the original per-region seed. Missing seed or potential retries leave the affected extragalactic prefix or galaxy unresolved. Java's Galaxy map overwrites duplicate fixed addresses in registry traversal order, so conflicting definitions remain unresolved and cannot replace persisted routes. Unknown registry types and changes to previously saved AddressRegion definitions remain outside this path. Unchanged bundled assignments preserve older imported dimensions. Fresh generated regions need the complete level set to resolve competing draws, whereas the SDK only lists loaded levels. Choosing among several galaxies or origins can also depend on the JVM ResourceKey identity hash. If a save lacks the original Java map order and two shared galaxies yield different incoming addresses, a newly dialed receiver displays the sender's unique address.",
            "world_features": {
                "structure_preload": "Startup and level-load events use the effective server datapack SpaceLocation (exact ID, longest surviving template prefix, then the Java empty default), preserving tag order, search center and chunk perimeter. Horizon searches at most 100 placement cells versus Java's 150. Regional dials search installed member dimensions without known gateways using the configured Java tag, then retry gate selection. An incomplete scan cannot prove an empty region. Cold dimensions require an available server level or an initiating player to stream them.",
                "parent_gravity": "Server ticks apply the Java forces to authoritative players and the entity families Horizon ticks. Remote client prediction has no writable pre-tick motion or fall distance. Horizon does not dispatch entity_tick_pre for every projectile, and set_fall_distance accepts only players and mobs. LevelRef::day_time shares the engine clock across dimensions.",
                "datapack_overrides": "Cartouche tables, SpaceLocation address-table and Stargate-network inclusion, Unity growth, local glyph and origin-table choices, and engraved symbol/origin tables use effective server data. Custom client glyph textures still need client assets. The original registry traversal order for nested inherited origin tables and Java's lazily registered SpaceLocation traversal order are not exposed by Horizon.",
            },
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    repository = Path(__file__).resolve().parents[1]
    parser.add_argument("--source", type=Path, default=repository / "src/main/resources/data")
    parser.add_argument("--java", type=Path, default=repository / "src/main/java/net/povstalec/sgjourney/common")
    parser.add_argument("--generation-config", type=Path)
    args = parser.parse_args()
    report = json.loads(read_text(args.report)) if args.report.is_file() else {}
    universe = generate(args.source, args.java, args.stage / "src/universe_generated.rs", args.generation_config)
    report["universe"] = universe
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Universe: {universe['galaxies']} galaxies, {universe['address_regions']} address regions and {universe['space_locations']} space locations from the original registries.")


if __name__ == "__main__":
    main()
