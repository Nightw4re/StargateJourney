"""Extract the Java diagnostic command, ordered calls, headings and acknowledgement."""
import json
import re
from stage_mesh import body, source


def method(text, name):
    match = re.search(r"\b(?:void|int)\s+" + name + r"\([^{}]*\)[^{}]*\{", text)
    if not match:
        raise ValueError(f"Missing Java diagnostic method {name}")
    return body(text, match.end() - 1)[0]


def region_rows(java):
    quoted = r'("(?:[^"\\]|\\.)*")'
    region_source = source(java / "common/data/Universe.java")
    region = re.search(r'System\.out\.println\(' + quoted + r'\s*\+\s*addressRegion\.isGenerated\s*\+\s*'
                       + quoted + r'\s*\+\s*addressRegionEntry\.getKey\(\)\.toString\(\)\s*\+\s*'
                       + quoted + r'\s*\+\s*addressRegion\.getName\(\)\);', method(region_source, "printAddressRegions"))
    galaxy = re.search(r'System\.out\.println\(' + quoted + r'\s*\+\s*addressRegionEntry\.getKey\(\)\.toString\(\)\s*\+\s*'
                       + quoted + r'\s*\+\s*addressRegionEntry\.getValue\(\)\.getName\(\)\);',
                       method(source(java / "common/sgjourney/Galaxy.java"), "printAddressRegions"))
    galaxy_heading = re.search(r'System\.out\.println\(' + quoted + r'\s*\+\s*key\.location\(\)\);',
                               method(region_source, "printGalaxies"))
    address = source(java / "common/sgjourney/Address.java")
    delimiter = re.search(r'\bADDRESS_DIVIDER\s*=\s*' + quoted + r'\s*;', address)
    compact_address = re.sub(r"\s+", "", address)
    uses_delimiter = ("returnaddressIntArrayToString(this.addressArray);" in compact_address
                      and "StringBuilderaddress=newStringBuilder(ADDRESS_DIVIDER);" in compact_address
                      and "address.append(symbol).append(ADDRESS_DIVIDER);" in compact_address)
    region_class = source(java / "common/sgjourney/AddressRegion.java")
    constructor = re.search(r'private\s+AddressRegion\(String\s+name,[^{}]*?\)\s*\{\s*this\(null,\s*false,\s*name,', region_class)
    omits_generated = re.search(r"if\s*\(\s*!\s*addressRegion\.isGenerated\s*\)", region_source)
    if not all((region, galaxy, galaxy_heading, delimiter, uses_delimiter, constructor, omits_generated)):
        raise ValueError("Review Java debugInfo region rows and generated-region provenance")
    literals = [json.dumps(json.loads(value), ensure_ascii=False)
                for value in (*region.groups(), *galaxy.groups(), galaxy_heading[1], delimiter[1])]
    return [f"pub(crate) const DEBUG_REGION_ROW: [&str; 3] = [{', '.join(literals[:3])}];",
            f"pub(crate) const DEBUG_GALAXY_REGION_ROW: [&str; 2] = [{', '.join(literals[3:5])}];",
            f"pub(crate) const DEBUG_GALAXY_PREFIX: &str = {literals[5]};",
            f"pub(crate) const DEBUG_ADDRESS_DIVIDER: &str = {literals[6]};",
            "pub(crate) const DEBUG_DATAPACK_REGION_GENERATED: bool = false;"]


def generate(java, registration, root):
    pattern = (r'dispatcher\.register\(Commands\.literal\(StargateJourney\.MODID\)\s*'
               r'\.then\(Commands\.literal\("([^"]+)"\)\.requires\(\w+\s*->\s*\w+\.hasPermission\(([0-4])\)\)'
               r'\s*\.executes\(CommandInit::printDebugInfo\)\)\);')
    matches = re.findall(pattern, registration)
    if len(matches) != 1:
        raise ValueError("Expected exactly one Java printDebugInfo registration")
    literal, permission = matches[0]
    handlers = {"SpaceLocation.printSpaceLocations":"Locations", "Universe.printAddressRegions":"Regions",
                "Universe.printGalaxies":"Galaxies", "BlockEntityList.printStargates":"Gates",
                "StargateNetwork.printRegionStargates":"RegionGates", "StargateNetwork.printDimensionStargates":"DimensionGates",
                "StargateNetwork.printConnections":"Connections", "BlockEntityList.printTransporters":"Transporters",
                "TransporterNetwork.printDimensions":"DimensionTransporters", "ConduitNetworks.printConduits":"Conduits"}
    q = json.dumps
    instructions = []
    confirmed = None
    for statement in method(registration, "printDebugInfo").split(";"):
        stmt = statement.strip()
        if not stmt or stmt in ("MinecraftServer server = context.getSource().getServer()", "return Command.SINGLE_SUCCESS"):
            continue
        if match := re.fullmatch(r'System\.out\.println\(("(?:[^"\\]|\\.)*")\)', stmt):
            instructions.append("DebugAction::Heading("+q(json.loads(match[1]))+")")
        elif match := re.fullmatch(r'(\w+)(?:\.get\(server\))?\.(print\w+)\(\)', stmt):
            owner, call = match.groups()
            action = handlers.get(owner+"."+call)
            if not action:
                raise ValueError("Unsupported Java debugInfo diagnostic "+stmt)
            directory = "common/sgjourney" if owner == "SpaceLocation" else "common/data"
            definition = method(source(java/directory/(owner+".java")), call)
            heading = re.match(r'\s*System\.out\.println\(("(?:[^"\\]|\\.)*")\);', definition)
            if heading:
                instructions.append("DebugAction::Heading("+q(json.loads(heading[1]))+")")
            elif action != "Conduits":
                raise ValueError("Review Java debugInfo table heading "+call)
            instructions.append("DebugAction::"+action)
        elif match := re.fullmatch(r'context\.getSource\(\)\.sendSuccess\(\(\) -> Component\.literal\(("(?:[^"\\]|\\.)*")\), false\)', stmt):
            confirmed = json.loads(match[1])
        else:
            raise ValueError("Unsupported Java debugInfo statement "+stmt)
    if confirmed is None:
        raise ValueError("Missing Java debugInfo confirmation")
    return ["pub(crate) enum DebugAction { Heading(&'static str), "+", ".join(handlers.values())+" }",
            f"pub(crate) const DEBUG_COMMAND: (&str,u8) = ({q(root+' '+literal)}, {permission});",
            "pub(crate) const DEBUG_ROWS: &[DebugAction] = &["+",".join(instructions)+"];",
            "pub(crate) const DEBUG_PRINTED: &str = "+q(confirmed)+";", *region_rows(java)]
