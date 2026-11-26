"""Stage original cartouche structures, generation steps and weighted address tables."""
import json
import re

from stage_assets import read_json, stage_translations, structure_source, write_json
from stage_gate_structures import identifier_path, render_pedestal
from stage_gate_structures import supported_states

SET = "sgjourney:cartouche"
TYPE = "stargatejourney_dev:cartouche_monument"


def address_tables(source, java, converted=None):
    text = (java / "sgjourney/AddressTable.java").read_text(encoding="utf-8")
    compact = re.sub(r"\s+", "", re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S))
    generated_test = re.search(r"totalWeight\+=1;if\(level\.getRandom\(\)\.nextFloat\(\)(<=|<)1F/totalWeight\)", compact)
    weighted_test = re.search(r"totalWeight\+=address\.weight\(\);if\(level\.getRandom\(\)\.nextFloat\(\)"
                              r"(<=|<)\(float\)address\.weight\(\)/totalWeight\)", compact)
    if not generated_test or not weighted_test or generated_test[1] != weighted_test[1]:
        raise ValueError("Unrecognized Java AddressTable weighted comparison")
    operator = weighted_test[1]
    required = ["localGalaxyEntry.getKey().equals(otherGalaxyEntry.getKey())",
                "address.addressDimension().right().isPresent()||level.getServer().getLevel("]
    if not all(snippet in compact for snippet in required):
        raise ValueError("Unrecognized Java AddressTable reservoir selection or eligibility")
    weight = int(re.search(r'optionalFieldOf\("weight",\s*(\d+)\)', text)[1])
    mod_source = (java.parent / "StargateJourney.java").read_text(encoding="utf-8")
    namespace = re.search(r'\bMODID\s*=\s*"([^"]+)"', mod_source)[1]
    registry = re.search(r'\bADDRESS_TABLES_LOCATION\s*=\s*StargateJourney\.sgjourneyLocation\("([^"]+)"\)', text)[1]
    address = (java / "sgjourney/Address.java").read_text(encoding="utf-8")
    lower, upper, default_type = map(int, re.search(
        r'Codec\.intRange\((\d+),\s*(\d+)\)\.optionalFieldOf\("address_type",\s*(\d+)\)', address,
    ).groups())
    generated_type = int(re.search(
        r"public Dimension\(ResourceKey<Level> dimension\)\s*\{\s*"
        r"this\(dimension,\s*Optional\.empty\(\),\s*Type\.ADDRESS_(\d+)_CHEVRON\);", address,
    )[1])
    lines = []
    for ns in sorted(source.iterdir()):
        root = ns / namespace / registry
        for p in sorted(root.rglob("*.json")):
            table = read_json(p)
            if set(table) != {"include_generated_addresses", "addresses"} or type(table["include_generated_addresses"]) != bool:
                raise ValueError(f"Unsupported address table {p}")
            entries = []
            for entry in table["addresses"]:
                value = entry["address"]
                w = entry.get("weight", weight)
                if set(entry) - {"address", "weight"} or type(w) != int or not 1 <= w <= 2**31-1:
                    raise ValueError(f"Invalid weighted address in {p}")
                if set(value) == {"symbols"} and all(type(i) == int for i in value["symbols"]):
                    choice = "Choice::Fixed(&" + json.dumps(value["symbols"]) + ")"
                elif "dimension" in value and not set(value) - {"dimension", "galaxy", "address_type"}:
                    galaxy = f'Some({json.dumps(value["galaxy"])})' if "galaxy" in value else "None"
                    kind = value.get("address_type", default_type)
                    if type(kind) is not int or not lower <= kind <= upper:
                        raise ValueError(f"Invalid address type in {p}")
                    choice = f'Choice::Dimension({json.dumps(value["dimension"])}, {galaxy}, {kind})'
                else:
                    raise ValueError(f"Unsupported address {value} in {p}")
                entries.append(f"({choice}, {w})")
            name = f"{ns.name}:{p.relative_to(root).with_suffix('').as_posix()}"
            lines.append(f'    ({json.dumps(name)}, {str(table["include_generated_addresses"]).lower()}, &[{", ".join(entries)}]),')
            if converted is not None:
                converted.append(p.relative_to(source).as_posix())
    return "\n".join([f"pub(crate) const GENERATED_ADDRESS_TYPE: i8 = {generated_type};",
                      f"pub(crate) const DEFAULT_ADDRESS_WEIGHT: i32 = {weight};",
                      f"pub(crate) const DEFAULT_ADDRESS_TYPE: i8 = {default_type};",
                      f"pub(crate) const ADDRESS_TYPE_RANGE: std::ops::RangeInclusive<i8> = {lower}..={upper};",
                      f"pub(crate) const ADDRESS_TABLE_DIRECTORY: &str = {json.dumps(namespace + '/' + registry)};",
                      f"pub(crate) fn replace(draw: f32, weight: i32, total: i32) -> bool {{draw {operator} weight as f32 / total as f32}}",
                      "pub(crate) static TABLES: &[(&str, bool, &[(Choice, i32)])] = &[", *lines, "];"])


