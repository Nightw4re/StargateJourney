"""Convert the original Goa'uld ring panel's default transport selection screen."""
import json
import re
from pathlib import Path
from shutil import copyfile

import stage_ring_panel_physical
import stage_ring_tooltips
import stage_ring_controls
import stage_ring_memory
from stage_ring_network import generate as generate_network_page
from stage_assets import stage_sounds, stage_translations, write_json


def capture(pattern, text):
    values = re.findall(pattern, text, re.S)
    if len(values) != 1:
        raise ValueError(f"Unrecognized ring panel source for {pattern}")
    return values[0]


def generate(stage, java, assets):
    def read(path):
        return (java / path).read_text(encoding="utf-8-sig")

    screen = read("client/screens/RingPanelScreen.java")
    menu = read("common/menu/RingPanelMenu.java")
    widget = read("client/widgets/RingPanelButton.java")
    button = read("common/misc/TransporterControllerButton.java")
    entity = read("common/block_entities/transporter_controller/GoauldRingPanelEntity.java")
    config = read("common/config/CommonTransporterConfig.java")
    pack = stage / "assets/sgjourney"
    origin = capture(r"addPlayerInventory\(inventory,\s*(\d+),\s*(\d+)\)", menu)
    positions = re.findall(r"new RingPanelButton\(x \+ (\d+), y \+ (\d+), button -> \{ menu\.pressButton\((\d+)\); buttonCloseScreen\(menu.getButtonAt\((\d+)\)\);", screen)
    count = int(capture(r"if\(transporterCache\.isPresent\(\)\)\s*\{[^{}]+?for\(int i = 0; i < (\d+); i\+\+\)", entity))
    if len(positions) != count or any(int(idx) != i or idx != same for i, (_, _, idx, same) in enumerate(positions)):
        raise ValueError("Ring panel button handlers and controller slots do not agree")
    width, height = capture(r'super\(StargateJourney.sgjourneyLocation\("[^"]+"\), x, y, (\d+), (\d+),', widget)
    texture, widgets = [capture(r'sgjourneyLocation\("textures/([^"]+\.png)"\)', source) for source in (screen, widget)]
    for image in (texture, widgets):
        out = pack / "textures" / image
        out.parent.mkdir(parents=True, exist_ok=True)
        copyfile(assets / "textures" / image, out)
    gauge = capture(r"this.renderEnergyVertical\(graphics, TEXTURE, x \+ (\d+), y \+ (\d+), (\d+), (\d+), (\d+), (\d+),", screen)
    cost = capture(r'buttonPressEnergyCost\(\)\s*\{\s*return CommonTransporterConfig\.(\w+)\.get\(\);', entity)
    def setting(key):
        return int(capture(r'\.defineInRange\("server\.' + re.escape(key) + r'", ([0-9_]+)L?,', config).replace("_", ""))
    controller = read("common/block_entities/transporter_controller/TransporterControllerEntity.java")
    block = read("common/blocks/transporter_controller/GoauldRingPanelBlock.java")
    if ("hasPermissions(player, false) ? new RingPanelMenu.Unprotected" not in block or
            "if(isProtected() && !player.hasPermissions(" not in controller or
            "addSlot(" in menu.split("class Protected",1)[1].split("class Unprotected",1)[0]):
        raise ValueError("Unsupported ring panel access or protected inventory")
    protected_tag = capture(r'String\s+PROTECTED\s*=\s*"([^"]+)"',read("common/block_entities/ProtectedBlockEntity.java"))
    panel_title = capture(r'getDisplayName\(\)\s*\{\s*return Component.translatable\("([^"]+)"\)',block)
    radius = int(capture(r'CONTROLLER_INFO_DISTANCE\s*=\s*(\d+);',controller))
    no_power_key, power_radius = capture(r'hasEnergy\(buttonPressEnergyCost\(\)\)\)\s*\{\s*sendMessageToNearbyPlayers\(Component.translatable\("([^"]+)"\).*?,\s*(\d+)\);',entity)
    busy_key = capture(r'boolean checkBusy\(\).*?sendMessageToNearbyPlayers\(Component.translatable\("([^"]+)"\)',entity)
    if not all(fragment in entity for fragment in ("new AABB(getBlockPos()).inflate(distance)", "getEntitiesOfClass(Player.class, localBox)", "displayClientMessage(message, true)")):
        raise ValueError("Unsupported ring panel feedback delivery")
    error_labels = [key for key in json.loads((assets / "lang/en_us.json").read_text(encoding="utf-8")) if key.startswith("message.sgjourney.transporter.error.")]
    stage_translations(assets,pack,[panel_title,no_power_key,busy_key,*error_labels])
    reserve = capture(r"return energyStorage.getTrueMaxEnergyStored\(\) \* (\d+) / (\d+);", controller)
    receive = capture(r"getMaxEnergyReceive\(\)\s*\{\s*return CommonTransporterConfig\.(\w+)\.get\(\);", entity)
    registration = read("StargateJourney.java")
    power_base = read("common/block_entities/tech/EnergyBlockEntity.java")
    capture(r"Capabilities\.EnergyStorage\.BLOCK,\s*BlockEntityInit\.GOAULD_RING_PANEL\.get\(\),\s*EnergyBlockEntity::getEnergyHandler", registration)
    capture(r"boolean isCorrectEnergySide\(Direction side\)\s*\{\s*return true;", power_base)
    capture(r"long getMaxEnergyExtract\(\)\s*\{\s*return 0;", entity)
    if any("isCorrectEnergySide(" in source for source in (entity, controller)):
        raise ValueError("The ring panel now overrides its inherited energy side rule")
    if not all(fragment in controller for fragment in (
        "transporter.energyStorage.getTrueEnergyStored() < getEnergyTarget()",
        "energyStorage.depleteEnergy(needed, false)",
        "transporter.energyStorage.receiveLongEnergy(energySent, false)",
    )):
        raise ValueError("Review changed Java ring panel energy output")
    enabled = capture(r'"server.disable_energy_requirements",\s*(true|false)', read("common/config/StargateJourneyConfig.java"))
    tip = capture(r'case NO_REACHABLE_TRANSPORTER -> setTooltip\(Component.translatable\("([^"]+)"\)', button)
    power_tip = capture(r'case NO_POWER -> setTooltip\(Component.translatable\("([^"]+)"\)', button)
    sound_field, volume, pitch = capture(r"level.playSound\(null, this.getBlockPos\(\), SoundInit\.(\w+).get\(\), SoundSource.BLOCKS, ([\d.]+)F, ([\d.]+)F\)", entity)
    sound = capture(r'\b' + sound_field + r'\s*=\s*registerSoundEvent\("([^"]+)"\)', read("common/init/SoundInit.java"))
    stage_sounds(assets, pack, [f"sgjourney:{sound}"])
    tooltip_groups = stage_ring_tooltips.extract(screen)
    stage_translations(assets, pack, [tip, power_tip, *(key for _, rows in tooltip_groups for key, _, _ in rows)])
    modes = dict(re.findall(r'^\s*(DEFAULT|MEMORY|MANUAL|NETWORK|MATERIALIZATION)\((\d+), ChatFormatting', button, re.M))
    frames = capture(r'if\(!this.active\)\s*return (\d+);\s*return isHovered \? (\d+) : (\d+);', read("client/widgets/SGJourneyButton.java"))
    hints = re.findall(r"this.itemHint\(graphics, TEXTURE, x \+ (\d+), y \+ (\d+), CROSS_HINT_OFFSET_X, HINT_OFFSET_Y\)", screen)
    cross = capture(r"CROSS_HINT_OFFSET_X\s*=\s*(\d+);", screen), capture(r"HINT_OFFSET_Y\s*=\s*(\d+);", screen)
    class_filter = capture(r"static ButtonState stateFromItem\(Item item\)\s*\{(.*?)return ButtonState.DEFAULT;", button)
    dispatch = re.findall(r"if\(item instanceof (\w+)\)\s*return ButtonState\.(\w+);", class_filter)
    if not dispatch or not hints:
        raise ValueError("Missing panel modes or protected equipment overlay")
    items = read("common/init/ItemInit.java")
    specialized = []
    for cls, mode in dispatch:
        specialized.extend((f"sgjourney:{name}", int(modes[mode])) for name in re.findall(
            r'ITEMS\.register\("([\w/]+)",\s*\(\)\s*->\s*new '+re.escape(cls)+r'(?:\.Advanced)?\(', items))
    if len(set(v for _, v in specialized)) != len(dispatch):
        raise ValueError("Ring panel could not resolve specialized crystals from ItemInit.java")
    physical = re.findall(r"new SlotItemHandler\((crystalHandler|energyItemHandler), (\d+), (\d+), (\d+)\)", menu)
    if [(h,int(i)) for h,i,_,_ in physical] != [("crystalHandler",i) for i in range(count)] + [("energyItemHandler",0)]:
        raise ValueError("Unsupported panel inventory handler ordering")
    permission = capture(r'"server.protected_transporter_controller_permissions",\s*(\d+),', read("common/config/CommonPermissionConfig.java"))
    fallback = {
        "energyTarget": capture(r"return this.energyTarget < 0 \? CommonTransporterConfig\.(\w+)\.get\(\) : this.energyTarget;", controller),
        "maxEnergyTransfer": capture(r"return this.maxEnergyTransfer < 0 \? CommonTransporterConfig\.(\w+)\.get\(\) : this.maxEnergyTransfer;", controller),
    }
    limits = []
    for field, source_method, increments in (("energyTarget","energyTargetIncrease","ENERGY_TARGETS"), ("maxEnergyTransfer","getMaxTransfer","TRANSFER_LIMITS")):
        left, low, right, high, sum_kind = capture(
            r"if\(crystalCache\.(energy|transfer)Crystals\(\)\.count\(false\) >= (\d+) \|\| crystalCache\.(energy|transfer)Crystals\(\)\.count\(true\) >= (\d+)\)\s*" +
            field + r" = -1;\s*else\s*crystalCache\.(energy|transfer)Crystals\(\)\.forEach\(slot -> "+field+
            r" \+= slot\.crystal\."+source_method+r"\(\)\);", entity)
        limits.append(f"if {left}[0] >= {low} || {right}[1] >= {high} {{ {setting(fallback[field])} }} else {{ " +
                      f"{sum_kind}[0].wrapping_mul({increments.lower()}[0]).wrapping_add({sum_kind}[1].wrapping_mul({increments.lower()}[1])) }}")
    hints_unprotected = re.findall(r"this.itemHint\(graphics, TEXTURE, x \+ (\d+), y \+ (\d+), (\w+_HINT_OFFSET_X), HINT_OFFSET_Y, (\d+)\)", screen)
    if len(hints_unprotected) != len(physical):
        raise ValueError("Unexpected original inventory hints")
    hints_uv = [(int(x),int(y),int(capture(key+r"\s*=\s*(\d+);",screen)),int(cross[1])) for x,y,key,_ in hints_unprotected]
    data_words = 2 + count * 8
    dims = (176, int(capture(r"this.imageHeight = (\d+);", screen)))
    btns = [[float(x), float(y), float(width), float(height)] for x, y, _, _ in positions]
    floats = lambda arg: json.dumps([float(x) for x in arg])
    code = [
        "// Generated from RingPanelScreen, RingPanelButton, RingPanelMenu and GoauldRingPanelEntity.",
        f'pub const COUNT: usize = {count};',
        f'pub const GUI: &str = "sgjourney:{Path(texture).with_suffix("").as_posix()}";',
        f'pub const WIDGETS: &str = "sgjourney:{Path(widgets).with_suffix("").as_posix()}";',
        f'pub const SIZE: [f32; 2] = {floats(dims)};',
        f'pub const INVENTORY: [f32; 2] = {floats(origin)};',
        f'pub const BUTTONS: [[f32; 4]; COUNT] = {json.dumps(btns)};',
        f'pub const GAUGE: [f32; 6] = {floats(gauge)};',
        f'pub const FRAMES: [f32; 3] = {floats(frames)};',
        f'pub const DEFAULT: i32 = {modes["DEFAULT"]};',
        f'pub const CROSS: [f32; 2] = {floats(cross)};',
        f'pub const SLOTS: [[f32; 2]; {len(physical)}] = {json.dumps([[float(x),float(y)] for _,_,x,y in physical])};',
        f'pub const SLOT_HINTS: &[[f32; 4]] = &{json.dumps([[float(a) for a in row] for row in hints_uv])};',
        f'pub const PROTECTED_TAG: &str = "{protected_tag}";',
        f'pub const TITLE: &str = "{panel_title}";',
        f'pub const FEEDBACK_RADIUS: f64 = {float(radius)};',
        f'pub const POWER_RADIUS: f64 = {float(power_radius)};',
        f'pub const POWER_MESSAGE: &str = "{no_power_key}";',
        f'pub const BUSY_MESSAGE: &str = "{busy_key}";',
        f'pub const PERMISSION: u8 = {permission};',
        "pub fn output_limits(energy: [i64; 2], transfer: [i64; 2], energy_targets:[i64;2], transfer_limits:[i64;2]) -> [i64; 2] {",
        "    [", *[f"        {expr}," for expr in limits], "    ]", "}",
        f'pub const HINTS: &[[f32; 2]] = &{json.dumps([[float(x),float(y)] for x,y in hints])};',
        f'pub const MODES: &[(&str, i32)] = &[{", ".join(f"({json.dumps(k)}, {v})" for k,v in specialized)}];',
        f'pub const EMPTY: &str = "{tip}";',
        f'pub const NO_POWER: &str = "{power_tip}";',
        f'pub const COST: i64 = {0 if enabled=="true" else setting(cost)};',
        f'pub const RESERVE: [i64; 2] = [{reserve[0]}, {reserve[1]}];',
        f'pub const RECEIVE: u32 = {setting(receive)};',
        f'pub const CAPACITY: i64 = {setting("goauld_ring_panel_energy_capacity")};',
        f'pub const SOUND: &str = "sgjourney:{sound}";',
        f'pub const VOLUME: f32 = {float(volume)};',
        f'pub const PITCH: f32 = {float(pitch)};',
    ]
    (stage / "src").mkdir(parents=True, exist_ok=True)
    (stage / "src/ring_tooltips_generated.rs").write_text(stage_ring_tooltips.emit(tooltip_groups), encoding="utf-8")
    (stage / "src/ring_panel_generated.rs").write_text("\n".join(code)+"\n",encoding="utf-8")
    write_json(stage / "data/sgjourney/horizon/menu/goauld_ring_panel.json", {"slots": len(physical), "data_slots": data_words})
    network_page = generate_network_page(stage, java, assets, count)
    memory_page = stage_ring_memory.generate(stage, entity, button, assets, count)
    controls = stage_ring_controls.generate(stage, java, assets, count, entity, button)
    physical = stage_ring_panel_physical.generate(stage, java, assets)
    return {"placement_and_harvest": physical, "control_pages": controls, "memory_page": memory_page, "network_page": network_page, "buttons": count, "button_rects": btns, "inventory_origin": [int(v) for v in origin],
            "size": list(dims), "background": texture, "press_sound": sound,
            "deferred": []}
