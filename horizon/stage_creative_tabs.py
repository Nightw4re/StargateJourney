"""Lower the creative tab registrations and stack factories from the upstream Java."""
import json
import re
from functools import cache

from stage_mesh import body, source
from stage_creative_settings import Settings


def one(pattern, text):
    found = re.search(pattern, text)
    if not found:
        raise ValueError(f"Unsupported Java creative registration ({pattern}): {text[:180]}")
    return found[1]


def registrations(text):
    return {key: "sgjourney:" + value for key, value in re.findall(
        r'\b(\w+)\s*=\s*(?:\w+\.)?register\w*\(\s*"([^"]+)"', text)}


def calls(text, prefix):
    """Read balanced Java argument lists, including chained lambdas."""
    for match in re.finditer(re.escape(prefix) + r'\s*\(', text):
        depth = 1
        for index in range(match.end(), len(text)):
            if text[index] == '(':
                depth += 1
            elif text[index] == ')':
                depth -= 1
                if depth == 0:
                    yield match.start(), text[match.end():index].strip()
                    break
        else:
            raise ValueError(f"Unbalanced {prefix}")


def rust_tag(value):
    if isinstance(value, dict):
        entries = ", ".join(f"({json.dumps(k)}.into(), {rust_tag(v)})" for k, v in value.items())
        return f"Tag::Compound(Compound::from([{entries}]))"
    if isinstance(value, list):
        return "Tag::List(vec![" + ", ".join(map(rust_tag, value)) + "])"
    if isinstance(value, str):
        return f"Tag::String({json.dumps(value)}.into())"
    kind, number = value
    if kind == "ConfiguredLong":
        return f"Tag::Long(settings.value({json.dumps(number)}))"
    return f"Tag::{kind}({int(number)})"


