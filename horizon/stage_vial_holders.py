"""Extract the inventory and display rules inherited from FluidItem.Holder."""
import json
import re

from stage_assets import stage_translations
from stage_dhd_crystals import registered_items
from stage_mesh import source


def extract(java):
    items = java / "common/items"
    from stage_fluid_models import fraction_rule
    fluid = source(items / "FluidItem.java")
    fraction_rule(fluid)
    registry = registered_items(java)
    holders = []
    for file in sorted(items.rglob("*.java")):
        code = source(file)
        if not re.search(r"class\s+" + re.escape(file.stem) + r"\s+extends FluidItem\.Holder\b", code):
            continue
        ids = registry.get(file.stem, [])
        if ids and not re.search(r"boolean isItemValid\(int slot, ItemStack stack\)\s*\{\s*return stack\.isEmpty\(\) \|\| stack\.is\(ItemInit\.VIAL\.get\(\)\);", code):
            raise ValueError(f"Unsupported held-item filter on {file.stem}")
        holders.extend(ids)
    if not holders:
        raise ValueError("No registered FluidItem.Holder subclasses")
    for fragment in ("return stackedOnOther(holderStack, slot, clickAction, player)",
                     "return otherStackedOnMe(holderStack, otherStack, slot, clickAction, player, slotAccess)",
                     "if(heldItem.isEmpty())"):
        if fragment not in fluid:
            raise ValueError("Review original FluidItem implementation: " + fragment)
    def literal(pattern, text):
        found = re.search(pattern, text)
        if not found:
            raise ValueError("Unrecognized Java fluid display expression: " + pattern)
        return found[1]
    helper = source(java / "common/misc/ComponentHelper.java")
    fluid_ids = dict(re.findall(r'(\w+)\s*=\s*FLUIDS\.register\("([^"]+)"', source(java / "common/init/FluidInit.java")))
    colors = {fluid_ids[key]: value.lower() for key, value in re.findall(
        r"if\(fluid == FluidInit\.(\w+)\.get\(\)\)\s*return ChatFormatting\.(\w+);", helper)}
    if not colors:
        raise ValueError("Missing Java fluid label colors")
    cell = source(items / "PowerCellItem.java")
    buffer_line = re.search(
        r'Component\.translatable\("([^"]+)"\)\.append\(Component\.literal\(": " \+ '
        r'SGJourneyEnergy\.energyToString\(getBufferEnergy\(stack\), getBufferCapacity\(stack\)\)\)\)'
        r'\.withStyle\(ChatFormatting\.(\w+)\)', cell)
    usage = re.search(
        r'ComponentHelper\.usage\("([^"]+)"\)\.withStyle\(ChatFormatting\.(\w+)\)'
        r'\.withStyle\(ChatFormatting\.ITALIC\)', cell)
    if not buffer_line or not usage:
        raise ValueError("Unsupported Java Power Cell tooltip")
    description = literal(r'ComponentHelper\.description\("([^"]+)"\)', cell)
    description_style = literal(r'description\(MutableComponent component\)\s*\{\s*return component.withStyle\(ChatFormatting\.(\w+)\)', helper)
    cell_tooltip = {
        "cell_buffer": buffer_line[1],
        "cell_buffer_color": buffer_line[2].lower(),
        "cell_usage": usage[1],
        "cell_usage_color": usage[2].lower(),
        "cell_description": description,
        "cell_description_color": description_style.lower(),
    }
    handler = source(java / "common/capabilities/SingleItemHandler.java")
    limit = int(literal(r"int getSlotLimit\(int slot\)\s*\{\s*return (\d+);", handler))
    return dict(**cell_tooltip, holders=sorted(holders), colors=colors, limit=limit,
                width=float(literal(r"Math\.round\(([\d.]+)F \* getFluidPercentage\(stack\)\)", fluid)),
                divisor=float(literal(r"hsvToRgb\(f / ([\d.]+)F", fluid)),
                holding=literal(r'MutableComponent itemComponent = Component.translatable\("([^"]+)"', fluid),
                empty=literal(r'itemComponent.append\("([^"]+)"', fluid),
                fluid=literal(r'tooltipComponents.add\(Component.translatable\("([^"]+)"', fluid))


def stage(java, directory):
    data = extract(java)
    namespace = data["holders"][0].split(":")[0]
    labels = {f"{namespace}:{fluid}": (f"fluid_type.{namespace}.{fluid}", color)
              for fluid, color in data["colors"].items()}
    cell_keys = ("cell_buffer", "cell_usage", "cell_description")
    stage_translations(java.parents[3] / "resources/assets" / namespace, directory / "assets" / namespace,
                       [data["holding"], data["fluid"], *(data[key] for key in cell_keys),
                        *(name for name, _ in labels.values())])
    rows = ["pub const HOLDERS: &[&str] = &[" + ", ".join(map(json.dumps, data["holders"])) + "];"]
    rows.append(f"pub const LIMIT: u32 = {data['limit']};")
    for key in ("holding", "empty", "fluid", *cell_keys, *(key + "_color" for key in cell_keys)):
        rows.append(f"pub const {key.upper()}: &str = {json.dumps(data[key])};")
    for key in ("width", "divisor"):
        rows.append(f"pub const {key.upper()}: f32 = {data[key]};")
    rows.append("pub fn label(id: &str) -> Option<(&'static str, &'static str)> { match id {")
    for fluid, (label, color) in sorted(labels.items()):
        rows.append(f"    {json.dumps(fluid)} => Some(({json.dumps(label)}, {json.dumps(color)})),")
    rows.extend(["    _ => None,", "} }"])
    (directory / "src/vial_holders_generated.rs").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return data

