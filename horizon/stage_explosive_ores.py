"""Resolve Java explosion-loot callbacks from registered ore block classes."""
import json
import re


def explosion_drop_rules(initializers, java_blocks):
    classes = {}
    for source in sorted(java_blocks.rglob("*.java")):
        body = re.sub(r"/\*.*?\*/|//[^\r\n]*", "", source.read_text(encoding="utf-8-sig"), flags=re.S)
        decl = re.search(r"\bclass\s+(\w+)\s+extends\s+(\w+)", body)
        if decl:
            if decl[1] in classes:
                raise ValueError(f"Ambiguous Java block class {decl[1]} at {source}")
            classes[decl[1]] = (decl[2], body)
    if "ExplosiveBlock" not in classes:
        raise ValueError("Missing registered ExplosiveBlock Java base class")
    rules = {}
    for identifier, initializer in sorted(initializers.items()):
        constructor = re.match(r"\s*\(\s*\)\s*->\s*new\s+(\w+)\s*\(", initializer)
        if not constructor:
            continue
        name = constructor[1]
        lineage = []
        while name in classes:
            lineage.append(name)
            name = classes[name][0]
        if "ExplosiveBlock" not in lineage:
            continue
        for owner in lineage:
            body = classes[owner][1]
            if not re.search(r"\bboolean\s+canDropFromExplosion\s*\(", body):
                continue
            value = re.search(r"\bboolean\s+canDropFromExplosion\s*\([^)]*\)\s*"
                              r"\{\s*return\s+(true|false)\s*;\s*\}", body)
            if not value:
                raise ValueError(f"Unsupported {owner}.canDropFromExplosion for {identifier}")
            rules[f"sgjourney:{identifier}"] = value[1] == "true"
            break
        else:
            raise ValueError(f"Missing inherited explosion loot rule for {identifier}")
    return rules


def stage_explosive_ores(stage, initializers, java_blocks, blocks):
    rules = explosion_drop_rules(initializers, java_blocks)
    staged = {name: value for name, value in rules.items() if name in blocks}
    source = ["// Generated from BlockInit constructors and their Java explosion callbacks.",
              "pub(super) const EXPLOSION_LOOT: &[(&str, bool)] = &["]
    source.extend(f"    ({json.dumps(name)}, {str(value).lower()})," for name, value in staged.items())
    (stage / "src/explosive_ores_generated.rs").write_text("\n".join([*source, "];", ""]), encoding="utf-8")
    from stage_ore_reactions import emit
    emit(stage,initializers,java_blocks,staged)
    return staged

