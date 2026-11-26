"""Convert BuddingUnityBlock's growth chain and dimension policy."""
import json
import re
from stage_assets import write_json


def compact(source):
    return re.sub(r"\s+", "", re.sub(r"//[^\n]*|/\*.*?\*/", "", source, flags=re.S))


def read_rules(java, registry, location):
    code = compact(java)
    def required(pattern, source=code):
        match = re.search(pattern, source)
        if not match:
            raise ValueError(f"Unsupported Java unity growth rule: {pattern}")
        return match
    chance = int(required(r"GROWTH_CHANCE=(\d+);")[1])
    amount = int(required(r"returnstate.isAir\(\)\|\|state.is\(Blocks.WATER\)&&state.getFluidState\(\).getAmount\(\)==(\d+);")[1])
    required(r"Direction\[\]DIRECTIONS=Direction.values\(\);")
    required(r"publicvoidrandomTick\(BlockStatestate,ServerLevellevel,BlockPospos,RandomSourcerandomSource\)\{"
             r"if\(!SpaceLocation.fromDimension\(level.getServer\(\),level.dimension\(\)\).unityCrystalsGrow\(\)\)return;"
             r"if\(randomSource.nextInt\(GROWTH_CHANCE\)==0\)\{Directiondirection=DIRECTIONS\[randomSource.nextInt\(DIRECTIONS.length\)\];"
             r"BlockPoscrystalPos=pos.relative\(direction\);BlockStatecrystalState=level.getBlockState\(crystalPos\);BlockcrystalBlock=null;")
    first, steps = required(r"if\(canClusterGrowAtState\(crystalState\)\)crystalBlock=BlockInit\.(\w+)\.get\(\);(.*?)if\(crystalBlock!=null\)").groups()
    required(r"if\(crystalBlock!=null\)\{BlockStatenewCrystalState=crystalBlock.defaultBlockState\(\).setValue\(UnityClusterBlock.FACING,direction\)"
             r".setValue\(UnityClusterBlock.WATERLOGGED,crystalState.getFluidState\(\).getType\(\)==Fluids.WATER\);level.setBlockAndUpdate\(crystalPos,newCrystalState\);\}\}\}")
    by_field = dict(re.findall(r'DeferredBlock<\w+>\s*(\w+)\s*=\s*registerBlock\("([\w/]+)"', registry))
    chain = [first]
    step = re.compile(r"elseif\(crystalState.is\(BlockInit\.(\w+)\.get\(\)\)&&crystalState.getValue\(UnityClusterBlock.FACING\)==direction\)crystalBlock=BlockInit\.(\w+)\.get\(\);")
    while steps:
        item = step.match(steps)
        if not item or item[1] != chain[-1] or item[2] in chain:
            raise ValueError("Unsupported Java unity bud progression")
        chain.append(item[2])
        steps = steps[item.end():]
    dynamic = required(r"defaultSpaceLocation\(ResourceKey<Level>dimension\)\{SpaceLocationspaceLocation=newSpaceLocation\(Optional.empty\(\),(?:true|false),[\d.]+,(true|false),", compact(location))[1]
    if chance <= 0 or not 0 <= amount <= 255:
        raise ValueError("Invalid Java unity growth bounds")
    return chance, amount, dynamic, ["sgjourney:" + by_field[field] for field in chain]


def prefer_longer_prefix(source):
    method = re.search(r"static SpaceLocation findSpaceLocationTemplate\([^)]*\)\s*\{(.*?)return bestTemplate;", source, re.S)
    body = " ".join(method[1].split()) if method else ""
    comparison = re.search(r"isMoreSpecific = bestTemplate == null \|\| bestTemplate\.templateInfo\.prefix\.length\(\) ([<>]) prefix\.length\(\);", body)
    if not comparison or "if (dimLocation.startsWith(prefix) && isMoreSpecific)" not in body:
        raise ValueError("Unsupported SpaceLocation.findSpaceLocationTemplate prefix selection")
    return comparison[1] == "<"


def preload_field(location):
    text = compact(location)
    codec = re.search(r'TagKey\.codec\(Registries\.STRUCTURE\)\.listOf\(\)\.optionalFieldOf\((\w+),List\.of\(\)\)'
                      r'\.forGetter\(spaceLocation->spaceLocation\.preloadStargateStructures\)', text)
    field = codec and re.search(r'\b' + re.escape(codec[1]) + r'\s*=\s*"([^"]+)"', location)
    dynamic = re.search(r'defaultSpaceLocation\(ResourceKey<Level>dimension\)\{[^}]*?List\.of\(\),(?:true|false)\);', text)
    if not (field and dynamic):
        raise ValueError("Review original SpaceLocation preload structure tag codec and dynamic default")
    return field[1]


