"""Import the Common setting behind the Java zero-point item's energy capability."""
import argparse
import re
from pathlib import Path

from stage_battery_settings import import_options
from stage_creative_settings import Settings, number
from stage_mesh import source


def schema(common, read=source):
    capability = read(common / "capabilities/ZeroPointEnergy.java")
    getter = re.search(r"super\(SyncedConfig\.(\w+)\.get\(\),\s*0,\s*maxExtract\)", capability)
    if not getter:
        raise ValueError("Review ZeroPointEnergy capacity source")
    synced = read(common / "config/SyncedConfig.java")
    binding = re.search(rf"\b{getter[1]}\s*=\s*SYNCED_VALUES\.create\((\w+)\.(\w+)\.get\(\)\)", synced)
    if not binding:
        raise ValueError("Review synced ZPM energy binding")
    owner, field = binding.groups()
    item = read(common / "items/ZeroPointModule.java")
    if f"stack.getOrDefault(DataComponentInit.ENERGY, {owner}.{field}.get())" not in item:
        raise ValueError("Review ZeroPointModule local energy fallback")
    config = read(common / "config" / (owner + ".java"))
    entry = re.search(rf'\b{field}\s*=\s*server\b[^;]*?\.defineInRange\("server\.([\w.-]+)",\s*([^,]+),\s*([^,]+),\s*([^)]+)\)', config)
    if not entry:
        raise ValueError("Review Common ZPM energy range")
    key, *numbers = entry.groups()
    default, low, high = map(number, numbers)
    if not 0 < low <= default <= high <= 2**63-1:
        raise ValueError("Unsupported ZPM energy range")
    options = Settings(common)
    options.rows[key] = ("Number", default, low, high)
    return options, {key: owner}


def convert(common, original, destination):
    options, owners = schema(common)
    import_options(common, original, destination, options, owners, "ZPM")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-config", type=Path, required=True)
    parser.add_argument("--settings-output", type=Path, required=True)
    args = parser.parse_args()
    convert(Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney/common",
            args.import_config, args.settings_output)