def advance_engraving_step(payload, enums, nbt):
    # Both Java readers require TAG_BYTE. Missing state denotes a pre-engraved block.
    step = payload.get("generation_step")
    if type(step) is nbt.Byte and int(step) == enums["SETUP"]:
        payload["generation_step"] = nbt.Byte(enums["READY"])
        return True
    return False


def steps(java):
    source = (java / "block_entities/StructureGenEntity.java").read_text()
    source = re.sub(r"//[^\n]*", "", source)
    body = re.search(r"enum\s+Step\s*\{([^;]+);", source)[1]
    names = [s.strip() for s in body.split(",")]
    for name in ("CartoucheBlockEntity", "SymbolBlockEntity"):
        body = (java / f"block_entities/{name}.java").read_text()
        lifecycle = re.search(r"void\s+generateInStructure\([^)]*\)\s*\{([^}]+)", body)
        if not lifecycle or not re.search(r"if\(generationStep\s*==\s*Step\.SETUP\)\s*generationStep\s*=\s*Step\.READY;", lifecycle[1]):
            raise ValueError(f"Original {name} structure initialization changed")
    return [(k, names.index(k)) for k in ("SETUP", "READY", "GENERATED")]


def ring_fuel(java):
    sources = ["block_entities/transporter/AbstractTransportRingsEntity.java",
               "block_entities/transporter_controller/GoauldRingPanelEntity.java"]
    adapters = (java / "init/BlockEntityInit.java").read_text(encoding="utf-8")
    ids = re.findall(r'\b(?:GOAULD_RING_PANEL|GOAULD_TRANSPORT_RINGS|ANCIENT_TRANSPORT_RINGS)\s*=\s*\w+\.register\(\s*"([^"]+)"',adapters)
    if not ids:
        raise ValueError("Missing original ring/panel entity registrations")
    divisors = set()
    for path in sources:
        body = (java / path).read_text(encoding="utf-8")
        found = re.search(r'energyItemHandler\.setStackInSlot\(0,\s*PowerCellItem\.randomLiquidNaquadahSetup\('
                          r'CommonTechConfig\.vial_capacity\.get\(\)\s*/\s*(\d+),\s*CommonTechConfig\.vial_capacity\.get\(\)\)\)', body)
        if not found:
            raise ValueError(f"Unsupported generation of ring fuel in {path}")
        divisors.add(int(found[1]))
    vial = (java / "items/VialItem.java").read_text(encoding="utf-8")
    reservoir = (java / "items/PowerCellItem.java").read_text(encoding="utf-8")
    if (len(divisors)!=1 or not min(divisors) or "Random random = new Random();" not in vial
            or "liquidNaquadahSetup(random.nextInt(minCapacity, maxCapacity + 1))" not in vial
            or "insertItem(0, VialItem.randomLiquidNaquadahSetup(minCapacity, maxCapacity), false)" not in reservoir):
        raise ValueError("Unsupported Java random vial fill or power cell insert")
    fluid_ref = re.search(r'liquidNaquadahSetup\(int amount\)\s*\{\s*return FluidItem\.fluidSetup\(ItemInit\.VIAL\.get\(\),\s*FluidInit\.(\w+)\.get\(\),\s*amount\)',vial)[1]
    source = (java / "init/FluidInit.java").read_text(encoding="utf-8")
    fluid_id = re.search(rf'\b{fluid_ref}\s*=\s*FLUIDS.register\("([^"]+)"',source)[1]
    names = ', '.join(json.dumps('sgjourney:'+id) for id in ids)
    return [f"pub(crate) const RING_FUEL_BLOCKS: &[&str] = &[{names}];",
            f"pub(crate) const RING_FUEL_DIVISOR: i32 = {min(divisors)};",
            f'pub(crate) const RING_FLUID: &str = "sgjourney:{fluid_id}";']