def stage(java, package):
    common = java / "common"
    settings = Settings(common)
    paths = {p.stem: p for p in common.rglob("*.java")}

    @cache
    def code(name):
        return source(paths[name])

    @cache
    def registry(name):
        return registrations(code(name))

    def get(expr, kind):
        return registry(kind)[one(rf'\b{kind}\.(\w+)\.get\(\)', expr)]

    def string(field):
        owner, key = field.split(".")
        return one(rf'\b{key}\s*=\s*"([^"]+)"', code(owner))

    def factory(owner, method, result="ItemStack"):
        text = code(owner)
        match = re.search(rf"\b{re.escape(result)}\s+{method}\s*\([^()]*\)\s*\{{", text)
        if not match:
            raise ValueError(f"Missing original {owner}.{method}")
        return body(text, match.end()-1)[0]

    def be_entry(item, data):
        return f"Entry::Entity({json.dumps(item)}, {rust_tag(data)})"

    def dhd(owner, name):
        definition = factory(owner, name)
        item = get(definition, "BlockInit")
        data = {"id": one(r'putString\("id",\s*"([^"]+)"\)', definition)}
        if name == "generatedDHD":
            if not re.search(r'putByte\(\w+\.GENERATION_STEP,\s*StructureGenEntity.Step.SETUP.byteValue\(\)\)', definition):
                raise ValueError(f"Unsupported {owner}.{name}")
            data[step_key] = ("Byte", step_value)
            return be_entry(item, data)
        energy = re.search(r'putLong\((\w+\.\w+),\s*(\w+Config)\.(\w+)\.get\(\)\)', definition)
        if energy:
            data[string(energy[1])] = ("ConfiguredLong", settings.reference(energy[2],energy[3]))
        inventories = re.findall(
            r'(\w+)\.putInt\("([^"]+)",\s*(\d+)\);\s*\1\.put\("([^"]+)",\s*(\w+)\(registries\)\);\s*'
            r'blockEntityTag\.put\((\w+\.\w+),\s*\1\);', definition)
        for _, size_key, size, items_key, setup, field in inventories:
            inventory = factory(owner, setup, "ListTag")
            items = []
            for _, expr in calls(inventory, "InventoryUtil.addItem"):
                index = int(one(r'^registries,\s*(\d+),', expr))
                items.append({"id": get(expr, "ItemInit"), "count": ("Int", 1), slot_key: ("Int", index)})
            if len(items) != inventory.count(".add("):
                raise ValueError(f"Unsupported {owner}.{setup}")
            data[string(field)] = {size_key: ("Int", int(size)), items_key: items}
        if len(data) != definition.count("blockEntityTag.put"):
            raise ValueError(f"Unconverted block entity fields in {owner}.{name}")
        return be_entry(item, data)

    step_source = code("StructureGenEntity")
    step_key = string("StructureGenEntity.GENERATION_STEP")
    enum = one(r'enum Step\s*\{\s*([^;]+);', step_source)
    step_value = [part.strip() for part in enum.split(",")].index("SETUP")
    if "return (byte) ordinal();" not in step_source:
        raise ValueError("Unsupported StructureGenEntity.Step ordinal")
    slot_key = one(r'itemTag.putInt\("([^"]+)", slot\)', code("InventoryUtil"))
    tabs = code("TabInit")
    source_tabs = []
    constraints = []
    q = json.dumps
    guards = {"enable_classic_stargate_upgrades": "Upgrades", "enable_stargate_variants": "Variants"}
    bar = factory("EnergyCrystalItem","isBarVisible","boolean")
    bar_key = settings.reference("StargateJourneyConfig", one(r'!StargateJourneyConfig\.(\w+)\.get\(\)', bar))
    guard_keys = {}
    for field, kind in guards.items():
        guard_keys[kind] = settings.reference("CommonStargateConfig", field)

    def setting_read(text):
        match = re.search(r"\b(Common\w+Config)\.(\w+)\.get\(\)", text)
        if not match:
            raise ValueError("Unrecognized direct Common config read in creative factory")
        return settings.reference(*match.groups())

    vial_capacity = setting_read(one(r'ItemStack liquidNaquadahSetup\(\)\s*\{([^{}]+)\}',code("VialItem")))
    shield_capacity = setting_read(factory("PersonalShieldItem","getMaxCapacity","int"))

    def entry(expr):
        expr = expr.split(", CreativeModeTab.TabVisibility.PARENT_TAB_ONLY")[0]
        bare = re.fullmatch(r'(\w+Init)\.(\w+)\.get\(\)', expr)
        if bare:
            return f"Entry::Plain({q(get(expr,bare[1]))})"
        owner, name = re.match(r"(\w+)\.(\w+)\(", expr).groups()
        if owner.endswith("DHDBlock"):
            return dhd(owner, name)
        if name == "generationStep":
            item = get(expr, "BlockInit")
            data = {"id": get(expr, "BlockEntityInit"), step_key: ("Byte", step_value)}
            return be_entry(item, data)
        if name in ("localPointOfOrigin", "randomPointOfOrigin", "localSymbols", "localAddressSetup"):
            item = get(expr, "BlockInit")
            definition = factory(owner, name)
            match = re.search(r'\.put(Boolean|Byte)\(([\w.]+),\s*(true|false|type.byteValue\(\))\)', definition)
            kind, field, value = match.groups()
            if "." not in field:
                field = one(rf'\b{field} = ([\w.]+);', code(owner))
            if kind == "Boolean":
                number = int(value == "true")
            else:
                arg = one(r"Address.Type.(\w+)", expr)
                number = int(one(rf"\b{arg}\(\(byte\)\s*(\d+)", code("Address")))
            return be_entry(item, {"id": get(expr, "BlockEntityInit"), string(field): ("Byte", number)})
        if owner in ("VialItem", "PowerCellItem"):
            if owner == "PowerCellItem":
                name = one(r'VialItem\.(\w+)\(\)', factory(owner,name))
            vial = code("VialItem")
            fluid = one(rf'ItemStack {name}\(int amount\)\s*{{\s*return FluidItem\.fluidSetup\('
                       r'ItemInit\.\w+\.get\(\), FluidInit\.(\w+)\.get\(\), amount\);', vial)
            return f"Entry::Fuel({'true' if owner == 'PowerCellItem' else 'false'}, {q(registry('FluidInit')[fluid])})"
        if name in ("transportRingsItemSetup", "ringPanelItemSetup"):
            definition = factory(owner,name)
            field = one(r'putLong\((\w+\.\w+),',definition)
            capacity = setting_read(definition)
            return f"Entry::Ring({q(get(definition,'BlockInit'))}, {q(string(field))}, {q(capacity)})"
        if owner == "NaquadahFuelRodItem" and name == "fuelRodSetup":
            return f"Entry::Rod({q(setting_read(factory(owner,name)))})"
        if owner == "PersonalShieldItem" and name == "personalShieldSetup":
            return f"Entry::Shield({q(shield_capacity)})"
        if owner == "SyringeItem" and name == "addContents":
            key = one(r"Contents\.(\w+)", expr)
            return "Entry::Syringe(" + q(one(rf'\b{key}\("([^"]+)"', code(owner))) + ")"
        if owner == "StargateUpgradeItem" and name == "stargateType":
            return "Entry::Upgrade(" + q(get(expr,"BlockInit")) + ")"
        if owner == "StargateVariantItem" and name == "stargateVariant":
            return "Entry::VariantCatalog"
        raise ValueError(f"Unconverted TabInit stack factory: {expr}")

    for _, definition in calls(tabs, "CREATIVE_MODE_TABS.register"):
        if definition == "eventBus":
            continue
        name = one(r'^"(\w+)",', definition)
        title = one(r'\.title\(Component.translatable\("([^"]+)"\)', definition)
        icon_expr = one(r'\.icon\(\(\) -> new ItemStack\((\w+Init\.\w+\.get\(\))\)', definition)
        icon = get(icon_expr, icon_expr.split(".")[0])
        guards_found = []
        for match in re.finditer(r'if\s*\(([^{}]+?)\)\s*\{', definition):
            field = one(r'^CommonStargateConfig\.(\w+)\.get\(\)$',match[1])
            _, end = body(definition, match.end()-1)
            guards_found.append((match.end(), end-1, guards[field]))
        if definition.count("if(") + definition.count("if (") != len(guards_found):
            raise ValueError(f"Unsupported condition in {name}.displayItems")
        for relation, other in re.findall(r'\.withTabs(Before|After)\(ResourceLocation.fromNamespaceAndPath\(StargateJourney.MODID,\s*"([^"]+)"\)\)', definition):
            constraints.append({"tab":name, "relation":relation.lower(), "other":other})
        rows = []
        for pos, expr in calls(definition, "items.accept"):
            guard = next((key for start,end,key in guards_found if start <= pos < end), "Always")
            rows.append((guard, entry(expr)))
        source_tabs.append((name, title, icon, rows))

    hidden = [("Always", entry(expr)) for _, expr in calls(factory("TabInit","getHiddenItems","List<ItemStack>"),"hiddenItems.add")]
    if not re.search(r'event.getTabKey\(\) == CreativeModeTabs.OP_BLOCKS && event.hasPermissions\(\)',tabs):
        raise ValueError("Review original operator tab permission")
    if package is None:
        return settings.rows
    translations = java.parents[3]/"resources/assets/sgjourney/lang"
    for locale in sorted(translations.glob("*.json")):
        original = json.loads(locale.read_text(encoding="utf8"))
        labels = {title: original[title] for _, title, _, _ in source_tabs if title in original}
        if not labels:
            continue
        target = package/"assets/sgjourney/lang"/locale.name
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = json.loads(target.read_text(encoding="utf-8-sig")) if target.exists() else {}
        target.write_text(json.dumps({**existing, **labels},ensure_ascii=False), encoding="utf8")
    output = package/"data/sgjourney/horizon/creative_tab"
    output.mkdir(parents=True, exist_ok=True)
    for name, title, icon, _ in source_tabs:
        (output/(name+".json")).write_text(json.dumps({"title": title, "icon": icon, "items": []}), encoding="utf8")
    compiled = [settings.rust(), f"const ENERGY_BAR_KEY:&str={q(bar_key)};", f"const VIAL_KEY:&str={q(vial_capacity)};",
                f"const UPGRADE_KEY:&str={q(guard_keys['Upgrades'])};",
                f"const VARIANT_KEY:&str={q(guard_keys['Variants'])};",
                "fn rows(tab:&str, operator:bool, settings:&ClientSettings) -> Vec<(Guard,Entry)> { match tab {"]
    logical = [("sgjourney:"+name, rows) for name,_,_,rows in source_tabs] + [("minecraft:op_blocks", hidden)]
    for name, rows in logical:
        constraint = " if operator" if name == "minecraft:op_blocks" else ""
        compiled += [q(name) + constraint + " => vec!["]
        compiled += [f"    (Guard::{guard}, {value})," for guard,value in rows]
        compiled.append("],")
    compiled.append("_=>vec![], } }\n")
    compiled.append("fn contributes(tab:&str, operator:bool)->bool{match tab{")
    compiled.extend(f"{q(name)}=>true," for name,_ in logical[:-1])
    compiled.append(f'{q(logical[-1][0])}=>operator, _=>false, }} }}\n')
    (package/"src/creative_tabs_generated.rs").write_text("\n".join(compiled),encoding="utf8")
    return {"source_entries": {name:len(rows) for name, rows in logical},
            "original_tab_order_constraints": constraints,
            "sdk_gaps": ["Tab order constraints withTabsAfter/Before have no descriptor fields",
                         "Creative contributions are always included in search, including permitted parent-only stacks"],
            "sdk_evidence": {
                "order": "CreativeTabFile in horizon-mod-package/src/content.rs accepts title, icon and items. Plan::creative_tabs in horizon-client/src/mod_content.rs enumerates sorted content paths.",
                "search": "BuildCreativeModeTabContentsEvent.items carries stacks without a Java TabVisibility. Creative::rebuild appends contributed stacks to search, while tabs_to_build skips search itself (horizon-client/src/creative.rs)."},
            "client_common_settings": sorted(settings.rows)}
