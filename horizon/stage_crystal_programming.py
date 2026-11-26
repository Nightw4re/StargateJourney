"""Lower the pocket computer's Java registry, frequency filter and save action to Rust."""

import json
import re
import unicodedata
from pathlib import Path

from stage_assets import stage_translations
from stage_mesh import body, source


def compact(text):
    return re.sub(r"\s+", "", text)


def require(text, java, location):
    if compact(java) not in compact(text):
        raise ValueError(f"Unrecognized Java crystal programming rule in {location}")


def capture(pattern, text, location):
    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"Unrecognized Java crystal programming rule in {location}")
    return match[1]


def extract(java):
    items = java / "common/items"
    computer = source(items / "CrystalComputerItem.java")
    main = source(java / "client/screens/crystal_computer/PocketCrystalComputerMainScreen.java")
    packet = source(java / "common/packets/ServerboundCrystalComputerUpdatePacket.java")
    modid = capture(r'\bString\s+MODID\s*=\s*"([^"]+)"', source(java / "StargateJourney.java"), "MODID")
    registry = source(java / "common/init/ItemInit.java")
    registrations = re.findall(
        r'\bDeferredItem<\w+>\s+\w+\s*=\s*ITEMS\.register\(\s*"([^"]+)"\s*,\s*\(\s*\)\s*->\s*new\s+([\w.]+)\(',
        registry,
    )
    computer_ids = [f"{modid}:{name}" for name, constructor in registrations if constructor == "CrystalComputerItem"]
    if len(computer_ids) != 1:
        raise ValueError("Expected a single registered Java pocket computer")

    cases = capture(r"case\s+([A-Z_,\s]+?)\s*->\s*true\s*;", computer, "isCorrectCrystalType")
    allowed = {key.strip() for key in cases.split(",")}
    crystal_types = {}
    for path in sorted((items / "crystals").glob("*Item.java")):
        code = source(path)
        rule = re.search(r"\bType\s+getType\(\)\s*\{\s*return CrystalCache\.Type\.(\w+)\s*;", code)
        if rule:
            crystal_types[path.stem] = rule[1]
            for child in re.findall(r"\bclass\s+(\w+)\s+extends\s+" + path.stem + r"\b", code):
                crystal_types[f"{path.stem}.{child}"] = rule[1]

    save_method = re.search(r"\bvoid\s+setFrequencyAndClose\(\)\s*\{", main)
    if not save_method:
        raise ValueError("Missing Java setFrequencyAndClose")
    save, _ = body(main, save_method.end() - 1)
    input_class = capture(r"if\s*\(\s*stack\.getItem\(\) instanceof (\w+)\s*\)", save, "setFrequencyAndClose")
    require(save, f"""if(stack.getItem() instanceof {input_class}) {{
        String value = editBox.getValue();
        if(value.isEmpty()) {input_class}.unsetFrequency(stack);
        else {input_class}.setFrequency(stack, Integer.parseInt(value));
        return true; }} return false;""", "setFrequencyAndClose")
    require(main, """editBox.setFilter(text -> { if(text.isEmpty()) return true;
        try { Integer.parseInt(text); return true; }
        catch (NumberFormatException e) { return false; } });""", "editBox filter")
    length = int(capture(r"editBox\.setMaxLength\((\d+)\)", main, "editBox length"))
    freq_class = source(items / "crystals" / f"{input_class}.java")
    require(freq_class, "stack.set(DataComponentInit.FREQUENCY, frequency);", "component writer")
    require(freq_class, "stack.remove(DataComponentInit.FREQUENCY);", "component removal")
    for code, stack, tag in ((packet, "stack", "crystalTag"), (computer, "heldItem", "tag")):
        require(code, f"""if({input_class}.containsFrequency({tag}))
            {input_class}.setFrequency({stack}, {tag}.getInt({input_class}.FREQUENCY));
            else if({tag}.contains({input_class}.FREQUENCY, Tag.TAG_BYTE))
            {input_class}.unsetFrequency({stack});""", "server save/remove")

    resolved = {crystal_types.get(constructor) for _, constructor in registrations}
    if allowed - resolved:
        raise ValueError(f"Missing Java crystal registrations for {sorted(allowed - resolved)}")
    # The DHD effect converter supplies the two range tiers consumed by both
    # networking and the hover text. Reject a new tier until both agree.
    known_tiers = {input_class, f"{input_class}.Advanced"}
    crystal_ids = {name for name, constructor in registrations if constructor in known_tiers}
    declared = set(re.findall(rf'DeferredItem<{input_class}>\s+\w+\s*=\s*ITEMS\.register\(\s*"([^"]+)"', registry))
    unfamiliar = (declared - crystal_ids) | {
        name for name, constructor in registrations
        if constructor.startswith(input_class + ".") and constructor not in known_tiers
    }
    if unfamiliar:
        raise ValueError(f"Unrecognized communication crystal range tier for {sorted(unfamiliar)}")
    writable = sorted(f"{modid}:{name}" for name, constructor in registrations
                      if constructor in crystal_types and constructor.split(".")[0] == input_class)
    holder = sorted(f"{modid}:{name}" for name, constructor in registrations
                    if crystal_types.get(constructor) in allowed)
    if not writable or not set(writable) <= set(holder):
        raise ValueError("Java frequency crystal registrations are missing from the pocket computer")
    packet_name = capture(r'Payload\.Type<>\(\s*StargateJourney\.sgjourneyLocation\("([^"]+)"\)',
                          packet, "serverbound packet registration")
    limits = {}
    for name in holder:
        path = re.escape(name.split(":", 1)[1])
        props = capture(rf'ITEMS\.register\(\s*"{path}"\s*,([^;]+);', registry, f"{name} registration")
        limits[name] = int(capture(r'\.stacksTo\(\s*(\d+)\s*\)', props, f"{name} stack limit"))
    swap = source(items / "IHolderItem.java")
    require(swap, "if(clickAction != ClickAction.SECONDARY) return false;", "stackedOnOther")
    require(swap, "if(clickAction == ClickAction.SECONDARY && slot.allowModification(player))", "otherStackedOnMe")
    require(swap, "itemHandler.insertItem(0, otherStack, false);", "swapHeldItem insertion")
    extraction = int(capture(r"extractItem\(\s*0,\s*(\d+),\s*false\)", swap, "swapHeldItem extraction"))
    return {"computer": computer_ids[0], "frequencyCrystals": writable, "holderCrystals": holder,
            "maxFrequencyInputLength": length, "holderStackLimits": limits, "holderExtractCount": extraction,
            "updatePacket": f"{modid}:{packet_name}", "generatedModule": "src/crystal_programming_generated.rs"}


