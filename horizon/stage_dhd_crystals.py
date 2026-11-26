"""Convert the original DHD crystal drawer for Horizon's block menu API."""

import json
import re

from PIL import Image

from stage_assets import stage_translations, write_json


def extract(pattern, source):
    result = re.search(pattern, source)
    if result is None:
        raise ValueError(f"Expected DHD crystal source matching {pattern}")
    return result


def registered_items(java):
    items = (java / "common/init/ItemInit.java").read_text(encoding="utf-8-sig")
    items = re.sub(r"/\*.*?\*/|//[^\r\n]*", "", items, flags=re.S)
    by_class = {}
    for identifier, item_type in re.findall(
        r'ITEMS\.register\("([a-z0-9_]+)",\s*\(\)\s*->\s*new ([\w.]+)\(', items
    ):
        by_class.setdefault(item_type, []).append(f"sgjourney:{identifier}")

    return by_class


def item_ids(java, by_class, holder):
    families = extract(r"new CrystalCache\.Generic9<>\(this, ([^)]+)\)", holder)[1]
    small = []
    for family in re.findall(r"CrystalCache\.Type\.(\w+)", families):
        name = family.title() + "CrystalItem"
        small.extend(by_class[name])
        small.extend(by_class.get(name + ".Advanced", ()))
    forwarding = by_class["CallForwardingDevice"]
    power = by_class["FusionCoreItem"] + by_class["NaquadahGeneratorCoreItem"]
    zpm = (java / "common/config/CommonZPMConfig.java").read_text(encoding="utf-8-sig")
    if extract(r'"server\.dhd_holds_zpm",\s*(true|false)', zpm)[1] == "true":
        power += by_class["ZeroPointModule"]
    return by_class["ControlCrystalItem.Large"] + forwarding, small + forwarding, power


def effect_slots(holder, slot_count):
    start, stop = map(int, extract(
        r"void fetchCrystals\(\)\s*\{\s*for\(int i = (\d+); i < (\d+); i\+\+\)"
        r"\s*\{\s*ItemStack stack = crystalHandler.getStackInSlot\(i\);", holder,
    ).groups())
    protocol = int(extract(
        r"void updateFromCrystals\(\)\s*\{\s*(?://[^\n]*\n\s*)?"
        r"advancedProtocolsActive = !crystalHandler.getStackInSlot\((\d+)\).isEmpty\(\);",
        holder,
    )[1])
    if not 0 <= start <= stop <= slot_count or not 0 <= protocol < slot_count:
        raise ValueError("Original DHD effect slot outside the registered crystal handler")
    return start, stop, protocol


def effect_constants(java, by_class, crystal_slots):
    holder = (java / "common/block_entities/dhd/CrystalDHDEntity.java").read_text(encoding="utf-8-sig")
    first, stop, protocol = effect_slots(holder, crystal_slots)
    config = (java / "common/config/CommonCrystalConfig.java").read_text(encoding="utf-8-sig")
    item_classes = java / "common/items/crystals"
    communication = (item_classes / "CommunicationCrystalItem.java").read_text(encoding="utf-8-sig")
    control = (item_classes / "ControlCrystalItem.java").read_text(encoding="utf-8-sig")
    components = (java / "common/init/DataComponentInit.java").read_text(encoding="utf-8-sig")
    frequency = extract(r'FREQUENCY\s*=\s*register\("([^"]+)"', components)[1]
    range_bonuses = [int(extract(rf"int {tier}_RANGE_INCREASE = (\d+);", communication)[1])
                     for tier in ("DEFAULT", "ADVANCED")]
    seconds = int(extract(r"int AUTOCLOSE_SECONDS = (\d+);", control)[1])
    ticks_per_second = int(extract(r"int AUTOCLOSE_TICKS = AUTOCLOSE_SECONDS \* (\d+);", control)[1])

    def tiers(class_name):
        return [by_class.get(class_name, []), by_class.get(class_name + ".Advanced", [])]

    def tier_lookup(function, class_name):
        code = [f"pub(super) fn {function}(id: &str) -> Option<usize> {{", "    match id {"]
        for index, names in enumerate(tiers(class_name)):
            if names:
                pattern = " | ".join(json.dumps(name) for name in sorted(names))
                code.append(f"        {pattern} => Some({index}),")
        return [*code, "        _ => None,", "    }", "}"]

    def defaults(key):
        return [int(extract(rf'\b{prefix}{key}\s*=\s*server\b[^;]*?\.defineInRange\("server\.[^"]+",\s*([\d_]+)L', config)[1].replace("_", ""))
                for prefix in ("", "advanced_")]

    return [
        f"pub(super) const CRYSTAL_SLOTS: u32 = {crystal_slots};",
        f"pub(super) const EFFECT_SLOTS: std::ops::Range<u32> = {first}..{stop};",
        f"pub(super) const PROTOCOL_SLOT: u32 = {protocol};",
        f'pub(super) const FREQUENCY_COMPONENT: &str = "sgjourney:{frequency}";',
        f"pub(super) const AUTOCLOSE_TICKS: i32 = {seconds * ticks_per_second};",
        *tier_lookup("communication_tier", "CommunicationCrystalItem"),
        f"pub(super) const COMMUNICATION_BONUSES: [i32; 2] = {range_bonuses};",
        *tier_lookup("energy_tier", "EnergyCrystalItem"),
        f"pub(super) const ENERGY_TARGETS: [i64; 2] = {defaults('energy_crystal_energy_target_increase')};",
        *tier_lookup("transfer_tier", "TransferCrystalItem"),
        f"pub(super) const TRANSFER_LIMITS: [i64; 2] = {defaults('transfer_crystal_max_transfer')};",
        *tier_lookup("control_tier", "ControlCrystalItem"),
    ]


