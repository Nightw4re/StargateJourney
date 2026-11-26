"""Convert the transport equipment stacks registered in the original creative tab."""

import json
import re

from nbtlib import Compound, Int, List, Long, String
from stage_mesh import methods, source


def field(pattern, text):
    matches = re.findall(pattern, text)
    if len(matches) != 1:
        raise ValueError(f"Expected one Java binding for {pattern}, found {len(matches)}")
    return matches[0]


def rust_tag(value, fluid_component, energy_component, is_fluid=False, stack_id=None):
    if isinstance(value, Compound):
        pairs = []
        for key, item in value.items():
            if is_fluid and key == "amount":
                converted = "Tag::Int(vial_capacity)"
            elif stack_id and key == energy_component:
                converted = (f'Tag::Long(crate::crystal_settings::storage({json.dumps(stack_id)},true)'
                             f'.expect("registered charged crystal").0)')
            else:
                nested_id = str(value["id"]) if key == "components" and "id" in value else None
                converted = rust_tag(item, fluid_component, energy_component, key == fluid_component, nested_id)
            pairs.append(f"({json.dumps(key)}.into(), {converted})")
        return "Tag::Compound(Compound::from([" + ", ".join(pairs) + "]))"
    if isinstance(value, List):
        return "Tag::List(vec![" + ", ".join(rust_tag(item, fluid_component, energy_component) for item in value) + "])"
    if isinstance(value, String):
        return f"Tag::String({json.dumps(str(value))}.into())"
    if isinstance(value, (Long, Int)):
        return f"Tag::{type(value).__name__}({int(value)})"
    raise ValueError(f"Unsupported creative item tag {type(value)}")