# ChatFormatting colors are ARGB in Java. TooltipEvent uses packed RRGGBBAA.
TOOLTIP_COLORS = {"GRAY": "0xaaaaaaff", "DARK_GRAY": "0x555555ff", "WHITE": "0xffffffff"}


def tooltip_style(helper, method):
    definition = capture(rf"MutableComponent\s+{method}\(MutableComponent component\)\s*\{{([^}}]+)\}}",
                         helper, f"ComponentHelper.{method}")
    style = capture(r"return\s+component((?:\.withStyle\(ChatFormatting\.\w+\))+);", definition, method)
    formats = re.findall(r"ChatFormatting\.(\w+)", style)
    color = [fmt for fmt in formats if fmt != "ITALIC"]
    if len(color) != 1 or color[0] not in TOOLTIP_COLORS:
        raise ValueError(f"Unsupported Java {method} tooltip style: {style}")
    return TOOLTIP_COLORS[color[0]], "ITALIC" in formats


def extract_tooltip(java):
    crystal = source(java / "common/items/crystals/CommunicationCrystalItem.java")
    helper = source(java / "common/misc/ComponentHelper.java")
    hover = capture(r"void appendHoverText\([^)]*\)\s*\{([^}]+)\}", crystal, "communication crystal tooltip")
    text = re.sub(r"\s+", "", hover)
    # The separator contains an intentional space. Extract it before stripping whitespace.
    separator = capture(r'\.append\(\s*"([^"]*)"\s*\+\s*getFrequency\(stack\)', hover, "frequency suffix")
    label = r'Component\.translatable\("([^"]+)"\)'
    add = r"tooltipComponents\.add\("
    color = r"\.withStyle\(ChatFormatting\.(\w+)\)\);"
    patterns = (r"booleanhasFrequency=hasFrequency\(stack\);if\(!hasFrequency\)" + add + label + color
                + r"else" + add + label + r'\.append\("[^"]*"\+getFrequency\(stack\)\)' + color
                + add + r'Component\.translatable\("([^"]+)",!hasFrequency\?getRangeIncrease\(\):(-?\d+)\)\);')
    match = re.match(patterns, text)
    if not match:
        raise ValueError("Unsupported Java frequency/range tooltip branch")
    none, none_color, set_key, set_color, reach, programmed = match.groups()
    if none_color not in TOOLTIP_COLORS or set_color not in TOOLTIP_COLORS:
        raise ValueError("Unsupported frequency tooltip color")
    plain = text[match.end():]
    row = add + r'ComponentHelper\.(description|usage)\("([^"]+)"\)\);'
    if not re.fullmatch("(?:" + row + ")*", plain):
        raise ValueError("Unsupported Java crystal tooltip rows")
    rows = []
    for method, key in re.findall(row, plain):
        shade, italic = tooltip_style(helper, method)
        rows.append((key, shade, italic))
    keys = [none, set_key, reach, *(entry[0] for entry in rows)]
    code = [
        "// Generated from CommunicationCrystalItem.appendHoverText and ComponentHelper.",
        "fn append_tooltip(event: &mut TooltipEvent<'_>, frequency: Option<i32>, range: i32) {",
        "    if let Some(value) = frequency {",
        f"        let mut line = Text::translate({json.dumps(set_key)}, vec![]);",
        f"        line.children.push(Text::literal(format!(\"{{}}{{}}\", {json.dumps(separator)}, value)));",
        f"        event.lines.push((line, {TOOLTIP_COLORS[set_color]}));",
        "    } else {",
        f"        event.lines.push((Text::translate({json.dumps(none)}, vec![]), {TOOLTIP_COLORS[none_color]}));",
        "    }",
        f"    let increase = if frequency.is_none() {{ range }} else {{ {programmed} }};",
        f"    event.lines.push((Text::translate({json.dumps(reach)}, vec![Text::literal(increase.to_string())]), 0xffffffff));",
    ]
    for key, shade, italic in rows:
        if italic:
            code += [f"    let mut line = Text::translate({json.dumps(key)}, vec![]);",
                     "    line.style.italic = Some(true);", f"    event.lines.push((line, {shade}));"]
        else:
            code.append(f"    event.lines.push((Text::translate({json.dumps(key)}, vec![]), {shade}));")
    return keys, "\n".join([*code, "}", ""])


