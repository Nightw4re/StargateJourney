"""Convert the Goa'uld controller's communication crystal page from Java."""
import re

from stage_assets import stage_translations
from stage_mesh import body


def extract(entity, button):
    def one(rx, data):
        values = re.findall(rx, data, re.S)
        if len(values) != 1:
            raise ValueError(f"Unrecognized ring network page: {rx}")
        return values[0]

    def method(data, name):
        m = re.search(r"\b" + name + r"\([^;{}]*\)\s*\{", data)
        if not m:
            raise ValueError(f"Missing ring panel method {name}")
        return body(data, m.end() - 1)[0]

    opening = method(entity, "communicationCrystalButton")
    selection = method(entity, "setButtonsForNetworkControl")
    one(r"findNearestTransportersInDimension\(serverLevel,\s*transporterCache\.get\(\)\.getBlockPos\(\),\s*maxDiscoveryDistance\(\),\s*transporter\s*->\s*!transporterCache\.get\(\)\.getID\(\)\.equals\(transporter\.getID\(\)\)\s*&&\s*transporter\.getNetworks\(\)\.contains\(network\)\s*\)", selection)
    width = int(one(r"for\(int i = 0; i < (\d+); i\+\+\).*?buttons\.set\(i, nextNetworkButton\(serverLevel\.getServer\(\), transporterIterator\.next\(\), i\)\)", selection))
    back = int(one(r"buttons\.set\((\d+), TransporterControllerButton\.returnButton\(this, \1\)\.setOnPress\(button -> button.parent.resetButtons\(\)\)\)", selection))
    tail = int(one(r"buttons\.set\((\d+), nextNetworkButton\(serverLevel\.getServer\(\), transporterIterator\.next\(\), \1\)\)", selection))
    one(r"setCloseScreen\(true\).*?startIDTransport\(button.transporterID\(\)\)", method(entity, "nextNetworkButton"))
    one(r"setBaseCommunicationCrystalPage\(index, CommunicationCrystalItem.getFrequency\(", opening)
    if len(set([*range(width), back, tail])) != width + 2:
        raise ValueError("Overlapping network page buttons")
    return {
        "slots": [*range(width), tail], "return_slot": back,
        "network_sprite": int(one(r"\bNETWORK\((\d+),", button)),
        "return_sprite": int(one(r"\bRETURN\((\d+),", button)),
        "unprogrammed": one(r'ButtonStatus.DISABLED\).setTooltip\(Component.translatable\("([^"]+)"\)\)', opening),
        "frequency": one(r'status\).setTooltip\(Component.translatable\("([^"]+)"\)', opening),
        "no_target": one(r'else\s+buttons\.set\(i,.*?Component.translatable\("([^"]+)", network\)', selection),
        "back": one(r'Component.translatable\("([^"]+)"\)', method(button, "returnButton")),
    }


def generate(stage, java, assets, count):
    panel = (java / "common/block_entities/transporter_controller/GoauldRingPanelEntity.java").read_text(encoding="utf8")
    buttons = (java / "common/misc/TransporterControllerButton.java").read_text(encoding="utf8")
    spec = extract(panel, buttons)
    crystal = (java / "common/items/crystals/CommunicationCrystalItem.java").read_text(encoding="utf8")
    default = re.search(r"\bDEFAULT_FREQUENCY\s*=\s*(-?\d+)\s*;", crystal)
    if not default or not re.search(r"getOrDefault\(DataComponentInit\.FREQUENCY,\s*DEFAULT_FREQUENCY\)", crystal):
        raise ValueError("Unrecognized communication crystal default frequency")
    spec["default_frequency"] = int(default[1])
    if sorted(spec["slots"] + [spec["return_slot"]]) != list(range(count)):
        raise ValueError("Communication crystal buttons no longer cover the original panel")
    fields = ["// Generated from GoauldRingPanelEntity and TransporterControllerButton.",
              f'pub const SLOTS: &[usize] = &{spec["slots"]};',
              f'pub const BACK_SLOT: usize = {spec["return_slot"]};',
              f'pub const DEFAULT_FREQUENCY: i32 = {spec["default_frequency"]};',
              f'pub const NETWORK: i32 = {spec["network_sprite"]};',
              f'pub const RETURN: i32 = {spec["return_sprite"]};']
    tips = ["unprogrammed", "frequency", "no_target", "back"]
    fields.extend(f'pub const {key.upper()}: &str = "{spec[key]}";' for key in tips)
    stage_translations(assets, stage / "assets/sgjourney", [spec[key] for key in tips])
    (stage / "src/ring_network_generated.rs").write_text("\n".join(fields) + "\n", encoding="utf8")
    return spec

