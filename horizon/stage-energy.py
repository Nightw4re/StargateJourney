"""Generate Java Power Cell and vial registrations and default energy settings."""

import argparse
import stage_vial_holders
import stage_personal_shield
import stage_zpm
import stage_gate_energy
import stage_dhd_loadout
import stage_interface_energy
import stage_ring_energy
import json
import re
from pathlib import Path

from conversion_inventory import without_comments
from stage_ring_creative import ring_creative


def read(path):
    text = path.read_text(encoding="utf-8-sig")
    return without_comments(text) if path.suffix == ".java" else text


def only(pattern, source, description):
    matches = re.findall(pattern, source)
    if len(matches) != 1:
        raise ValueError(f"expected one Java declaration for {description}, found {len(matches)}")
    return matches[0]


def staged_defaults(config):
    defaults = {
        field: int(value.replace("_", ""))
        for field, value in re.findall(
            r'\b(\w+)\s*=\s*server\s*\.comment\("[^"\r\n]*"\)\s*'
            r'\.defineInRange\("server\.\1",\s*([\d_]+)L?\s*,\s*1L?,\s*(?:Integer|Long)\.MAX_VALUE\);',
            config,
        )
    }
    return defaults


def generate(java, output):
    mod = read(java / "StargateJourney.java")
    namespace = only(r'\bMODID\s*=\s*"([a-z0-9_]+)"', mod, "mod ID")
    common = java / "common"
    defaults = staged_defaults(read(common / "config/CommonTechConfig.java"))
    energy_block = read(common / "block_entities/tech/EnergyBlockEntity.java")
    zero_point_key = only(
        r"boolean canReceiveZeroPointEnergy\(\)\s*\{\s*return CommonZPMConfig\.(\w+)\.get\(\);",
        energy_block, "technology zero-point-energy rule",
    )
    accepts_zero_point = only(
        rf'\.define\("server\.{re.escape(zero_point_key)}",\s*(true|false)\)',
        read(common / "config/CommonZPMConfig.java"), "technology zero-point-energy default",
    )
    items = read(common / "init/ItemInit.java")
    cell_item = only(r'ITEMS\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*new PowerCellItem\(', items, "Power Cell item")
    vial_item = only(r'ITEMS\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*new VialItem\(', items, "vial item")
    component_source = read(common / "init/DataComponentInit.java")
    components = {
        "energy": only(r'\bENERGY\s*=\s*register\("([a-z0-9_]+)",\s*builder\s*->\s*builder\.persistent\(Codec\.LONG\)\)', component_source, "stored energy component"),
        "fluid": only(r'\bFLUID\s*=\s*register\("([a-z0-9_]+)",\s*builder\s*->\s*builder\.persistent\(SimpleFluidContent\.CODEC\)\)', component_source, "stored fluid component"),
    }
    fluids = dict(re.findall(
        r'\b(\w+)\s*=\s*FLUIDS\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*new BaseFlowingFluid\.Source\(',
        read(common / "init/FluidInit.java"),
    ))
    cell = read(common / "items/PowerCellItem.java")
    energy = read(common / "capabilities/SGJourneyEnergy.java")
    prefixes = only(r"PREFIXES\s*=\s*\{\s*((?:'[A-Za-z]'\s*,?\s*)+)\}", energy, "energy prefixes")
    formatter = only(r"String energyToString\(long energy\)\s*\{([\s\S]+?)\n\t\}", energy, "energy formatter")
    for fragment in ('return "NaN";', 'return energy + " FE";',
                     "total >= 1000 && prefix < PREFIXES.length", "total /= 1000;",
                     "total *= 100;", "total = Math.floor(total);", "total /= 100;",
                     'PREFIXES[prefix] + "FE"'):
        if fragment not in formatter:
            raise ValueError("Review original energy display rule: " + fragment)
    units = "".join(re.findall(r"'([A-Za-z])'", prefixes))
    conversion = only(
        r"\bconvertLiquidNaquadahToEnergy\(long maxExtract, boolean simulate\)\s*\{([\s\S]+?)\n\s*@Override",
        cell,
        "Power Cell fluid-to-energy dispatch",
    )
    dispatch = only(
        r"if\(fluidStack\.getAmount\(\)\s*<=\s*0\)\s*return 0;([\s\S]*?)\}\s*return 0;\s*\}\s*$",
        conversion, "Power Cell fluid dispatch body",
    )
    branch = (
        r'if\(fluidStack\.getFluid\(\)\s*==\s*FluidInit\.(\w+)\.get\(\)\)\s*'
        r'return convertFluidToEnergy\(maxExtract,\s*CommonTechConfig\.(\w+)\.get\(\),\s*simulate\);'
    )
    # An upstream branch with a literal return or additional eligibility check
    # changes the conversion. Do not silently emit the preceding fuels alone.
    fuel = []
    end = 0
    for match in re.finditer(branch, dispatch):
        between = dispatch[end:match.start()].strip()
        if between and (not fuel or between != "else"):
            raise ValueError("Power Cell fluid-to-energy bindings changed")
        fuel.append(match.groups())
        end = match.end()
    if not fuel or dispatch[end:].strip():
        raise ValueError("Power Cell fluid-to-energy bindings changed")
    if len({fluid for fluid, _ in fuel}) != len(fuel):
        raise ValueError("duplicate Power Cell fuel")
    cell_settings = {
        "capacity": only(r"long getBufferCapacity\(ItemStack stack\)\s*\{\s*return SyncedConfig\.(\w+)\.get\(\);", cell, "Power Cell buffer capacity"),
        "max_transfer": only(r"long getEnergyTransfer\(ItemStack stack\)\s*\{\s*return CommonTechConfig\.(\w+)\.get\(\);", cell, "Power Cell transfer limit"),
    }
    vial = read(common / "items/VialItem.java")
    vial_filter = only(r"boolean isCorrectFluid\(FluidStack fluidStack\)\s*\{\s*return\s+([^;]+);", vial, "vial fuel filter")
    # Horizon uses the same predicate for both fluid-handler operations.
    # Revisit the adapter if upstream makes either entry point more selective.
    for method in ("isFluidValid", "canFillFluidType"):
        only(
            rf"boolean {method}\([^)]*\)\s*\{{\s*return isCorrectFluid\(fluidStack\);\s*\}}",
            vial, f"vial {method} forwarding to the fuel filter",
        )
    vial_fuels = []
    for condition in vial_filter.split("||"):
        fluid = only(
            r"^\s*fluidStack\.getFluid\(\)\s*==\s*FluidInit\.(\w+)\.get\(\)\s*$",
            condition,
            "vial fuel type",
        )
        vial_fuels.append(f"{namespace}:{fluids[fluid]}")
    only(
        r"new PowerCellItem\.FluidItemHandler\(stack, DataComponents\.CONTAINER\), ItemInit\.NAQUADAH_POWER_CELL",
        mod.split("Capabilities.FluidHandler.ITEM", 1)[0],
        "Power Cell item container",
    )
    only(
        r"boolean isItemValid\(int slot, ItemStack stack\)\s*\{\s*return stack\.isEmpty\(\)\s*\|\|\s*stack\.is\(ItemInit\.VIAL\.get\(\)\);",
        cell,
        "Power Cell vial slot filter",
    )
    single_item = read(common / "capabilities/SingleItemHandler.java")
    only(r"int getSlots\(\)\s*\{\s*return 1;", single_item, "Power Cell slot count")
    only(r"int getSlotLimit\(int slot\)\s*\{\s*return 1;", single_item, "Power Cell slot limit")
    variants = []
    tab = read(common / "init/TabInit.java")
    for owner, setup in re.findall(r"items\.accept\((VialItem|PowerCellItem)\.(\w+Setup)\(\)\);", tab):
        if owner == "PowerCellItem":
            only(
                rf"ItemStack {setup}\(\)\s*\{{[^}}]+itemHandler\.insertItem\(0, VialItem\.{setup}\(\), false\);",
                cell,
                f"Power Cell {setup} vial binding",
            )
        fluid = only(
            rf"ItemStack {setup}\(int amount\)\s*\{{\s*return FluidItem\.fluidSetup\(ItemInit\.VIAL\.get\(\), FluidInit\.(\w+)\.get\(\), amount\);",
            vial,
            f"vial {setup} fuel",
        )
        variants.append((owner == "PowerCellItem", f"{namespace}:{fluids[fluid]}"))
    vial_capacity = only(r"return SyncedConfig\.(\w+)\.get\(\);", vial, "vial capacity")
    synced = read(common / "config/SyncedConfig.java")
    for field in (cell_settings["capacity"], vial_capacity):
        only(rf"\b{field}\s*=\s*SYNCED_VALUES\.create\(CommonTechConfig\.{field}\.get\(\)\);", synced, field)

    typed_settings = {key: defaults[field] for key, field in cell_settings.items()}
    typed_settings["vial_capacity"] = defaults[vial_capacity]
    fuel_values = {f"{namespace}:{fluids[fluid]}": defaults[setting] for fluid, setting in fuel}
    if any(not 0 < value <= 2**63 - 1 for value in (*typed_settings.values(), *fuel_values.values())):
        raise ValueError("energy setting does not fit the positive Java long range")
    if typed_settings["vial_capacity"] > 2**31 - 1:
        raise ValueError("vial capacity does not fit the positive Java int range")
    identifiers = {
        "POWER_CELL_ITEM": f"{namespace}:{cell_item}",
        "VIAL_ITEM": f"{namespace}:{vial_item}",
        "ENERGY_COMPONENT": f"{namespace}:{components['energy']}",
        "FLUID_COMPONENT": f"{namespace}:{components['fluid']}",
    }
    settings = ", ".join(f"{key}: {value}" for key, value in typed_settings.items())
    fuel_rows = "\n".join(
        f"    FuelDefinition {{ id: {json.dumps(identifier)}, energy_per_unit: {fuel_values[identifier]}, config_key: {json.dumps(field)} }},"
        for fluid, field in fuel for identifier in (f"{namespace}:{fluids[fluid]}",)
    )
    variant_rows = ", ".join(f"({str(cell).lower()}, {json.dumps(fluid)})" for cell, fluid in variants)
    rust = (
        "// Generated from Java PowerCellItem, VialItem, item/fluids/components and configuration.\n"
        "use super::{FuelDefinition, PowerCellSettings};\n"
        + "".join(f"pub(super) const {key}: &str = {json.dumps(value)};\n" for key, value in identifiers.items())
        + f'pub(super) const ENERGY_PREFIXES: &[u8] = b"{units}";\n'
        + f"pub(super) const TECH_ACCEPTS_ZERO_POINT: bool = {accepts_zero_point};\n"
        + "".join(f"pub(super) const {key.upper()}_KEY: &str = {json.dumps(field)};\n"
                  for key, field in {**cell_settings, "vial_capacity": vial_capacity}.items())
        + f"pub(super) const DEFAULTS: PowerCellSettings = PowerCellSettings {{ {settings} }};\n"
        + f"pub(super) const FUELS: &[FuelDefinition] = &[\n{fuel_rows}\n];\n"
        + f"pub(super) const VIAL_FUELS: &[&str] = &{json.dumps(vial_fuels)};\n"
        + f"pub(super) const CREATIVE_FUEL_VARIANTS: &[(bool, &str)] = &[{variant_rows}];\n"
    )
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rust, encoding="utf-8")
    return {
        "power_cell_item": identifiers["POWER_CELL_ITEM"],
        "vial_item": identifiers["VIAL_ITEM"],
        "components": {key: f"{namespace}:{value}" for key, value in components.items()},
        "java_defaults": typed_settings,
        "tech_accepts_zero_point": accepts_zero_point == "true",
        "energy_per_fluid_unit": fuel_values,
        "vial_fluids": vial_fuels,
        "creative_variants": len(variants),
        "java_config_keys": configuration_keys(cell_settings, vial_capacity, fuel),
        "world_config": "Power cell and vial settings can be imported into power-cell-settings.tsv for each Horizon world.",
    }