def address_table_fields(location):
    """Read the Java codec field and the separate default for an unknown dimension."""
    code = compact(location)
    codec = re.search(r'Codec\.BOOL\.optionalFieldOf\((\w+),(true|false)\)'
                      r'\.forGetter\(spaceLocation->spaceLocation\.generateInAddressTables\)', code)
    key = codec and re.search(r'\b' + re.escape(codec[1]) + r'\s*=\s*"([^"]+)"', location)
    dynamic = re.search(r'defaultSpaceLocation\(ResourceKey<Level>dimension\)\{[^}]*?List\.of\(\),(true|false)\);', code)
    used = 'if(spaceLocation.generateInAddressTables())ADDED_TO_ADDRESS_TABLES.add(spaceLocation);'
    if not (key and dynamic and used in code):
        raise ValueError("Review Java SpaceLocation address table inclusion")
    return key[1], codec[2], dynamic[1]


def navigation_fields(location):
    code = compact(location)
    fields = {}
    for name, codec, getter in (
        ("ORIGIN", "PointOfOrigin", "pointOfOrigin"),
        ("SYMBOLS", "Symbols", "symbols"),
        ("ORIGIN_TABLE", "PointOfOriginTable", "pointOfOriginTable"),
        ("REGION", "AddressRegion", "addressRegionKey"),
    ):
        binding = re.search(rf'{codec}\.RESOURCE_KEY_CODEC\.optionalFieldOf\((\w+)\)'
                            rf'\.forGetter\(spaceLocation->Optional\.ofNullable\(spaceLocation\.{getter}\)\)', code)
        key = binding and re.search(r'\b' + re.escape(binding[1]) + r'\s*=\s*"([^"]+)"', location)
        if not key:
            raise ValueError(f"Review Java SpaceLocation {getter} codec")
        fields[name] = key[1]
    codec = re.search(r'Codec\.BOOL\.optionalFieldOf\((\w+),(true|false)\)'
                      r'\.forGetter\(spaceLocation->spaceLocation\.inStargateNetwork\)', code)
    key = codec and re.search(r'\b' + re.escape(codec[1]) + r'\s*=\s*"([^"]+)"', location)
    dynamic = re.search(r'defaultSpaceLocation\(ResourceKey<Level>dimension\)\{SpaceLocationspaceLocation=newSpaceLocation\(Optional\.empty\(\),(true|false),', code)
    if not (key and dynamic):
        raise ValueError("Review Java SpaceLocation network inclusion")
    if not ("if(template.templateInfo.generateAddressRegion&&Universe.get(server).generateRandomAddressRegions())" in code
            and "elseif(spaceLocation.addressRegionKey!=null)" in code):
        raise ValueError("Review Java SpaceLocation generated and explicit region precedence")
    fields["NETWORK"] = key[1]
    return fields, codec[2], dynamic[1]


def template_fields(location, galaxy):
    """Bind the required fields and optional key list from TemplateInfo.CODEC."""
    record = compact(location).partition("recordTemplateInfo(")[2]
    codec = re.search(r"RecordCodecBuilder\.create\(instance->instance\.group\((.*?)\)\.apply\(instance,TemplateInfo::new\)\)", record)
    shape = (r"Codec\.STRING\.fieldOf\((\w+)\)\.forGetter\(templateInfo->templateInfo\.prefix\),"
             r"Codec\.BOOL\.fieldOf\((\w+)\)\.forGetter\(templateInfo->templateInfo\.generateAddressRegion\),"
             r"Galaxy\.RESOURCE_KEY_CODEC\.listOf\(\)\.optionalFieldOf\((\w+)\)\.forGetter\(templateInfo->Optional\.ofNullable\(templateInfo\.galaxies\)\)")
    fields = codec and re.fullmatch(shape, codec[1])
    if not fields or "RESOURCE_KEY_CODEC=ResourceKey.codec(REGISTRY_KEY);" not in compact(galaxy):
        raise ValueError("Review SpaceLocation.TemplateInfo.CODEC and Galaxy.RESOURCE_KEY_CODEC")
    constants = dict(re.findall(r'String(\w+)="([^"]+)";', record))
    return [constants[field] for field in fields.groups()]


