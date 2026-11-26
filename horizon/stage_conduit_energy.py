"""Derive the cable network capability table and transfer policies from the Java registry."""
import argparse
import json
import re
from pathlib import Path

from stage_mesh import source
from stage_machine_harvest import method
from stage_creative_settings import Settings, import_config


def required(pattern, text):
    match = re.search(pattern, text)
    if match is None:
        raise ValueError("Unsupported Java conduit source: " + pattern)
    return match[1]


def stage(common, package, cable_ids=None):
    settings = Settings(common)

    def cable_option(field, kind):
        key = settings.reference("CommonCableConfig", field)
        if settings.rows[key][0] != kind:
            raise ValueError(f"Expected a {kind} cable setting for {field}")
        return key
    source_blocks = source(common / "init/BlockInit.java")
    source_entities = source(common / "init/BlockEntityInit.java")
    api = source(common.parent / "StargateJourney.java")
    entity = source(common / "block_entities/tech/CableBlockEntity.java")
    networks = source(common / "data/ConduitNetworks.java")
    layout = source(common / "blocks/tech/CableBlock.java")

    bindings = []
    for eid, kind, block in re.findall(
            r'BLOCK_ENTITIES\.register\("([^"]+)",\s*\(\)\s*->\s*BlockEntityType\.Builder\.of\(CableBlockEntity\.(\w+)::new,\s*BlockInit\.(\w+)\.get\(\)',
            source_entities):
        field = required(r'(\w+)\s*=\s*BLOCK_ENTITIES\.register\("' + re.escape(eid) + '"', source_entities)
        if not re.search(r'Capabilities\.EnergyStorage\.BLOCK,\s*BlockEntityInit\.' + field + r'\.get\(\),\s*CableBlockEntity::getEnergyHandler', api):
            continue
        block_id = "sgjourney:" + required(r'\b' + block + r'\s*=\s*registerBlock\(\s*"([^"]+)"', source_blocks)
        cls = entity.split("class " + kind + " extends CableBlockEntity", 1)[1].split("public static class", 1)[0]
        rate, accepts = [cable_option(required(r"returnCommonCableConfig\.(\w+)\.get\(\);", method(cls, name)), kind)
                         for name, kind in (("maxTransfer", "Number"), ("canTransferZeroPointEnergy", "Bool"))]
        bindings.append((block_id, "sgjourney:" + eid, rate, accepts))
    if not bindings or (cable_ids is not None and set(cable_ids) != {row[0] for row in bindings}):
        raise ValueError("Cable model and energy registrations differ")
    rule = method(networks, "findConnectedCables")
    limit = cable_option(required(r'i<CommonCableConfig\.(\w+)\.get\(\)', rule), "Number")
    for fragment in ("visited.add(pos);","level.getBlockState(pos).getBlock()==cableBlock",
                     "for(Directiondirection:Direction.values())","if(!visited.contains(visitPos))queue.add(visitPos);"):
        if fragment not in rule:
            raise ValueError("Changed Java cable traversal: " + fragment)
    distribution = method(networks, "transferEnergy")
    if any(fragment not in distribution for fragment in ("totalOutputs+=cable.validOutputs();",
             "longamount=EnergyRules.conduitShare(toTransfer,totalOutputs);", "transferred+=cable.outputEnergy(direction,amount,simulate,zeroPointEnergy);")):
        raise ValueError("Changed Java cable output distribution")
    if "energy.receiveEnergy(Integer.MAX_VALUE,true)>0" not in method(entity, "validOutputs"):
        raise ValueError("Changed Java simulation of attached cable endpoints")
    if "returntransferEnergy(Math.min(maxTransfer(),maxReceive),simulate,true);" not in method(entity, "createEnergyStorage"):
        raise ValueError("Changed Java cable input limit")
    external = settings.reference("CommonZPMConfig", required(
        r'!CommonZPMConfig\.(\w+)\.get\(\)', method(entity, "outputEnergy")))
    if settings.rows[external][0] != "Bool":
        raise ValueError("Expected boolean ZPM external transfer setting")
    strike = cable_option(required(
        r'cable.transferEnergy\(CommonCableConfig\.(\w+)\.get\(\),false,false\)',
        method(layout, "neighborChanged")), "Number")
    if package is None:
        return settings.rows
    indexes = {key: index for index, key in enumerate(sorted(settings.rows))}
    rows = ",\n".join(
        f'    Spec{{block:{json.dumps(block)},entity:{json.dumps(entity)},limit:{indexes[rate]},zero_point:{indexes[zpm]}}}'
        for block, entity, rate, zpm in bindings)
    (package/"src/conduits_generated.rs").write_text(
        "// Generated from ConduitNetworks, CableBlockEntity and Forge FE registrations.\n"
        f"{settings.rust()}\nconst VISITS:usize={indexes[limit]};\nconst EXTERNAL_ZPM:usize={indexes[external]};\n"
        f"const LIGHTNING:usize={indexes[strike]};\nconst DEVICES:&[Spec]=&[\n{rows}\n];\n", encoding="utf-8")
    return {"cables": [block for block, *_ in bindings], "queue_visit_limit": settings.rows[limit][1],
            "lightning_energy": settings.rows[strike][1], "regular_and_zero_point": True,
            "common_settings": sorted(settings.rows)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-config", type=Path, required=True)
    parser.add_argument("--settings-output", type=Path, required=True)
    args = parser.parse_args()
    common = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"
    import_config(stage(common, None), args.import_config, args.settings_output)