def reader(java, families, source, pack):
    cartouche = (java / "blocks/CartoucheBlock.java").read_text(encoding="utf-8")
    method = cartouche.split("protected InteractionResult useWithoutItem", 1)[1].split("public abstract ItemLike", 1)[0]
    if ("getItemInHand(InteractionHand.MAIN_HAND).isEmpty()" not in method
            or "symbolBlockEntity.getSymbolNumber() == 0" not in method
            or "address.toComponent(true)" not in method):
        raise ValueError("Unsupported cartouche empty-hand reader")
    rows = re.findall(r'player\.sendSystemMessage\(Component\.translatable\("([^"]+)"\)\.append\(Component\.literal\("([^"]+)".*?withStyle\(ChatFormatting\.(\w+)\)', method)
    if [row[0].rsplit(".",1)[-1] for row in rows] != ["dimension","address","symbols","address_table"]:
        raise ValueError("Unsupported cartouche chat component order")
    address = (java / "sgjourney/Address.java").read_text(encoding="utf-8")
    colors = re.findall(r'ADDRESS_\w+\(\(byte\)\s*(\d+),\s*ChatFormatting\.(\w+)\)', address)
    if [int(n) for n,_ in colors] != [0,7,8,9]:
        raise ValueError("Unsupported Address.Type reader colors")
    lines = [f"pub(crate) const CHAT_{k.rsplit('.',1)[-1].upper()}: (&str,&str,&str) = ({json.dumps(k)}, {json.dumps(s)}, {json.dumps(c.lower())});" for k,s,c in rows]
    names = sorted(k for k,v in families.items() if v.startswith("SymbolBlock."))
    lines += [f"pub(crate) const SYMBOL_BLOCKS: &[&str] = &{json.dumps(names)};",
              f"pub(crate) const ADDRESS_COLORS: [&str;4] = {json.dumps([c.lower() for _,c in colors])};"]
    if pack is not None:
        stage_translations(source.parent / "assets/sgjourney", pack, [k for k,_,_ in rows])
    return lines


