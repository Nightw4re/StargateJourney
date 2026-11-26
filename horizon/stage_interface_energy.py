"""Read original Stargate interface energy profiles and routing from Java."""
import json
import re

from stage_gate_energy import captures, extract
from stage_mesh import source


def stage(java, package):
    common = java / "common"
    abstract = source(common / "block_entities/tech_interface/AbstractInterfaceEntity.java")
    energy = source(common / "block_entities/tech/EnergyBlockEntity.java")
    config = source(common / "config/CommonInterfaceConfig.java")
    zpm = source(common / "config/CommonZPMConfig.java")
    init = source(common / "init/BlockInit.java")
    block_entities = source(common / "init/BlockEntityInit.java")
    entry = source(java / "StargateJourney.java")
    namespace = extract(r'MODID\s*=\s*"([^"]+)"', entry, "mod ID")
    energy_key = extract(r'String ENERGY\s*=\s*"([^"]+)"', energy, "device energy")
    target_key = extract(r'String ENERGY_TARGET\s*=\s*"([^"]+)"', abstract, "interface target")
    target_config = extract(r"long energyTarget\s*=\s*CommonInterfaceConfig\.(\w+)\.get\(\)", abstract,
                            "interface default target")
    zpm_config = extract(r"boolean canReceiveZeroPointEnergy\(\)\s*\{\s*return CommonZPMConfig\.(\w+)\.get\(\);",
                         abstract, "interface ZPM option")
    zero_point = extract(rf'\.define\("server\.{zpm_config}",\s*(true|false)\)', zpm, zpm_config)
    for fragment in ("stargateBlock.getStargate(level, realPos, state)",
                     "getEnergyBlockEntity().energyStorage.getTrueEnergyStored() >= getEnergyTarget()",
                     "this.energyStorage.depleteEnergy(needed, true)",
                     "getEnergyBlockEntity().energyStorage.receiveLongEnergy(simulatedOutputAmount, true)",
                     "return side != getDirection();"):
        if fragment not in abstract:
            raise ValueError("Review Java interface energy dispatch: " + fragment)

    def setting(field):
        value = extract(rf'\.defineInRange\("server\.{field}",\s*([\d_]+)L,\s*1L,\s*Long.MAX_VALUE\)',
                        config, field)
        return int(value.replace("_", ""))

    def limit(body, method):
        return setting(extract(rf"long {method}\(\)\s*\{{\s*return CommonInterfaceConfig\.(\w+)\.get\(\);",
                               body, method))

    profiles = {}
    placement_types = {}
    registered = r"Capabilities.EnergyStorage.BLOCK,\s*BlockEntityInit\.(\w+_INTERFACE)\.get\(\),\s*EnergyBlockEntity::getEnergyHandler"
    for field in re.findall(registered, entry):
        block = extract(rf'\b{field}\s*=\s*\w+\("([^"]+)"', init, field)
        entity_id = extract(rf'\b{field}\s*=\s*BLOCK_ENTITIES.register\("([^"]+)"', block_entities, field)
        placement_types[f"{namespace}:{block}"] = f"{namespace}:{entity_id}"
        (klass,) = captures(
            rf'\b{field}\s*=\s*BLOCK_ENTITIES.register\("[^"]+",\s*\(\)\s*->\s*BlockEntityType.Builder.of\((\w+)::new',
            block_entities, field)
        body = source(common / "block_entities/tech_interface" / f"{klass}.java")
        if not re.search(r"long getMaxEnergyExtract\(\)\s*\{\s*return 0;", body):
            raise ValueError(f"Review Java interface external extraction: {klass}")
        profiles[f"{namespace}:{block}"] = (limit(body, "getEnergyCapacity"),
                                            limit(body, "getMaxEnergyReceive"),
                                            limit(body, "getMaxEnergyDeplete"))
    if not profiles:
        raise ValueError("No discoverable Java interfaces registered for energy")
    target = setting(target_config)
    rows = [f"    ({json.dumps(block)}, Profile {{ capacity: {cap}, receive: {receive}, forward: {forward} }}),"
            for block, (cap, receive, forward) in profiles.items()]
    from stage_interface_placement import bindings
    placement = bindings(common, namespace)
    placement += "const INTERFACE_ITEM_TYPES: &[(&str,&str)] = &[" + ",".join(
        f"({json.dumps(block)},{json.dumps(entity)})" for block, entity in placement_types.items()) + "];\n"
    (package / "src/interface_energy_generated.rs").write_text(
        "// Generated from the registered Java interfaces and their common configuration.\n"
        f"const ENERGY_KEY: &str = {json.dumps(energy_key)};\n"
        f"const TARGET_KEY: &str = {json.dumps(target_key)};\n"
        f"const DEFAULT_TARGET: i64 = {target};\n"
        f"const ZERO_POINT_INPUT: bool = {zero_point};\n"
        "const PROFILES: &[(&str, Profile)] = &[\n" + "\n".join(rows) + "\n];\n" + placement,
        encoding="utf-8",
    )
    from stage_interface_screen import stage as stage_ui
    variants=stage_ui(java,package)
    return {"menu_variants":variants,"profiles": profiles, "default_target": target, "zero_point_input": zero_point == "true",
            "deferred_runtime": {
                "peripheral": "The Java interface supplies optional CC:Tweaked method registration and event payloads. The pinned Horizon SDK has no CC:Tweaked Lua peripheral runtime.",
            }}
