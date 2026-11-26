"""Generate item decoration rules for memory crystals and their holder."""
import json
import re

from stage_assets import stage_translations
from stage_crystal_programming import capture, require, tooltip_style
from stage_mesh import source


def extract(crystal, computer, helper):
    color = int(capture(r"int BAR_COLOR_RGB\s*=\s*(0x[0-9a-fA-F]+);", crystal, "memory bar color"), 16)
    require(crystal, "return MemoryDisplayRules.visible(getMemoryListSize(stack));", "crystal bar visibility")
    require(crystal, "return MemoryDisplayRules.width(getMemoryListSize(stack), getMemoryCapacity());", "crystal bar width")
    require(computer, "return MemoryDisplayRules.visible(MemoryCrystalItem.getMemoryListSize(getHeldItem(stack)));", "holder bar visibility")
    require(computer, "return MemoryDisplayRules.width(MemoryCrystalItem.getMemoryListSize(heldStack), memoryCrystal.getMemoryCapacity());", "holder bar width")
    require(computer, "return MemoryCrystalItem.BAR_COLOR_RGB;", "holder bar color")
    require(crystal, "return BAR_COLOR_RGB;", "crystal bar color")
    key = capture(r'Component\.translatable\("([^"]+)"\)\.append\(Component\.literal\(": " \+ list\.size\(\) \+ \'/\' \+ getMemoryCapacity\(\)\)\)\.withStyle\(ChatFormatting.BLUE\)', crystal, "memory capacity label")
    limit = int(capture(r"i < list\.size\(\) && i < (\d+);", crystal, "memory tooltip entry limit"))
    ellipsis = re.search(r'if\(list\.size\(\) > (\d+)\)\s*tooltipComponents\.add\(Component\.literal\("([^"]*)"\)\.withStyle\(ChatFormatting.BLUE\)\);', crystal)
    if not ellipsis:
        raise ValueError("Unsupported memory tooltip overflow line")
    require(crystal, 'Component.literal("[" + i + "] ").withStyle(ChatFormatting.BLUE).append(memoryTypeComponentAt(list, i))', "memory tooltip entry")
    rows = []
    for method, label in re.findall(r'tooltipComponents\.add\(ComponentHelper\.(description|usage)\("([^"]+)"\)\);', crystal):
        shade, italic = tooltip_style(helper, method)
        rows.append((label, shade, italic))
    return dict(color=color, capacity_key=key, limit=limit,
                overflow=int(ellipsis[1]), suffix=ellipsis[2], rows=rows)


def stage(project, directory):
    common = project / "src/main/java/net/povstalec/sgjourney/common"
    spec = extract(source(common / "items/crystals/MemoryCrystalItem.java"),
                   source(common / "items/CrystalComputerItem.java"), source(common / "misc/ComponentHelper.java"))
    lines = [f"const COLOR: u32 = {spec['color']};",
             f"const CAPACITY_LABEL: &str = {json.dumps(spec['capacity_key'])};",
             f"const VISIBLE_ENTRIES: usize = {spec['limit']};",
             f"const OVERFLOW_MARK: (usize, &str) = ({spec['overflow']}, {json.dumps(spec['suffix'])});",
             "const HINTS: &[(&str, u32, bool)] = &["]
    keys = [spec["capacity_key"]]
    for key, color, italic in spec["rows"]:
        keys.append(key)
        lines.append(f"    ({json.dumps(key)}, {color}, {str(italic).lower()}),")
    lines.append("];")
    computer = source(common / "items/CrystalComputerItem.java")
    holding = capture(r'itemComponent = Component.translatable\("([^"]+)"\)\.append\(Component.literal\(": "\)\);', computer, "holder tooltip")
    empty = capture(r'if\(heldItem.isEmpty\(\)\)\s*itemComponent.append\("([^"]*)"\);\s*else\s*itemComponent.append\(heldItem.getDisplayName\(\)\);', computer, "holder display name")
    keys.append(holding)
    lines.extend([f"const HOLDING: &str = {json.dumps(holding)};", f"const EMPTY: &str = {json.dumps(empty)};",
                  "const COMPUTER_HINTS: &[(&str, u32, bool)] = &["])
    helper = source(common / "misc/ComponentHelper.java")
    for method, key in re.findall(r'tooltipComponents\.add\(ComponentHelper\.(description|usage)\("([^"]+)"\)\);', computer):
        color, italic = tooltip_style(helper, method)
        keys.append(key)
        lines.append(f"    ({json.dumps(key)}, {color}, {str(italic).lower()}),")
    lines.extend(["];", "fn type_color(key: &str) -> Option<String> {", "    match key {"])
    registry = source(common / "sgjourney/memory_entry/MemoryEntry.java")
    registrations = re.findall(r'Type<[\w.]+>\s+\w+\s*=\s*register\(Component.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.(\w+)\)', registry)
    for key, color in registrations:
        lines.append(f"        {json.dumps(key)} => Some({json.dumps(color.lower())}.to_owned()),")
    lines.extend(["        _ => None,", "    }", "}"])
    module = directory / "src/memory_presentation_generated.rs"
    module.parent.mkdir(parents=True, exist_ok=True)
    module.write_text("\n".join(lines + [""]), encoding="utf-8")
    stage_translations(project / "src/main/resources/assets/sgjourney", directory / "assets/sgjourney", keys)
    return {
        "module": module.relative_to(directory).as_posix(),
        "tooltipKeys": keys,
        "java2rustSource": (common / "sgjourney/MemoryDisplayRules.java").relative_to(project).as_posix(),
        "java2rustModule": "memory_display_rules.rs",
    }