def generate(source, data, prepared, report, pack=None, common_generation=None):
    common = common_generation is not None
    set_id = "common_stargates:cartouche" if common else SET
    java = source.parents[1] / "java/net/povstalec/sgjourney/common"
    enums = dict(steps(java))
    registrations = (java / "init/BlockInit.java").read_text(encoding="utf-8")
    families = dict((f"sgjourney:{name}", family) for name,family in re.findall(
        r'=\s*register\w*\("([^"]+)",\s*\(\)\s*->\s*new\s+'
        r'(SymbolBlock\.\w+|CartoucheBlock\.\w+|RotatedPillarBlock|FirePitBlock)\(',
        registrations))
    supported_entities = {key for key,family in families.items() if family.startswith(("SymbolBlock.", "CartoucheBlock."))}
    block_states = {}
    def check_mod_state(block, state):
        if block not in families:
            raise ValueError(f"Unsupported cartouche monument block {block}")
        if block not in block_states:
            path = source.parent / "assets" / identifier_path(block, "blockstates", ".json")
            models = read_json(path)["variants"]
            block_states[block] = [dict(pair.split("=") for pair in variant.split(",") if pair) for variant in models]
        if dict(state.get("Properties", {})) not in block_states[block]:
            raise ValueError(f"Invalid cartouche monument state {state}")

    lines = []
    if not common:
        symbols_java = (java / "sgjourney/Symbols.java").read_text()
        default_symbols = re.search(r'UNIVERSAL_LOCATION\s*=\s*StargateJourney.sgjourneyLocation\("([^"]+)"\)', symbols_java)[1]
        converted = []
        lines = ["// Generated from SGJourney structures, address tables and Java registry defaults.",
                 "use super::{Choice, Compound, Pedestal, Tag};", address_tables(source, java, converted),
                 f'pub(crate) const DEFAULT_SYMBOLS: &str = "sgjourney:{default_symbols}";']
        report["cartouche_address_registry"] = {"converted_registry_sources": converted}
        lines.extend(f"pub(crate) const {key}: i8 = {value};" for key,value in enums.items())
        lines.extend(ring_fuel(java))
        lines.extend(reader(java, families, source, pack))
    original_path = identifier_path(set_id, "worldgen/structure_set", ".json")
    original = structure_source(source/original_path)
    placement = dict(original["placement"])
    exclusion = placement.pop("exclusion_zone",None)
    if placement["type"] != "minecraft:random_spread":
        raise ValueError("Unsupported cartouche spread strategy")
    if common:
        if exclusion:
            raise ValueError("Unsupported original common cartouche exclusion rule")
        lines = ["pub(super) static COMMON_PIECES: &[Pedestal] = &["]
        if not common_generation:
            write_json(data / "common_stargates/tags/worldgen/biome/horizon_common_disabled.json",{"replace":False,"values":[]})
    else:
        excluded = read_json(source / identifier_path(exclusion["other_set"], "worldgen/structure_set", ".json"))
        if set(excluded["placement"]) != {"type","salt"} or excluded["placement"]["type"] != "sgjourney:stargate_placement":
            raise ValueError("Cannot project original cartouche exclusion over this structure placement")
        lines += [f"pub(super) const EXCLUSION: (i32,i32) = ({excluded['placement']['salt']}, {exclusion['chunk_count']});",
                  "pub(super) static PIECES: &[Pedestal] = &["]
    try:
        import nbtlib as nbt
    except ImportError:
        return "\n".join([*lines, "];", ""])
    enabled = []
    tables = set()
    for member in original["structures"]:
        name = member["structure"]
        relative = identifier_path(name, "worldgen/structure", ".json")
        d = read_json(source / relative)
        if common and d.pop("common_stargates",None) is not True:
            raise ValueError(f"Unexpected common_stargates config for {name}")
        if common and not common_generation:
            d["biomes"] = "#common_stargates:horizon_common_disabled"
        if d["biomes"].lstrip("#") in report["deferred_biome_tags"]:
            continue
        if (d["type"] != SET or d["size"] != 1 or d["use_expansion_hack"]
                or d["project_start_to_heightmap"] != "OCEAN_FLOOR_WG" or set(d["start_height"]) != {"absolute"}
                or d.get("terrain_adaptation", "none") not in {"beard_thin","none"}
                or set(d) - {"type","start_pool","size","use_expansion_hack","max_distance_from_center","biomes",
                             "step","start_height","project_start_to_heightmap","spawn_overrides","terrain_adaptation"}):
            raise ValueError(f"Unsupported cartouche root settings for {name}")
        pool = read_json(source / identifier_path(d["start_pool"],"worldgen/template_pool",".json"))
        entry, = pool["elements"]
        elem = entry["element"]
        if (pool["fallback"] != "minecraft:empty" or entry["weight"] != 1 or elem["element_type"] != "minecraft:single_pool_element"
                or elem["processors"] != "minecraft:empty" or elem["projection"] != "rigid"):
            raise ValueError(f"Unsupported cartouche root pool for {name}")
        template = nbt.load(source / identifier_path(elem["location"], "structure", ".nbt"))
        if template["entities"] or "palettes" in template:
            raise ValueError(f"Unsupported secondary entities in {name}")
        extras = set()
        for b in template["blocks"]:
            state = template["palette"][int(b["state"])]
            block = str(state["Name"])
            if block.startswith("sgjourney:") and block not in extras:
                extras.add(block)
                for variant in template["palette"]:
                    if variant["Name"] == block:
                        check_mod_state(block, variant)
            if block.startswith("minecraft:") and block in {"minecraft:jigsaw","minecraft:structure_block"}:
                raise ValueError(f"Unsupported connector in {name}")
            if "nbt" in b:
                if b["nbt"].get("id") != block or block not in supported_entities:
                    raise ValueError(f"Unexpected cartouche entity {block} in {name}")
                payload = b["nbt"]
                advance_engraving_step(payload, enums, nbt)
                if "address_table" in payload:
                    table = str(payload["address_table"])
                    if not (source / identifier_path(table,"sgjourney/address_table",".json")).is_file():
                        raise ValueError(f"Missing address table {table} in {name}")
                    tables.add(table)
        names = supported_states(template, prepared, name, extras)
        lines.append(render_pedestal(template, name, d["start_height"]["absolute"], names,
                                     beard=d.get("terrain_adaptation") == "beard_thin"))
        out = {key:d[key] for key in ("biomes","step","spawn_overrides","terrain_adaptation") if key in d}
        write_json(data / relative, {**out, "type":("stargatejourney_dev:common_cartouche" if common else TYPE), "cartouche":name})
        enabled.append(member)
        report["deferred_structure_generation"].pop(relative.as_posix())
    if enabled:
        write_json(data / original_path, {"structures":enabled, "placement":placement})
    if enabled == original["structures"]:
        report["deferred_structure_generation"].pop(original_path.as_posix())
    elif enabled:
        report["deferred_structure_generation"][original_path.as_posix()] = (
            f"{len(enabled)}/{len(original['structures'])} monuments registered; remaining required biome tags are unavailable"
        )
    report["common_cartouche_monuments" if common else "cartouche_monuments"] = {"structures":[m["structure"] for m in enabled], "address_tables":sorted(tables),
                                    "excludes":exclusion, "placement":placement}
    return "\n".join([*lines, "];", ""])

