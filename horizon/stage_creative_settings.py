"""Read original NeoForge Common settings and import the client creative configuration."""
import argparse
import json
import re
from pathlib import Path

from stage_mesh import source


def number(literal):
    types = {"Integer.MAX_VALUE": 2**31-1, "Long.MAX_VALUE": 2**63-1}
    return types[literal] if literal in types else int(literal.rstrip("Ll").replace("_", ""))


class Settings:
    def __init__(self, common):
        self.common = common
        self.rows = {}

    def reference(self, owner, field):
        text = source(self.common/"config"/(owner+".java"))
        pattern = (rf'\b{re.escape(field)}\s*=\s*server\b[^;]*?\.define(InRange)?\('
                   r'"server\.([\w.-]+)",\s*([^,;)]+)(?:,\s*([^,;)]+),\s*([^,;)]+))?\s*\)')
        found = re.search(pattern,text)
        if not found:
            found=re.search(rf'\b{re.escape(field)}\s*=\s*new SGJourneyConfigValue\.(Int)Value\(server,\s*'
                r'"server\.([\w.-]+)",\s*([^,;)]+),\s*([^,;)]+),\s*([^,;)]+),',text)
        if found:
            kind, key, value, lower, upper = found.groups()
        else:
            wrapped = re.search(rf'\b{re.escape(field)}\s*=\s*new SGJourneyConfigValue.BooleanValue\(server,\s*'
                                r'"server\.([\w.-]+)",\s*(true|false),', text)
            if not wrapped:
                raise ValueError(f"Missing Common config registration {owner}.{field}")
            key, value = wrapped.groups()
            kind, lower, upper = None, None, None
        if not kind:
            if value not in ("true","false"):
                raise ValueError(f"Non-boolean creative option {key}")
            row = ("Bool", int(value=="true"), 0, 1)
        else:
            row = ("Number",number(value),number(lower),number(upper))
            if not row[2] <= row[1] <= row[3]:
                raise ValueError(f"Invalid Java default {owner}.{field}")
        if key in self.rows and self.rows[key] != row:
            raise ValueError(f"Conflicting creative config registrations for {key}")
        self.rows[key] = row
        return key

    def rust(self):
        return "const OPTIONS: &[OptionSpec] = &[\n" + "\n".join(
            f'    OptionSpec {{key:{json.dumps(key)}, boolean:{str(kind=="Bool").lower()}, '
            f'default:{default}, min:{lower}, max:{upper}}},'
            for key,(kind,default,lower,upper) in sorted(self.rows.items())) + "\n];"


def import_config(registered, original, destination):
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib
    with original.open("rb") as stream:
        values = tomllib.load(stream).get("server", {})
    rows = []
    for key, (kind, _, lower, upper) in sorted(registered.items()):
        if key not in values:
            continue
        value = values[key]
        if kind == "Bool":
            if type(value) != bool:
                raise ValueError(f"Expected a boolean at server.{key}")
            text = str(value).lower()
        else:
            if type(value) != int or not lower <= value <= upper:
                raise ValueError(f"Expected an integer between {lower} and {upper} at server.{key}")
            text = str(value)
        rows.append(f"{key}\t{text}\n")
    if not rows:
        raise ValueError("No supported Common settings in the NeoForge server table")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with destination.open("x",encoding="utf8",newline="\n") as result:
        result.writelines(rows)


if __name__ == "__main__":
    from stage_creative_tabs import stage
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-config",type=Path,required=True)
    parser.add_argument("--settings-output",type=Path,required=True)
    args=parser.parse_args()
    java=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"
    schema=stage(java,None)
    import_config(schema,args.import_config,args.settings_output)
