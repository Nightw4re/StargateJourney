"""Generate the Java saveToItem field allowlist for a recovered Milky Way gate."""
import json
import re

from stage_mesh import methods, source


def recovery_fields(java, concrete):
    common = java / "common"
    entities = common / "block_entities/stargate"
    names = [concrete]
    while names[-1] != "AbstractStargateEntity":
        text=source(entities/(names[-1]+".java"))
        parent=re.search(r"\bclass\s+\w+(?:<[^{}]*?>)?\s+extends\s+(\w+)",text)[1]
        if parent in names:
            raise ValueError(f"Cyclic Java gate class hierarchy in {concrete}")
        names.append(parent)
    classes=[source(entities/(name+".java")) for name in reversed(names)]
    filters = source(common / "sgjourney/info/AddressFilterInfo.java")
    symbol_map = source(common / "sgjourney/SymbolMap.java")
    constants = dict(re.findall(r'\bString\s+(\w+)\s*=\s*"([^"]+)"', "\n".join([
        source(java / "api/stargate/Stargate.java"), source(common / "sgjourney/info/IrisInfo.java"),
        source(common / "block_entities/ProtectedBlockEntity.java"), filters, symbol_map, *classes,
    ])))
    serializers = [method for text in classes for method in methods(text, "serializeStargateInfo", "CompoundTag")]
    serializers += [next(methods(filters, "serializeFilters")), next(methods(symbol_map, "saveToCompoundTag"))]
    if not re.search(r"BlockItem\.setBlockEntityData\(stack,\s*this\.getType\(\),\s*"
                     r"this\.serializeStargateInfo\(tag, registries\)\)", classes[0]):
        raise ValueError("Milky Way saveToItem no longer uses the original serialisation route")
    drop = next(methods(source(common / "blocks/stargate/AbstractStargateBlock.java"), "dropStargateItem"))
    if not all(token in drop for token in ("!stargate.isItemDropped()", "!player.isCreative()",
                                           "new ItemStack(asItem())", "stargate.saveToItem(",
                                           "setUnlimitedLifetime()")):
        raise ValueError("Original Stargate drop policy changed")
    fields = set()
    for text in serializers:
        fields.update(re.findall(r"\btag\.put\w*\(\s*(?:[\w.]+\.)?(\w+)\s*,", text))
        symbol_info = re.search(r"symbolInfo\(\)\.saveToCompoundTag\(tag,\s*(\w+),\s*(\w+)\)", text)
        if symbol_info:
            fields.update(symbol_info.groups())
    unknown = fields - constants.keys()
    if unknown:
        raise ValueError(f"Unresolved Milky Way recovery fields {sorted(unknown)}")
    return sorted({constants[field] for field in fields})


def generate(java, output):
    keys = recovery_fields(java, "MilkyWayStargateEntity")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("// Generated from Java's Stargate saveToItem serializers.\n"
                      f"pub const FIELDS: &[&str] = &{json.dumps(keys)};\n", encoding="utf-8")
    return keys
