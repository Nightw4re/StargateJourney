"""Compile original symbol and point-of-origin tables for the engraved blocks."""
import json
import re
import shutil

from stage_assets import read_json
from stage_cartouches import steps
from stage_mesh import source


def capture(code, pattern):
    found = re.search(pattern, code)
    if found is None:
        raise ValueError("Review original engraving generation: " + pattern)
    return found[1]


def registry(data, java, cls, constant, converted=None):
    name = capture(java[cls], rf'{constant} = StargateJourney.sgjourneyLocation\("([^"]+)"\)')
    folder = data / name
    paths = sorted(folder.rglob("*.json"))
    if converted is not None:
        converted.extend(path.relative_to(data.parents[1]).as_posix() for path in paths)
    return {"sgjourney:" + path.relative_to(folder).with_suffix("").as_posix(): read_json(path)
            for path in paths}


def weight(record, default):
    value = record.get("weight", default)
    if type(value) is not int or not 1 <= value <= 2**31 - 1:
        raise ValueError(f"Invalid engraving-table weight: {record}")
    return value


def stage(project, output):
    root = project / "src/main/java/net/povstalec/sgjourney/common"
    data = project / "src/main/resources/data/sgjourney/sgjourney"
    classes = {cls: source(root / "sgjourney" / (cls + ".java"))
               for cls in ("SymbolTable", "PointOfOriginTable", "PointOfOrigin", "Symbols")}
    definition = source(root / "block_entities/SymbolBlockEntity.java")
    universe = source(root / "data/Universe.java")
    galaxy = source(root / "sgjourney/Galaxy.java")
    for name in ("SymbolTable", "PointOfOriginTable"):
        code = classes[name]
        for fragment in ("int totalWeight = 0;", "totalWeight += ", "randomSource.nextFloat() <= (float)",
                         ".weight() / totalWeight)", 'optionalFieldOf("weight",'):
            if fragment not in code:
                raise ValueError(f"Review original weighting rule in {name}: {fragment}")
    item = source(root / "items/blocks/SymbolBlockItem.java")
    options = (
        "info.contains(SymbolBlockEntity.POINT_OF_ORIGIN_TABLE, Tag.TAG_STRING)",
        "info.contains(SymbolBlockEntity.SYMBOL_TABLE, Tag.TAG_STRING)",
        "info.contains(SymbolBlockEntity.LOCAL_POINT_OF_ORIGIN)",
        "info.contains(SymbolBlockEntity.RANDOM_POINT_OF_ORIGIN)",
        "info.contains(SymbolBlockEntity.SYMBOL_NUMBER, CompoundTag.TAG_INT)",
        "info.contains(SymbolBlockEntity.SYMBOL, CompoundTag.TAG_STRING)",
        "info.contains(SymbolBlockEntity.SYMBOLS, CompoundTag.TAG_STRING)",
    )
    positions = [item.find(option) for option in options]
    if -1 in positions or positions != sorted(positions):
        raise ValueError("Review original SymbolBlockItem precedence")
    required = (
        "if(generationStep == StructureGenEntity.Step.READY)", "if(symbolTable != null)",
        "if(pointOfOriginTable != null)", "symbol.getSymbolNumber(level.getRandom())",
        "this.symbolTable = null;", "this.pointOfOriginTable = null;",
        "if(pointOfOrigin == null)", "if(symbols == null)",
    )
    if not all(item in definition for item in required):
        raise ValueError("Review original SymbolBlockEntity generation order")
    for code, required in (
        (classes["SymbolTable"], ("nextIntBetweenInclusive(minSymbol, maxSymbol)",)),
        (classes["PointOfOriginTable"], (".pointsOfOrigin.add(new WeightedPointOfOrigin(", "table.pointsOfOrigin.addAll(copyFrom.pointsOfOrigin);")),
        (universe, ("PointOfOriginTable.getPointOfOriginTable(spaceLocation.getPointOfOriginTable())",
                    "return galaxy.getRandomPointOfOrigin(level.getRandom())",
                    "return PointOfOrigin.defaultPointOfOrigin()", "return Symbols.defaultSymbols()")),
        (galaxy, ("PointOfOriginTable.getPointOfOriginTable(this.pointOfOriginTable)",
                  "return PointOfOrigin.defaultPointOfOrigin()")),
    ):
        if not all(item in code for item in required):
            raise ValueError("Review original engraving table inheritance, selection or fallback")

    fields = {key: capture(definition, rf'String {key} = "([^"]+)"') for key in
              ("SYMBOL_TABLE", "POINT_OF_ORIGIN_TABLE", "LOCAL_POINT_OF_ORIGIN", "RANDOM_POINT_OF_ORIGIN")}
    structure = source(root / "block_entities/StructureGenEntity.java")
    fields["GENERATION_STEP"] = capture(structure, r'String GENERATION_STEP = "([^"]+)"')
    lines = ["// Generated from the Java block entity, symbol registries and structure step enum."]
    lines.extend(f"pub const {key}: &str = {json.dumps(value)};" for key, value in fields.items())
    lines.extend(f"pub const {name}: i8 = {value};" for name, value in steps(root))
    for label, cls in (("DEFAULT_ORIGIN", "PointOfOrigin"), ("DEFAULT_SYMBOLS", "Symbols")):
        key = capture(classes[cls], r'UNIVERSAL_LOCATION = StargateJourney.sgjourneyLocation\("([^"]+)"\)')
        lines.append(f'pub const {label}: &str = "sgjourney:{key}";')

    converted = []
    origin_tables = registry(data, classes, "PointOfOriginTable", "SYMBOL_TABLES_LOCATION", converted)
    origins = registry(data, classes, "PointOfOrigin", "POINT_OF_ORIGIN_LOCATION")
    symbols = registry(data, classes, "Symbols", "SYMBOLS_LOCATION")
    symbol_tables = registry(data, classes, "SymbolTable", "SYMBOL_TABLES_LOCATION", converted)
    if not all((origin_tables, origins, symbols, symbol_tables)):
        raise ValueError("Missing original registry definitions for engraved symbols or origins")
    symbol_default = int(capture(classes["SymbolTable"], r'optionalFieldOf\("weight", (\d+)\)'))
    origin_default = int(capture(classes["PointOfOriginTable"], r'optionalFieldOf\("weight", (\d+)\)'))
    maximum = int(capture(source(root / "sgjourney/AddressRules.java"), r"TOTAL_SYMBOLS = (\d+);")) - 1
    # Keep the native server reload listener and Java codec defaults tied to this revision.
    for name, cls, field in [("ORIGIN_DIR","PointOfOrigin","POINT_OF_ORIGIN_LOCATION"),
                             ("ORIGIN_TABLE_DIR","PointOfOriginTable","SYMBOL_TABLES_LOCATION"),
                             ("SYMBOL_TABLE_DIR","SymbolTable","SYMBOL_TABLES_LOCATION"),
                             ("SYMBOL_DIR","Symbols","SYMBOLS_LOCATION")]:
        directory = capture(classes[cls], rf'{field} = StargateJourney.sgjourneyLocation\("([^"]+)"\)')
        lines.append(f'pub const {name}: &str = {json.dumps(directory)};')
        for entry in (data / directory).rglob("*.json"):
            target = output / "data" / "sgjourney" / "sgjourney" / entry.relative_to(data)
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(entry,target)
    client_field = capture(classes["PointOfOrigin"], r'ClientPointOfOrigin.RESOURCE_KEY_CODEC.fieldOf\("([^"]+)"\)')
    if 'Codec.intRange(1, Integer.MAX_VALUE).fieldOf("weight")' not in classes["PointOfOrigin"]:
        raise ValueError("Review required membership weight codec")
    lines.append(f"pub const CLIENT_ORIGIN_FIELD:&str={json.dumps(client_field)};")
    lines += [f"pub const SYMBOL_WEIGHT:i32={symbol_default};", f"pub const ORIGIN_WEIGHT:i32={origin_default};",
              f"pub const MAX_SYMBOL:i32={maximum};"]
    for table in origin_tables.values():
        if set(table) - {"copy_from", "points_of_origin"}:
            raise ValueError(f"Unsupported point-of-origin table: {table}")
    native_origins = {
        tag: [(row["point_of_origin"], weight(row, origin_default)) for row in table["points_of_origin"]]
        for tag, table in origin_tables.items()
    }
    for identifier, record in origins.items():
        for entry in record.get("point_of_origin_tables", []):
            if entry["table"] in native_origins:
                native_origins[entry["table"]].append((identifier, weight(entry, origin_default)))

    def inherited(tag, visited=()):
        if tag in visited:
            raise ValueError(f"Cyclic point-of-origin table: {tag}")
        rows = native_origins[tag]
        parent = origin_tables[tag].get("copy_from")
        if parent is not None and parent not in native_origins:
            raise ValueError(f"Unresolved point-of-origin parent {parent} in {tag}")
        return rows if parent is None else rows + inherited(parent, (*visited, tag))

    lines.append("pub const ORIGINS: &[(&str, &[(&str, i32)])] = &[")
    identity_choices = {}
    for tag in native_origins:
        rows = inherited(tag)
        choices = sorted({origin for origin, amount in rows if amount > 0})
        identity_choices[tag] = {"differentOrigins":len(choices), "fixedOrigin": choices[0] if len(choices)==1 else None, "usesDefault":not choices}
        if any(origin not in origins for origin, _ in rows) or sum(w for _, w in rows) > 2**31 - 1:
            raise ValueError(f"Unsupported entries in point-of-origin table {tag}")
        encoded = ", ".join(f"({json.dumps(origin)}, {w})" for origin, w in rows)
        lines.append(f'    ({json.dumps(tag)}, &[{encoded}]),')
    lines.extend(["];", "pub const SYMBOLS: &[(&str, &[(Choice, i32)])] = &["])
    for tag, table in symbol_tables.items():
        if set(table) != {"symbols"} or sum(weight(row, symbol_default) for row in table["symbols"]) > 2**31 - 1:
            raise ValueError(f"Unsupported symbol table {tag}")
        rows = []
        for row in table["symbols"]:
            choice = row["symbol"]
            if isinstance(choice, str) and choice in origins:
                native = f"Choice::Origin({json.dumps(choice)})"
            elif isinstance(choice, dict) and set(choice) <= {"symbols", "min_symbol", "max_symbol"}:
                target = choice.get("symbols")
                lo, hi = choice["min_symbol"], choice["max_symbol"]
                if (target is not None and target not in symbols) or not 1 <= lo <= hi <= maximum:
                    raise ValueError(f"Invalid symbol table choice: {choice}")
                native = f"Choice::Number({f'Some({json.dumps(target)})' if target else 'None'}, {lo}, {hi})"
            else:
                raise ValueError(f"Unknown symbol table choice: {choice}")
            rows.append(f"({native}, {weight(row, symbol_default)})")
        lines.append(f"    ({json.dumps(tag)}, &[{', '.join(rows)}]),")
    lines.append("];")
    (output / "src/symbol_generation_generated.rs").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"symbol_tables": len(symbol_tables), "origin_tables": len(native_origins),
            "converted_registry_sources": converted, "server_data_overrides": True,
            "originalOriginTableOutcomes": identity_choices,
            "limitations": ["New client artwork still requires corresponding client assets.",
                            "For multi-level copy_from or memberships from different resources, traversal follows Horizon's effective resource ordering. Java HashMap/registry traversal order is not portable."]}
