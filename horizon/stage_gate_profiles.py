"""Join public Java gate capabilities, block registries and concrete gate constructors."""
import re


def entries(pattern, text):
    return dict(re.findall(pattern, text, re.S))


def route_profiles(common, namespace, *, saved_types=False):
    def read(name):
        return (common / name).read_text(encoding="utf-8-sig")

    registrations = (common.parent / "StargateJourney.java").read_text(encoding="utf-8-sig")
    capabilities = {}
    for cap, holder in re.findall(
        r"event\.registerBlockEntity\(\s*(Stargate\.STARGATE_CAPABILITY_BLOCK|"
        r"DHDControlledStargate\.DHD_CONTROLLED_STARGATE_CAPABILITY_BLOCK),\s*BlockEntityInit\.(\w+)\.get\(\),"
        r"\s*\(blockEntity,\s*direction\)\s*->\s*blockEntity\.getStargate\(\)\s*\)", registrations
    ):
        capabilities.setdefault(cap, set()).add(holder)
    for cap, holders in capabilities.items():
        declared = re.findall(r"event\.registerBlockEntity\(\s*" + re.escape(cap) + r"\s*,", registrations)
        if len(declared) != len(holders):
            raise ValueError(f"Unsupported or duplicate Java registration for {cap}")
    network = capabilities.get("Stargate.STARGATE_CAPABILITY_BLOCK", set())
    controller = capabilities.get("DHDControlledStargate.DHD_CONTROLLED_STARGATE_CAPABILITY_BLOCK", set())
    if not network or controller - network:
        raise ValueError("Unsupported gate capability registration")
    entity_blocks = {holder: (entity, block) for holder, entity, block in re.findall(
        r"(\w+)\s*=\s*BLOCK_ENTITIES\.register\(\s*\"[^\"]+\",\s*\(\)\s*->\s*"
        r"BlockEntityType\.Builder\.of\(\s*(\w+)::new,\s*BlockInit\.(\w+)\.get\(\)", read("init/BlockEntityInit.java")
    )}
    blocks = entries(r'(\w+)\s*=\s*registerStargateBlock\(\s*"([^"]+)"', read("init/BlockInit.java"))
    gate_types = {holder: (type_id, gen, implementation) for holder, type_id, gen, implementation in re.findall(
        r'(\w+)\s*=\s*STARGATE_TYPES\.register\(\s*"([^"]+)",\s*\(\)\s*->\s*'
        r'new StargateType<>\(StargateInfo\.Gen\.(\w+),\s*(\w+)::new', read("init/StargateInit.java")
    )}
    generation = re.search(r'enum Gen\s*\{([^;]+);', read("sgjourney/StargateInfo.java"))
    if not generation:
        raise ValueError("Missing original gate generation enum")
    ordinals = {name: n for n, name in enumerate(re.findall(r'(\w+)\s*\(\s*\d+\s*\)', generation[1]))}
    result = {}
    for holder in sorted(network):
        entity, block = entity_blocks[holder]
        source = read(f"block_entities/stargate/{entity}.java")
        constructor = re.search(r'super\(\s*BlockEntityInit\.' + holder + r'\.get\(\),\s*StargateInit\.(\w+)\.get\(\),'
                                r'\s*StargateJourney\.sgjourneyLocation\("[^"]+"\),\s*pos,\s*state,\s*TOTAL_SYMBOLS,\s*(-?\d+)\s*[,)]', source)
        symbols = re.search(r'\bTOTAL_SYMBOLS\s*=\s*(\d+)\s*;', source)
        if not constructor or not symbols:
            raise ValueError(f"Unsupported original gate constructor in {entity}")
        type_id, gen, implementation = gate_types[constructor[1]]
        profile = dict(network=int(constructor[2]), symbols=int(symbols[1]),
                       generation=ordinals[gen], dhd=holder in controller)
        if saved_types:
            profile.update(saved_type=f"{namespace}:{type_id}", saved_implementation=implementation)
        result[f"{namespace}:{blocks[block]}"] = profile
    return result
