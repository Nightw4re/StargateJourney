"""Check the finished pack's state definitions against Horizon's prepared templates."""
from collections import defaultdict

from stage_assets import read_json


def state_properties(row):
    return ((row[4] or {}).get("properties") or {}) if len(row) > 4 else {}


def check_block_templates(package, facts):
    rows, defaults = facts["states"], facts["defaults"]
    by_block = defaultdict(list)
    for row in rows:
        by_block[row[0]].append(state_properties(row))

    paths = sorted((package / "data").glob("*/horizon/block/**/*.json"))
    errors = []
    for path in paths:
        namespace, _, _, *name = path.relative_to(package / "data").with_suffix("").parts
        identifier = namespace + ":" + "/".join(name)
        definition = read_json(path)
        template = definition["template"]
        if template not in defaults:
            errors.append(f"{identifier}: template {template} has no prepared default state")
            continue

        inherited = state_properties(rows[defaults[template]])
        declared = definition.get("state_properties", {})
        for key in sorted(declared.keys() & inherited.keys()):
            errors.append(f"{identifier}: state property {key} is already on {template}")
        selected = {}
        for key, value in definition.get("default_state", {}).items():
            if key in declared:
                prop = declared[key]
                allowed = ("false", "true") if prop["type"] == "boolean" else prop["values"]
                if value not in allowed:
                    errors.append(f"{identifier}: default_state {key}={value} is not a declared value")
            else:
                selected[key] = value
        if selected and by_block[template].count({**inherited, **selected}) != 1:
            errors.append(f"{identifier}: inherited default_state {selected} does not match one state of {template}")
    if errors:
        raise ValueError("Horizon block state definitions rejected:\n" + "\n".join(errors))
    return len(paths)
