"""Lower declarative appendHoverText methods from the registered item classes."""
import json
import re

from stage_assets import stage_translations
from stage_crystal_programming import tooltip_style
from stage_dhd_crystals import registered_items
from stage_mesh import body, expression, source


CLASS = re.compile(r"\bclass\s+(\w+)\s+extends\s+([\w.]+)[^{]*\{")
METHOD = re.compile(r"\bvoid\s+appendHoverText\s*\([^{};]*?List\s*<\s*Component\s*>\s+(\w+)[^{};]*\)\s*\{")
CONSTANT = re.compile(r"\bstatic\s+final\s+int\s+(\w+)\s*=\s*([^;]+);")
TIMER_COLORS = {"DARK_PURPLE": "0xaa00aaff"}


def classes(code, prefix="", result=None):
    if result is None:
        result = {}
    start = 0
    while found := CLASS.search(code, start):
        contents, start = body(code, found.end() - 1)
        name = prefix + found[1]
        classes(contents, name + ".", result)
        # Remove nested classes before looking for this class's own override.
        own = contents
        while child := CLASS.search(own):
            _, end = body(own, child.end() - 1)
            own = own[:child.start()] + own[end:]
        method = METHOD.search(own)
        result[name] = (found[2], (method[1], body(own, method.end() - 1)[0]) if method else None,
                        CONSTANT.findall(own))
    return result


def resolve(name, types, seen=()):
    if name == "Item":
        return []
    if name not in types or name in seen:
        raise ValueError("external or unsupported superclass " + name)
    parent, override, _ = types[name]
    if override is None:
        return resolve(parent, types, (*seen, name))
    var, contents = override
    rows = []
    for statement in contents.split(";"):
        statement = statement.strip()
        if not statement:
            continue
        if re.fullmatch(r"super\.appendHoverText\([\w,\s]+\)", statement):
            rows.extend(resolve(parent, types, (*seen, name)))
            continue
        call = re.fullmatch(re.escape(var) + r'\.add\(ComponentHelper\.(description|usage)\("([^"]+)"\)\)', statement)
        if call:
            rows.append(call.groups())
            continue
        timer = re.fullmatch(re.escape(var) + r'\.add\(ComponentHelper\.tickTimer\("([^"]+)",\s*'
                             r'([^,]+),\s*ChatFormatting\.(\w+)\)\)', statement)
        if timer and timer[3] in TIMER_COLORS:
            constants = {}
            nesting = name.split(".")
            for depth in range(1, len(nesting) + 1):
                for field, definition in types[".".join(nesting[:depth])][2]:
                    try:
                        constants[field] = expression(definition, constants)
                    except (KeyError, ValueError, SyntaxError):
                        continue
            try:
                ticks = expression(timer[2], constants)
            except (KeyError, ValueError, SyntaxError) as error:
                raise ValueError("requires a specialized tooltip timer adapter") from error
            if type(ticks) is int and -(2**31) <= ticks < 2**31:
                rows.append(("timer", timer[1], ticks, timer[3]))
                continue
        raise ValueError("requires a specialized tooltip adapter")
    return rows


def stage(java, assets, output):
    types = {}
    for path in sorted((java / "common/items").rglob("*.java")):
        classes(source(path), result=types)
    registered = registered_items(java)
    helper = source(java / "common/misc/ComponentHelper.java")
    lines = ["pub type Hint = (&'static str, u32, bool, Option<(&'static str, i32)>);",
             "pub fn rows(id: &str) -> &'static [Hint] {", "    match id {"]
    converted, specialized, keys = {}, {}, set()
    for name, ids in sorted(registered.items()):
        if name not in types:
            continue
        try:
            rows = resolve(name, types)
        except ValueError as error:
            specialized[name] = str(error)
            continue
        if rows:
            converted[name] = sorted(ids)
            labels = []
            for method, key, *details in rows:
                if method == "timer":
                    timer = re.search(
                        r'tickTimer\(String name, int ticks, ChatFormatting formatting\)\s*\{\s*'
                        r'return Component\.translatable\(name\)\.append\("([^"]*)" \+ '
                        r'Conversion\.ticksToString\(ticks\)\)\.withStyle\(formatting\);\s*\}', helper,
                    )
                    if not timer:
                        raise ValueError("Unsupported Java timer tooltip text")
                    ticks, formatting = details
                    separator = json.dumps(timer[1], ensure_ascii=False)
                    labels.append(f"({json.dumps(key)}, {TIMER_COLORS[formatting]}, false, "
                                  f"Some(({separator}, {ticks})))")
                else:
                    color, italic = tooltip_style(helper, method)
                    labels.append(f"({json.dumps(key)}, {color}, {str(italic).lower()}, None)")
                keys.add(key)
            patterns = " | ".join(map(json.dumps, sorted(ids)))
            lines.append(f"        {patterns} => &[{', '.join(labels)}],")
    lines += ["        _ => &[],", "    }", "}"]
    from stage_gate_item_address import generate as gate_item_address
    address_rule, address_label = gate_item_address(java)
    lines.append(address_rule)
    keys.add(address_label)
    path = output / "src/item_hints_generated.rs"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    stage_translations(assets, output / "assets/sgjourney", keys)
    return {"items": converted, "specialized_classes": specialized}

