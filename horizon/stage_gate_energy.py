"""Generate gate energy limits and capability registrations from the original Java."""
import json
import re

from stage_assets import stage_translations
from stage_gate_lightning import stage as stage_lightning
from stage_mesh import source


def captures(pattern, text, description):
    match = re.search(pattern, text)
    if match is None:
        raise ValueError(f"Unsupported Java gate energy declaration: {description}")
    return match.groups()


def extract(pattern, text, description):
    (value,) = captures(pattern, text, description)
    return value


def stage(java, package):
    common = java / "common"
    mod = source(java / "StargateJourney.java")
    blocks = source(common / "init/BlockInit.java")
    gate = source(common / "block_entities/stargate/AbstractStargateEntity.java")
    energy = source(common / "block_entities/tech/EnergyBlockEntity.java")
    config = source(common / "config/CommonStargateConfig.java")
    zpm = source(common / "config/CommonZPMConfig.java")
    namespace = extract(r'MODID\s*=\s*"([^"]+)"', mod, "mod ID")
    field = extract(r'String ENERGY\s*=\s*"([^"]+)"', gate, "gate energy key")
    if any(fragment not in gate for fragment in (
        "tag.putLong(ENERGY, this.energyStorage.getTrueEnergyStored())",
        "energyStorage.setEnergyNoUpdate(tag.getLong(ENERGY))",
    )):
        raise ValueError("Review Java gate energy persistence")
    if any(fragment not in mod for fragment in (
        "stargateBlock.getStargate(level, pos, state)",
        "return stargate.energyStorage;",
    )):
        raise ValueError("Review Java gate energy provider")
    if "return canReceiveZeroPointEnergy() ? receiveLongEnergy(maxReceive, simulate) : 0;" not in energy:
        raise ValueError("Review Java zero-point receiving branch")
    if extract(r"long getMaxEnergyExtract\(\)\s*\{\s*return (\d+)L?;", gate, "gate max extract") != "0":
        raise ValueError("Review Java gate energy extraction")

    def limit(method):
        field = extract(rf"long {method}\(\)\s*\{{\s*return CommonStargateConfig\.(\w+)\.get\(\);",
                        gate, method)
        return int(extract(rf'\.defineInRange\("server\.{field}",\s*([\d_]+)L,\s*0L,\s*Long.MAX_VALUE\)',
                           config, field).replace("_", ""))

    enabled_field = extract(
        r"boolean canReceiveZeroPointEnergy\(\)\s*\{\s*return CommonZPMConfig\.(\w+)\.get\(\);",
        gate, "gate zero-point switch")
    zero_point = extract(rf'\.define\("server\.{enabled_field}",\s*(true|false)\)', zpm, enabled_field)
    family_blocks = {}
    for field_name in re.findall(
        r"event\.registerBlock\(Capabilities\.EnergyStorage\.BLOCK,\s*StargateJourney::getStargateEnergy,"
        r"\s*BlockInit\.(\w+)\.get\(\)\);",
        mod,
    ):
        family, role = field_name.rsplit("_", 1)
        if role not in ("STARGATE", "RING"):
            raise ValueError(f"Review gate capability registration for {field_name}")
        block = extract(rf'\b{field_name}\s*=\s*(?:registerStargateBlock|BLOCKS\.register)\("([^"]+)"',
                        blocks, field_name)
        members = family_blocks.setdefault(family, {})
        if role in members:
            raise ValueError(f"Duplicate gate capability registration for {field_name}")
        members[role] = f"{namespace}:{block}"
    if not family_blocks or any(set(pair) != {"STARGATE", "RING"} for pair in family_blocks.values()):
        raise ValueError("Review Java gate base and ring energy registrations")

    capacity, max_receive = limit("getEnergyCapacity"), limit("getMaxEnergyReceive")
    rows = "\n".join(f'    ({json.dumps(pair["STARGATE"])}, {json.dumps(pair["RING"])}),'
                     for pair in family_blocks.values())
    settings = stage_connection_power(java, package, config)
    stable_field = extract(
        r"!energyStorage\.hasEnergy\(SyncedConfig\.(\w+)\.get\(\)\);", gate,
        "wormhole stability energy")
    synced = source(common / "config/SyncedConfig.java")
    if f"{stable_field} = SYNCED_VALUES.create(CommonStargateConfig.{stable_field}.get());" not in synced:
        raise ValueError("Review Java gate stability configuration forwarding")
    stability = int(extract(rf'\.defineInRange\("server\.{stable_field}",\s*([\d_]+)L,\s*0L,\s*Long.MAX_VALUE\)',
                            config, stable_field).replace("_", ""))
    stability_rust = f"Some({stability})" if settings["require_energy"] else "None"
    (package / "src/gate_energy_generated.rs").write_text(
        "// Generated from StargateJourney, BlockInit, AbstractStargateEntity and energy configuration.\n"
        f"const ENERGY_KEY: &str = {json.dumps(field)};\n"
        f"const CAPACITY: i64 = {capacity};\n"
        f"const MAX_RECEIVE: i64 = {max_receive};\n"
        f"const ACCEPT_ZERO_POINT: bool = {zero_point};\n"
        f"const WORMHOLE_STABILITY_ENERGY: Option<i64> = {stability_rust};\n"
        f"const FAMILIES: &[(&str, &str)] = &[\n{rows}\n];\n",
        encoding="utf-8",
    )
    return {"gate_buffers": len(family_blocks), "capacity": capacity, "max_receive": max_receive,
            "zero_point_energy": zero_point == "true", "connection_power_defaults": settings,
            "stable_wormhole_energy": stability, "lightning": stage_lightning(common, package)}