def ring_creative(java, stage, power):
    common = java / "common"
    tabs = source(common / "init/TabInit.java")
    items = dict(re.findall(r'\b(\w+)\s*=\s*ITEMS\.register\("([\w/]+)"', source(common / "init/ItemInit.java")))
    fields = {}
    for kind in ("Transporter", "Crystal"):
        data = source(common / f"config/Common{kind}Config.java")
        fields.update({k: int(v.replace("_", "")) for k, v in re.findall(
            r'\b(\w+)\s*=\s*server\b[^;]*?\.defineInRange\("server\.[^"]+",\s*([\d_]+)L?', data)})
    cell = source(common / "items/PowerCellItem.java")
    vial = source(common / "items/VialItem.java")
    fluids = dict(re.findall(r'\b(\w+)\s*=\s*FLUIDS\.register\("([\w/]+)"', source(common / "init/FluidInit.java")))
    energy_class = source(common / "items/crystals/EnergyCrystalItem.java").split("public static final class Advanced", 1)[0]
    crystal_capacity = fields[field(r"long getCapacity\(\)\s*\{\s*return SyncedConfig\.(\w+)\.get\(\);", energy_class)]
    energy_type = power["components"]["energy"]
    energy_field = field(r' String ENERGY\s*=\s*"(\w+)"', source(common / "block_entities/tech/EnergyBlockEntity.java"))
    inventory_fields = {}
    for cls in ("tech/EnergySlotBlockEntity", "transporter/AbstractTransportRingsEntity"):
        inventory_fields.update(re.findall(r' String (\w+_INVENTORY)\s*=\s*"(\w+)"', source(common / f"block_entities/{cls}.java")))
    paths = {p.stem: p for p in (common / "blocks").rglob("*.java")}
    setup_calls = re.findall(r"items\.accept\((\w+)\.(transportRingsItemSetup|ringPanelItemSetup)\(parameters\.holders\(\)\)\);", tabs)
    if not setup_calls:
        raise ValueError("No Java transport equipment in creative tab")

    def stack(item_id, components=None):
        tag = Compound({"id": String(item_id), "count": Int(1)})
        if components:
            tag["components"] = Compound(components)
        return tag

    def power_cell(method):
        body = field(rf"ItemStack {method}\(\)\s*\{{([^}}]+)\}}", cell)
        slot, vial_method = field(r"itemHandler\.insertItem\((\d+), VialItem\.(\w+)\(\), false\)", body)
        fluid = field(rf"ItemStack {vial_method}\(int amount\)\s*\{{\s*return FluidItem\.fluidSetup\(ItemInit\.VIAL\.get\(\), FluidInit\.(\w+)\.get\(\), amount\)", vial)
        field(rf"ItemStack {vial_method}\(\)\s*\{{\s*return {vial_method}\(CommonTechConfig\.(vial_capacity)\.get\(\)\)", vial)
        fuel = Compound({"id": String("sgjourney:" + fluids[fluid]), "amount": Int(power["java_defaults"]["vial_capacity"])})
        nested = stack(power["vial_item"], {power["components"]["fluid"]: fuel})
        return stack(power["power_cell_item"], {"minecraft:container": List[Compound]([Compound({"slot": Int(slot), "item": nested})])})

    result = []
    code = ["// Generated from TabInit and the Java block item setup methods.", "use mod_api::{Compound, Tag};",
            "pub(super) fn variants(vial_capacity: i32) -> Vec<(&'static str, Tag)> {", "    vec!["]
    for cls, setup in setup_calls:
        block = source(paths[cls])
        body, = methods(block, setup, "ItemStack")
        block_id = field(r'blockEntityTag\.putString\("id", "([^"]+)"\)', body)
        config = field(r'blockEntityTag\.putLong\(EnergyBlockEntity\.ENERGY, CommonTransporterConfig\.(\w+)\.get\(\)\)', body)
        tag = Compound({"id": String(block_id), energy_field: Long(fields[config])})
        for var, size, fn, key in re.findall(r'(\w+)\.putInt\("Size", (\d+)\);\s*\1\.put\("Items", (\w+)\(registries\)\);\s*blockEntityTag\.put\(\w+\.(\w+), \1\);', body):
            inventory, = methods(block, fn, "ListTag")
            contents = []
            for slot, expr in re.findall(r'nbtTagList\.add\(InventoryUtil\.addItem\(registries, (\d+), (.+?)\)\);', inventory):
                simple = re.fullmatch(r'new ItemStack\(ItemInit\.(\w+)\.get\(\)\)', expr)
                charged = re.fullmatch(r'EnergyCrystalItem\.energySetup\(ItemInit\.(\w+)\.get\(\)\.getCapacity\(\)\)', expr)
                if simple:
                    item = stack("sgjourney:" + items[simple[1]])
                elif charged and items[charged[1]] == items[field(r'ItemStack energySetup\(long energy\)\s*\{\s*ItemStack stack = new ItemStack\(ItemInit\.(\w+)\.get\(\)\)', energy_class)]:
                    item = stack("sgjourney:" + items[charged[1]], {energy_type: Long(crystal_capacity)})
                elif expr == "stack":
                    item = power_cell(field(r'ItemStack stack = PowerCellItem\.(\w+)\(\);', inventory))
                else:
                    raise ValueError(f"Unsupported original creative equipment entry {expr}")
                item["Slot"] = Int(slot)
                contents.append(item)
            if len(contents) != inventory.count("nbtTagList.add(") or not contents:
                raise ValueError(f"Unsupported inventory constructor in {cls}.{fn}")
            tag[inventory_fields[key]] = Compound({"Size": Int(size), "Items": List[Compound](contents)})
        if len(tag) != body.count("blockEntityTag.put") or "stack.set(DataComponents.BLOCK_ENTITY_DATA" not in body:
            raise ValueError(f"Unsupported creative item components in {cls}.{setup}")
        code.append(f'        ({json.dumps(block_id)}, {rust_tag(tag, power["components"]["fluid"], energy_type)}),')
        result.append({"item": block_id, "source": cls + "." + setup, "block_entity_data": tag.snbt()})
    (stage / "src/ring_creative_generated.rs").write_text("\n".join([*code, "    ]", "}", ""]), encoding="utf-8")
    return result