def stage_crystals(java, assets, stage):
    menu = (java / "common/menu/dhd/DHDCrystalMenu.java").read_text(encoding="utf-8-sig")
    screen = (java / "client/screens/dhd/DHDCrystalScreen.java").read_text(encoding="utf-8-sig")
    slot_pattern = r"new SlotItemHandler\(this\.blockEntity\.(\w+),\s*(\d+),\s*(\d+),\s*(\d+)\)"
    slots = [(handler, int(slot), int(x), int(y)) for handler, slot, x, y in re.findall(slot_pattern, menu)]
    if [(handler, slot) for handler, slot, _, _ in slots] != (
        [("crystalHandler", i) for i in range(9)] + [("energyItemHandler", i) for i in range(2)]
    ):
        raise ValueError("DHD crystal slot structure changed")
    crystal_entity = (java / "common/block_entities/dhd/CrystalDHDEntity.java").read_text(encoding="utf-8-sig")
    dhd_entity = (java / "common/block_entities/dhd/AbstractDHDEntity.java").read_text(encoding="utf-8-sig")
    crystal_limit = int(extract(r"int getSlotLimit\(int slot\)\s*\{\s*return (\d+);", crystal_entity)[1])
    power_limit, fuel_limit = map(int, extract(
        r"int getSlotLimit\(int slot\)\s*\{\s*if\(slot == 0\)\s*return (\d+);\s*return (\d+);", dhd_entity
    ).groups())
    inventory_x, inventory_y = map(int, extract(r"addPlayerInventory\(inventory, (\d+), (\d+)\)", menu).groups())
    hotbar = extract(r"addPlayerHotbar\(inventory, (\d+), (\d+)\)", menu)
    if (int(hotbar[1]), int(hotbar[2])) != (inventory_x, inventory_y + 58):
        raise ValueError("DHD player slots no longer match the Horizon container layout")
    offsets = dict(re.findall(r"int (\w*HINT_OFFSET_[XY]) = (\d+);", screen))
    hint_pattern = r"this\.itemHint\(graphics, texture, x \+ (\d+), y \+ (\d+), (\w+), HINT_OFFSET_Y, (\d+)\)"
    hints = [(int(x), int(y), int(offsets[u]), int(offsets["HINT_OFFSET_Y"]), int(slot))
             for x, y, u, slot in re.findall(hint_pattern, screen)]
    if [slot for *_, slot in hints] != list(range(len(slots) - 1)):
        raise ValueError("Incomplete DHD crystal slot hints")
    effect_tooltips = re.findall(
        r'this\.crystalEffectTooltip\(graphics, (\d+), (\d+), mouseX, mouseY, Component\.translatable\("([^"]+)"',
        screen,
    )
    timer_group = re.search(r'this\.crystalEffectTooltip\(graphics,[^;]*?Component\.translatable\("([^"]+)"\)'
                           r'(?P<body>[^;]*?menu\.getStargateOpenTime\(\)[^;]+);', screen)
    timer_calls = re.findall(r'ComponentHelper\.tickTimer\("([^"]+)",\s*menu\.(\w+)\(\),\s*([\w.]+),', timer_group["body"]) if timer_group else []
    if [(getter, maximum) for _, getter, maximum in timer_calls] != [
        ("getStargateOpenTime", "SGJourneyStargate.MAX_OPEN_TIME"),
        ("getStargateTimeSinceLastTraveler", "ControlCrystalItem.AUTOCLOSE_TICKS"),
    ]:
        raise ValueError("Review DHDCrystalScreen advanced protocol timer sources")
    timer_labels = (timer_group[1], timer_calls[0][0], timer_calls[1][0])
    tooltip_width, tooltip_height = extract(r"this\.tooltip\(graphics, mouseX, mouseY, x, y, (\d+), (\d+), components\)", screen).groups()
    if len(effect_tooltips) != 4:
        raise ValueError("Incomplete DHD crystal effect tooltips")

    pack = stage / "assets/sgjourney"
    textures = {}
    for theme in ("classic", "milky_way", "pegasus", "andromeda", "universe"):
        path = extract(rf'"(textures/gui/dhd/{theme}/[^"]+_dhd_crystal_gui\.png)"', screen)[1]
        target = pack / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((assets / path).read_bytes())
        with Image.open(target) as image:
            if image.width < 176 or image.height < 182:
                raise ValueError(f"DHD crystal atlas is too small: {path}")
        textures[f"sgjourney:{theme}_dhd"] = "sgjourney:" + path.removeprefix("textures/").removesuffix(".png")

    by_class = registered_items(java)
    large, small, power = item_ids(java, by_class, crystal_entity)
    write_json(stage / "data/sgjourney/horizon/menu/dhd_crystals.json", {"slots": len(slots)})
    translations = re.findall(r'"((?:tooltip|info)\.sgjourney\.[^"]+)"', screen)
    stage_translations(assets, pack, translations)

    output = stage / "src/dhd_crystals_generated.rs"
    output.parent.mkdir(parents=True, exist_ok=True)
    constants = [
        "// Generated from DHDCrystalMenu.java, DHDCrystalScreen.java and the original item registrations.",
        f"pub(super) const INVENTORY_ORIGIN: [f32; 2] = [{inventory_x}.0, {inventory_y}.0];",
        f"pub(super) const SLOT_LIMITS: [u32; {len(slots)}] = {[crystal_limit] * 9 + [power_limit, fuel_limit]};",
    ]
    constants.append("pub(super) const DRAWERS: &[(&str, &str)] = &[")
    constants.extend(f"    ({json.dumps(block)}, {json.dumps(texture)})," for block, texture in textures.items())
    constants.append("];")
    constants.extend(effect_constants(java, by_class, sum(handler == "crystalHandler" for handler, *_ in slots)))
    for name, values in (("LARGE_ITEMS", large), ("SMALL_ITEMS", small), ("POWER_ITEMS", power)):
        constants.append(f"pub(super) const {name}: &[&str] = &{json.dumps(values)};")
    slot_rows = [f"    [{x}.0, {y}.0]," for _, _, x, y in slots]
    hint_rows = [f"    ({slot}, [{x}.0, {y}.0], [{u}.0, {v}.0])," for x, y, u, v, slot in hints]
    tooltip_rows = [f"    ({json.dumps(key)}, [{x}.0, {y}.0, {tooltip_width}.0, {tooltip_height}.0]),"
                    for x, y, key in effect_tooltips]
    output.write_text("\n".join(constants + [
        f"pub(super) const SLOTS: [[f32; 2]; {len(slots)}] = [", *slot_rows, "];",
        "pub(super) const HINTS: &[(usize, [f32; 2], [f32; 2])] = &[", *hint_rows, "];",
        "pub(super) const TIMER_LABELS:(&str,&str,&str)=(" + ",".join(map(json.dumps,timer_labels)) + ");",
        "pub(super) const EFFECT_TOOLTIPS: &[(&str, [f32; 4])] = &[", *tooltip_rows, "];",
    ]) + "\n", encoding="utf-8")
    print(f"DHD crystal drawer: {len(slots)} original slots and {len(textures)} textures.")
    first, stop, _ = effect_slots(crystal_entity, sum(handler == "crystalHandler" for handler, *_ in slots))
    return {"deferred_runtime": {
        "call_forwarding": (
            f"The original slots {first}..{stop} use the forwarding-device rule. The native adapter routes "
            "and persists ordered receivers. It can load an unreadable alternate using a chunk ticket or a "
            "connected player's temporary view. A dimension that cannot be streamed has no eligible alternate. "
            "Java HashMap insertion order is unavailable when resolved galaxy addresses share a bucket. "
            "A Java group can resume after all original gates authenticate the connection. "
            "Cross-dimension imports wait for readable gate chunks and local confirmation from each world. "
            "An opening connection also requires a resolvable reverse address and matching saved receiver prefixes."
        ),
    }}