def configuration_keys(cell_settings, vial_capacity, fuels):
    keys = {name: 2**63 - 1 for name in cell_settings.values()}
    keys.update({name: 2**63 - 1 for _, name in fuels})
    keys[vial_capacity] = 2**31 - 1
    return keys


def world_settings(document, keys):
    server = document.get("server", {})
    if not isinstance(server, dict):
        raise ValueError("Expected a NeoForge [server] configuration table")
    fields = {}
    for key, maximum in keys.items():
        if key not in server:
            continue
        value = server[key]
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"server.{key} must be an integer from 1 to {maximum}")
        fields[key] = value
    if not fields:
        raise ValueError("No supported Power Cell or Vial keys in the NeoForge configuration")
    return "sgjourney-power-cell-settings-v1\n" + "".join(
        f"{key}\t{value}\n" for key, value in sorted(fields.items())
    )


def import_world_settings(java, original, destination):
    try:
        import tomllib as toml
    except ModuleNotFoundError:
        import tomli as toml
    with original.open("rb") as source:
        document = toml.load(source)
    rules = generate(java, None)["java_config_keys"]
    contents = world_settings(document, rules)
    with destination.open("x", encoding="utf-8", newline="\n") as target:
        target.write(contents)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--import-config", type=Path, help="Original NeoForge sgjourney-common.toml")
    parser.add_argument("--settings-output", type=Path, help="New Horizon world settings file")
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--java", type=Path, default=root / "src/main/java/net/povstalec/sgjourney")
    args = parser.parse_args()
    if args.import_config or args.settings_output:
        if not (args.import_config and args.settings_output) or args.stage or args.report:
            parser.error("Use --import-config and --settings-output together, separately from staging.")
        import_world_settings(args.java, args.import_config, args.settings_output)
        return
    if not args.stage or not args.report:
        parser.error("Staging requires both --stage and --report.")
    report = json.loads(read(args.report)) if args.report.is_file() else {}
    energy = generate(args.java, args.stage / "src/energy_config_generated.rs")
    report["vial_holders"] = stage_vial_holders.stage(args.java, args.stage)
    report["personal_shield"] = stage_personal_shield.stage(args.java, args.stage)
    report["ring_creative_variants"] = ring_creative(args.java, args.stage, energy)
    report["power_cell"] = energy
    report["zero_point_modules"] = stage_zpm.stage(args.java, args.stage)
    report["gate_energy"] = stage_gate_energy.stage(args.java, args.stage)
    report["generated_dhd_inventory"] = stage_dhd_loadout.stage(args.java, args.stage)
    report["gate_interface_energy"] = stage_interface_energy.stage(args.java, args.stage)
    report["transport_ring_energy"] = stage_ring_energy.stage(args.java, args.stage)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Energy: staged original Power Cell and vial settings for {len(energy['energy_per_fluid_unit'])} fuels.")


if __name__ == "__main__":
    main()
