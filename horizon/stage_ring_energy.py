"""Read the transport ring sided capability and crystal overflow policy from Java."""
import json
import re

from stage_gate_energy import extract
from stage_mesh import source


def stage(java, package):
    common = java / "common"
    parent = source(common / "block_entities/transporter/AbstractTransportRingsEntity.java")
    tech = source(common / "block_entities/tech/EnergyBlockEntity.java")
    config = source(common / "config/CommonZPMConfig.java")
    registration = source(java / "StargateJourney.java")
    field = extract(r'String ENERGY\s*=\s*"([^"]+)"', tech, "transporter storage key")
    switch = extract(r"boolean canReceiveZeroPointEnergy\(\)\s*\{\s*return CommonZPMConfig\.(\w+)\.get\(\);",
                     tech, "transport ring ZPM permission")
    zpm = extract(rf'\.define\("server\.{switch}",\s*(true|false)\)', config, switch)
    required = [
        "side != getBlockState().getValue(AbstractTransportRingsBlock.FACING)",
        "getTotalEnergyStored()", "getTotalEnergyCapacity()",
        "energyStored += sgjourneyEnergy.getTrueEnergyStored()",
        "energyCapacity += sgjourneyEnergy.getTrueMaxEnergyStored()",
        "energyReceived += sgjourneyEnergy.receiveLongEnergy(maxReceive - energyReceived, simulate)",
        "sgjourneyEnergy.depleteEnergy(maxExtract - energyExtracted, simulate)",
    ]
    if not all(fragment in parent for fragment in required):
        raise ValueError("Review changed Java transport ring energy or crystal priority")
    if not re.search(r"long getMaxEnergyExtract\(\)\s*\{\s*return 0;", parent):
        raise ValueError("Review changed Java transport ring extraction")
    members = re.findall(r"Capabilities.EnergyStorage.BLOCK,\s*BlockEntityInit\.(\w+_TRANSPORT_RINGS)\.get\(\),"
                         r"\s*EnergyBlockEntity::getEnergyHandler", registration)
    if not members:
        raise ValueError("No Java transport ring energy registrations")
    blocks = source(common / "init/BlockInit.java")
    namespace = extract(r'MODID\s*=\s*"([^"]+)"', registration, "mod ID")
    identifiers = [namespace + ":" + extract(rf'\b{name}\s*=\s*\w+\("([^"]+)"', blocks, name)
                   for name in members]
    (package / "src/ring_energy_generated.rs").write_text(
        "// Generated from AbstractTransportRingsEntity and original capability registrations.\n"
        f"const ENERGY_KEY: &str = {json.dumps(field)};\n"
        f"const ACCEPT_ZERO_POINT: bool = {zpm};\n"
        f"const ENABLED: &[&str] = &{json.dumps(identifiers)};\n",
        encoding="utf-8",
    )
    return {"blocks": identifiers, "overflow_priority": ["buffer", "energy_crystals"], "zero_point": zpm == "true"}