def stage(common, pack, initializers):
    registry = (common / "init/BlockInit.java").read_text(encoding="utf-8-sig")
    java = (common / "blocks/BuddingUnityBlock.java").read_text(encoding="utf-8-sig")
    location = (common / "sgjourney/SpaceLocation.java").read_text(encoding="utf-8-sig")
    chance, amount, dynamic, chain = read_rules(java, registry, location)
    gravity_name = re.search(r'PARENT_GRAVITY\s*=\s*"([^"]+)"', location)
    gravity_default = re.search(r'optionalFieldOf\(PARENT_GRAVITY,\s*([\d.]+)\)', location)
    gravity_unknown = re.search(r'defaultSpaceLocation\(ResourceKey<Level>dimension\)\{SpaceLocationspaceLocation=newSpaceLocation\(Optional.empty\(\),(?:true|false),([\d.]+),', compact(location))
    if not (gravity_name and gravity_default and gravity_unknown):
        raise ValueError("Review SpaceLocation parent gravity codec and dynamic default")
    field = re.search(r'UNITY_CRYSTALS_GROW\s*=\s*"([^"]+)"', location)
    codec_default = re.search(r'Codec\.BOOL\.optionalFieldOf\(UNITY_CRYSTALS_GROW,\s*(true|false)\)', location)
    template_key = re.search(r'TEMLPATE_INFO\s*=\s*"([^"]+)"', location)
    prefix, region_flag, galaxies = template_fields(location, (common / "sgjourney/Galaxy.java").read_text(encoding="utf-8-sig"))
    address_key, address_default, _ = address_table_fields(location)
    navigation, network_default, unknown_network = navigation_fields(location)
    navigation_keys = "".join(f"const {name}_FIELD: &str = {json.dumps(key)};\n" for name, key in navigation.items())
    registry_path = re.search(r'REGISTRY_KEY\s*=\s*ResourceKey\.createRegistryKey\(StargateJourney\.sgjourneyLocation\("([^"]+)"\)', location)
    mod = (common.parent / "StargateJourney.java").read_text(encoding="utf-8-sig")
    namespace = re.search(r'\bMODID\s*=\s*"([^"]+)"', mod)
    if not all((field, codec_default, template_key, registry_path, namespace)):
        raise ValueError("Unrecognized Java SpaceLocation data-pack binding")
    ids = sorted("sgjourney:" + name for name, expr in initializers.items() if re.search(r"\bnew BuddingUnityBlock\(", expr))
    for rid in ids:
        name = rid.split(":", 1)[1]
        if ".randomTicks()" not in initializers[name]:
            raise ValueError("BuddingUnityBlock no longer registers random ticks")
        path = pack / "data/sgjourney/horizon/block" / (name + ".json")
        definition = json.loads(path.read_text(encoding="utf-8"))
        definition.setdefault("properties", {})["random_ticks"] = True
        write_json(path, definition)
    (pack / "src/unity_growth_generated.rs").write_text(
        f"const BLOCKS: &[&str] = &{json.dumps(ids)};\nconst STAGES: &[&str] = &{json.dumps(chain)};\n"
        f"const CHANCE: i32 = {chance};\nconst WATER_AMOUNT: u8 = {amount};\nconst UNKNOWN_DIMENSION_GROWS: bool = {dynamic};\n"
        f"const GRAVITY_FIELD: &str = {json.dumps(gravity_name[1])};\nconst DEFAULT_GRAVITY_IN_PACK: f64 = {float(gravity_default[1])};\nconst UNKNOWN_GRAVITY: f64 = {float(gravity_unknown[1])};\n"
        f"const PREFER_LONGER_PREFIX: bool = {str(prefer_longer_prefix(location)).lower()};\n"
        f"const ADDRESS_TABLE_FIELD: &str = {json.dumps(address_key)};\nconst DEFAULT_ADDRESS_TABLE_IN_PACK: bool = {address_default};\n"
        f"{navigation_keys}const DEFAULT_NETWORK_IN_PACK: bool = {network_default};\nconst UNKNOWN_IN_NETWORK: bool = {unknown_network};\n"
        f"const PRELOAD_FIELD: &str = {json.dumps(preload_field(location))};\n"
        f"const SPACE_LOCATION_DIRECTORY: &str = {json.dumps(namespace[1] + '/' + registry_path[1])};\n"
        f"const UNITY_FIELD: &str = {json.dumps(field[1])};\nconst DEFAULT_GROWS_IN_PACK: bool = {codec_default[1]};\n"
        f"const TEMPLATE_FIELD: &str = {json.dumps(template_key[1])};\nconst PREFIX_FIELD: &str = {json.dumps(prefix)};\n"
        f"const REGION_FLAG_FIELD: &str = {json.dumps(region_flag)};\nconst GALAXIES_FIELD: &str = {json.dumps(galaxies)};\n",
        encoding="utf-8")
    return {"blocks": ids, "stages": chain, "growth_chance_denominator": chance, "water_amount": amount,
            "dimension_rule": "SpaceLocation.unityCrystalsGrow (exact location, longest prefix, then Java dynamic default)",
            "sdk_gaps": ["LevelWriteHost exposes no isAir predicate for additional air blocks registered by other mods"]}