def stage_connection_power(java, package, config):
    # This output is independent of the ability to define the Horizon state adapter.
    common = java / "common"
    connection = source(common / "sgjourney/StargateConnection.java")
    stargate = source(common / "sgjourney/stargate/SGJourneyStargate.java")
    network = source(common / "data/StargateNetwork.java")
    if not all(fragment in network for fragment in (
        "dialingStargate.canExtract(connectionType.getEstablishingPowerCost())",
        "dialingStargate.extractEnergy(connectionType.getEstablishingPowerCost(), action.simulate())",
        "StargateInfo.Feedback.NOT_ENOUGH_POWER.withInfo(",
    )):
        raise ValueError("Review Java connection establishment power")
    if not all(fragment in connection for fragment in (
        "dialedStargate.canPowerFromOtherSide() && dialedStargate.canExtract(energyDraw)",
        "this.dialingStargate.canExtract(energyDraw)",
        "this.connectionType.getPowerDraw(requiresEnergyBypass(this.openTime))",
        "this.dialingStargate.requiresEnergyBypass(openTime)",
        "dialedStargate.requiresEnergyBypass(openTime)",
    )):
        raise ValueError("Review Java connection maintenance power")
    defaults = {}
    for field in ("enable_energy_bypass", "can_draw_power_from_both_ends"):
        defaults[field] = extract(rf'\.define\("server\.{field}",\s*(true|false)\)', config, field) == "true"
    if "return CommonStargateConfig.can_draw_power_from_both_ends.get();" not in stargate:
        raise ValueError("Review Java remote connection energy setting")

    general = source(common / "config/StargateJourneyConfig.java")
    disabled = extract(
        r'disable_energy_use\s*=\s*new SGJourneyConfigValue\.BooleanValue\(server,\s*'
        r'"server\.disable_energy_requirements",\s*(true|false),',
        general, "disable energy")
    defaults["require_energy"] = disabled == "false"
    prices = {}
    for family in ("system_wide", "interstellar", "intergalactic"):
        members = captures(
            rf'{family.upper()}\("{family}",\s*(\w+),\s*(\w+),\s*(\w+)\)',
            connection, f"{family} connection energy")
        values = []
        for member in members:
            field = extract(rf'long {member}\s*=\s*CommonStargateConfig\.(\w+)\.get\(\);',
                            connection, member)
            value = extract(rf'\.defineInRange\("server\.{field}",\s*([\d_]+)L,\s*0L?,\s*Long.MAX_VALUE\)',
                            config, field)
            values.append(int(value.replace("_", "")))
        prices[family] = dict(zip(("opening", "per_tick", "bypass_per_tick"), values))

    feedback = source(common / "sgjourney/StargateInfo.java")
    messages = {}
    for status in ("NOT_ENOUGH_POWER", "RAN_OUT_OF_POWER", "EXCEEDED_CONNECTION_TIME"):
        code, suffix = captures(rf'\b{status}\((-?\d+),\s*FeedbackType\.\w+,\s*"([^"]+)"\)',
                               feedback, status)
        messages[status] = (int(code), "message.sgjourney.stargate.error." + suffix)
    dhd = source(common / "block_entities/dhd/AbstractDHDEntity.java")
    denied = extract(r'Component.translatable\("([^"]*dhd[^"]*not_enough_energy[^"]*)"\)', dhd,
                     "DHD power feedback")
    stage_translations(java.parents[3] / "resources/assets/sgjourney", package / "assets/sgjourney",
                       [denied, *(key for _, key in messages.values())])
    (package / "src/connection_energy_generated.rs").write_text(
        "// Generated from StargateConnection, StargateInfo and Java configuration defaults.\n"
        + "".join(f"pub(super) const {field.upper()}: bool = {str(flag).lower()};\n"
                  for field, flag in defaults.items())
        + "".join(f"pub(super) const {kind.upper()}: [i64; 3] = {list(price.values())};\n"
                  for kind, price in prices.items())
        + "".join(f"pub(super) const {status}: (i32, &str) = ({code}, {json.dumps(key)});\n"
                  for status, (code, key) in messages.items())
        + f"pub(super) const DHD_NO_ENERGY: &str = {json.dumps(denied)};\n",
        encoding="utf-8")
    return {**defaults, "prices": prices}