def stage(project_root, stage_dir):
    java = Path(project_root) / "src/main/java/net/povstalec/sgjourney"
    rules = extract(java)
    source_lines = [
        "// Generated from CrystalComputerItem, ItemInit and PocketCrystalComputerMainScreen.",
        f"pub const COMPUTER: &str = {json.dumps(rules['computer'])};",
        f"pub const MAX_INPUT_LENGTH: usize = {rules['maxFrequencyInputLength']};",
    ]
    source_lines.append(f"pub const UPDATE_PACKET: &str = {json.dumps(rules['updatePacket'])};")
    source_lines.append(f"pub const HOLDER_EXTRACT: u32 = {rules['holderExtractCount']};")
    source_lines += ["pub fn holder_limit(id: &str) -> u32 {", "    match id {"]
    for name, limit in sorted(rules["holderStackLimits"].items()):
        source_lines.append(f"        {json.dumps(name)} => {limit},")
    source_lines += ["        _ => 0,", "    }", "}"]
    for function, names, table in (("writable_crystal", rules["frequencyCrystals"], "WRITABLE_CRYSTALS"),
                                   ("holder_crystal", rules["holderCrystals"], "HOLDER_CRYSTALS")):
        source_lines += [f"pub const {table}: &[&str] = &{json.dumps(names)};",
                         f"pub fn {function}(id: &str) -> bool {{ {table}.contains(&id) }}"]

    # Java Integer.parseInt uses Character.digit(char, 10), so only decimal digits
    # representable by one UTF-16 code unit are valid (including Arabic-Indic digits).
    zeroes = [n for n in range(0x10000) if unicodedata.decimal(chr(n), -1) == 0]
    source_lines += [
        f"const DECIMAL_ZEROES: &[u32] = &{zeroes};",
        """pub fn parse_frequency(text: &str) -> Result<Option<i32>, ()> {
    if text.is_empty() {
        return Ok(None);
    }
    if text.encode_utf16().count() > MAX_INPUT_LENGTH {
        return Err(());
    }
    let negative = text.starts_with('-');
    let digits = text.strip_prefix('-').or_else(|| text.strip_prefix('+')).unwrap_or(text);
    if digits.is_empty() {
        return Err(());
    }
    let mut value = 0i32;
    for ch in digits.chars() {
        let code = ch as u32;
        let digit = DECIMAL_ZEROES.iter().find_map(|&zero| {
            code.checked_sub(zero).filter(|&offset| offset < 10)
        }).ok_or(())? as i32;
        value = value.checked_mul(10).and_then(|n| {
            if negative { n.checked_sub(digit) } else { n.checked_add(digit) }
        }).ok_or(())?;
    }
    Ok(Some(value))
}""",
    ]
    keys, tooltip = extract_tooltip(java)
    output = Path(stage_dir) / rules["generatedModule"]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(source_lines) + "\n", encoding="utf-8")
    tooltip_module = "src/crystal_tooltip_generated.rs"
    (Path(stage_dir) / tooltip_module).write_text(tooltip, encoding="utf-8")
    ns = rules["computer"].split(":", 1)[0]
    stage_translations(Path(project_root) / "src/main/resources/assets" / ns, Path(stage_dir) / "assets" / ns, keys)
    rules.update(tooltipModule=tooltip_module, tooltipTranslations=keys)
    return rules
