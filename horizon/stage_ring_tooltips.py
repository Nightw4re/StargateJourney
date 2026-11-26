"""Generate relative hit boxes and ordered tooltip components from the Java panel."""
import json
import re


ACCESSORS = {
    "getTransportRange": "Range", "getEnergyReach": "Reach",
    "allowInterdimensionalTransport": "Interdimensional",
    "getEnergyTarget": "Target", "getTransporterEnergy": "Stored",
    "maxEnergyTransfer": "Rate", "getMaxDistance": "LinkRange",
    "getNetworks": "Networks", "hasNetworkRestrictions": "Restricted",
}


def extract(screen):
    gauge = re.search(r'this\.energyTooltip\(graphics, mouseX, mouseY, (\d+), (\d+), (\d+), (\d+), "([^"]+)", this\.menu\.getEnergy\(\), this\.menu\.getMaxEnergy\(\)\);', screen)
    size = re.search(r'this\.tooltip\(graphics, mouseX, mouseY, x, y, (\d+), (\d+), components\);', screen)
    if not gauge or not size:
        raise ValueError("Unknown Java ring panel tooltip bounds")
    groups = [(list(map(int, gauge.groups()[:4])), [(gauge[5], "Gauge", "Append")])]
    for x, y, contents in re.findall(r'this\.crystalEffectTooltip\(graphics, (\d+), (\d+), mouseX, mouseY, (.*?)\);', screen, re.S):
        rows = []
        for component in re.split(r',\s*(?=Component(?:Helper)?\.)', contents):
            match = re.match(r'Component(?:Helper)?\.(translatable|description|usage|energy)\("([^"]+)"', component)
            if not match:
                raise ValueError(f"Unknown Java ring panel tooltip component: {component}")
            method, key = match.groups()
            calls = re.findall(r'menu\.(\w+)\(\)', component)
            if method in ("description", "usage") and not calls:
                rows.append((key, "Plain", "Standalone"))
            elif len(calls) == 1 and calls[0] in ACCESSORS:
                rows.append((key, ACCESSORS[calls[0]], "Append" if ".append(" in component or method == "energy" else "Argument"))
            else:
                raise ValueError(f"Unknown ring panel tooltip value: {component}")
        groups.append(([int(x), int(y), *map(int, size.groups())], rows))
    if len(groups) == 1 or len(groups) - 1 != screen.count("this.crystalEffectTooltip("):
        raise ValueError("Unrecognized ring panel tooltip group")
    return groups


def emit(groups):
    code = ["pub(super) const GROUPS: &[([f32; 4], &[(&str, Field, Style)])] = &["]
    for rect, rows in groups:
        code.append(f"    ({[float(i) for i in rect]}, &[")
        for key, field, style in rows:
            code.append(f"        ({json.dumps(key)}, Field::{field}, Style::{style}),")
        code.append("    ]),")
    return "\n".join([*code, "];", ""])

