"""Import the Common settings actually referenced by the registered battery's Java classes."""
import argparse
from pathlib import Path
import re

from stage_creative_settings import Settings
from stage_machine_harvest import method
from stage_mesh import source


def schemas(common):
    registry = source(common/"init/BlockInit.java")
    binding = re.search(r'registerEnergyBlock\("[^"]+",\s*\(\)\s*->\s*new BatteryBlock\.(\w+)\([^;]*?\(\)\s*->\s*CommonTechConfig\.(\w+)\.get\(\)', registry)
    if not binding:
        raise ValueError("Battery block item capacity registration changed")
    entity = source(common/"block_entities/tech/BatteryBlockEntity.java")
    large = entity.split("class "+binding[1]+" extends BatteryBlockEntity",1)[1].split("public static class",1)[0]
    energy = source(common/"block_entities/tech/EnergyBlockEntity.java")
    if "newSGJourneyEnergy(this.getEnergyCapacity(),this.getMaxEnergyReceive(),this.getMaxEnergyExtract())" not in method(energy,"createEnergyStorage"):
        raise ValueError("Review Java battery storage configuration lifecycle")
    result = Settings(common)
    owners = {}
    bound = {}
    for alias, body, getter in (("CAPACITY",large,"getEnergyCapacity"),("TRANSFER",large,"getMaxEnergyReceive"),
                                ("EXTRACT",large,"getMaxEnergyExtract"),("ZPM",energy,"canReceiveZeroPointEnergy")):
        ref = re.fullmatch(r"return(\w+)\.(\w+)\.get\(\);",method(body,getter))
        if not ref or (alias=="CAPACITY" and ref[2]!=binding[2]):
            raise ValueError(f"Changed Java battery config getter {getter}")
        key = result.reference(*ref.groups())
        bound[alias] = key
        owners[key] = ref[1]
    if bound.pop("EXTRACT") != bound["TRANSFER"]:
        raise ValueError("Java battery extraction limit no longer matches reception")
    if any(result.rows[bound[k]][0] != "Number" or result.rows[bound[k]][2] <= 0 or result.rows[bound[k]][3] > 2**63-1
           for k in ("CAPACITY","TRANSFER")) or result.rows[bound["ZPM"]][0] != "Bool":
        raise ValueError("Unsupported Java battery Common bounds or types")
    return result, bound, owners


def categories(common, owners):
    root = source(common/"config/StargateJourneyConfig.java")
    paths = {}
    stack = []
    for found in re.finditer(r'COMMON_BUILDER\.push\("([^"]+)"\)|COMMON_BUILDER\.(pop)\(\)|(\w+)\.init\(COMMON_BUILDER\)', root):
        pushed, popped, owner = found.groups()
        if pushed:
            stack.append(pushed)
        elif popped:
            stack.pop()
        elif owner in owners:
            if owner in paths:
                raise ValueError(f"Multiple Java Common configuration paths for {owner}")
            paths[owner] = tuple(stack) + ("server",)
    if set(paths)!=set(owners):
        raise ValueError("Missing Java Common battery configuration section")
    return paths


def generate(spec, bindings, destination):
    rows = spec.rust()
    for name, key in bindings.items():
        rows += f"\nconst {name}_INDEX:usize={sorted(spec.rows).index(key)};"
    destination.write_text(rows+"\n",encoding="utf8")


def convert(common, original, destination):
    schema, _, owners = schemas(common)
    import_options(common, original, destination, schema, owners, "battery")


def import_options(common, original, destination, schema, owners, label):
    try:
        import tomllib as toml
    except ImportError:
        import tomli as toml
    paths = categories(common, owners.values())
    with original.open("rb") as stream:
        document = toml.load(stream)
    output = []
    flat = document.get("server", {})
    if not isinstance(flat, dict):
        raise ValueError("Invalid Common server table")
    for key, (kind, _, low, high) in sorted(schema.rows.items()):
        nested = document
        for section in paths[owners[key]]:
            if not isinstance(nested,dict):
                raise ValueError(f"Invalid Common table for {key}")
            nested = nested.get(section,{})
        if not isinstance(nested,dict):
            raise ValueError(f"Invalid Common server section for {key}")
        if key in flat and key in nested:
            raise ValueError(f"Ambiguous duplicate {label} key {key}")
        if key not in flat and key not in nested:
            continue
        value = nested.get(key,flat.get(key))
        if kind == "Bool" and type(value) is bool:
            value = str(value).lower()
        elif kind != "Number" or type(value) is not int or not low<=value<=high:
            raise ValueError(f"Invalid {label} setting {key}")
        output.append(f"{key}\t{value}\n")
    if not output:
        raise ValueError(f"No supported {label} settings")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with destination.open("x",encoding="utf8",newline="\n") as file:
        file.writelines(output)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-config",type=Path,required=True)
    parser.add_argument("--settings-output",type=Path,required=True)
    args=parser.parse_args()
    common=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney/common"
    convert(common,args.import_config,args.settings_output)
