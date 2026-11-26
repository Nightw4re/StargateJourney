"""Bind model selectors to their upstream block's inherited state defaults."""
from functools import lru_cache
from stage_mesh import body
import re

HORIZONTAL_FACING_TEMPLATE = "minecraft:white_glazed_terracotta"


@lru_cache(maxsize=8)
def class_files(root):
    return {path.stem:path for path in root.rglob("*.java")}


def class_sources(initializer, root):
    cls = re.search(r"\bnew\s+(\w+)(?:\.(\w+))?\s*\(",initializer)
    if not cls or root is None:
        return []
    name = cls[1]
    paths = class_files(root)
    sources = []
    nested = cls[2]
    seen = set()
    while name in paths and name not in seen:
        seen.add(name)
        source = re.sub(r"/\*.*?\*/|//[^\n]*","",paths[name].read_text(encoding="utf-8-sig"), flags=re.S)
        if nested:
            decl = re.search(r"\bclass\s+" + re.escape(nested) + r"\s+extends\s+" + re.escape(name) + r"\b[^{}]*\{",source)
            if not decl:
                return []
            sources.append(body(source,decl.end()-1)[0])
            nested = None
        sources.append(source)
        parent = re.search(r"\bclass\s+"+name+r"\b[^{}]*?\bextends\s+(\w+)",source)
        if not parent:
            break
        name = parent[1]
    return sources


def property_defaults(initializer, java_blocks, states):
    sources = class_sources(initializer,java_blocks)
    if not sources or not states or not states[0]:
        return None
    aliases = dict(re.findall(r'(\w+)\s*=\s*\w+Property\.create\("([^"]+)"', "\n".join(sources)))
    defaults = {}
    for source in reversed(sources):
        for statement in re.findall(r"registerDefaultState\(([^;]+)\);",source):
            for prop,value in re.findall(r"\.setValue\((\w+),\s*(?:[\w.]+\.)?(\w+)\)",statement):
                defaults[aliases.get(prop,prop.lower())] = value.lower()
    domains = {k:{row[k] for row in states} for k in states[0]}
    # EnumProperty's default in StateDefinition.any() is the first enum value.
    for key in domains.keys() - defaults.keys():
        expr = r'EnumProperty\.create\("'+re.escape(key)+r'",\s*(\w+)\.class\)'
        match = re.search(expr,"\n".join(sources))
        if not match:
            return None
        enum_file = next((java_blocks.parent / "blockstates").rglob(match[1]+".java"),None)
        if not enum_file:
            return None
        first = re.search(r'\benum\s+'+match[1]+r'[^{}]*\{\s*\w+\("([^"]+)"',enum_file.read_text(encoding="utf-8"))
        if not first:
            return None
        defaults[key] = first[1]
    if any(defaults[k] not in values for k,values in domains.items()):
        return None
    horizontal = {"north","east","south","west"}
    placed = "".join("".join(sources).split())
    horizontal_placement = ("getHorizontalDirection().getOpposite()" in placed and domains.get("facing") == horizontal)
    template = HORIZONTAL_FACING_TEMPLATE if horizontal_placement else "minecraft:stone"
    properties = {}
    for key,value in defaults.items():
        if key == "facing" and horizontal_placement:
            continue
        values = domains.get(key)
        if values == {"true","false"} or (values is None and value in ("true","false")):
            properties[key] = {"type":"boolean"}
        elif values:
            properties[key] = {"type":"enum","values":sorted(values)}
        else:
            return None
    return template,domains,{"state_properties":properties,"default_state":defaults}
