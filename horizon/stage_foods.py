"""Port FoodInit builder declarations to the pinned item component format."""
import re
from struct import pack, unpack

from stage_mesh import source


def f32(value):
    return unpack("f", pack("f", float(value)))[0]


def components(builder, vanilla_items):
    body = re.sub(r"\s+", "", builder)
    calls = re.findall(r"\.(\w+)\(([^()]*)\)", body)
    if "".join(f".{name}({arg})" for name, arg in calls) != body:
        raise ValueError(f"Unsupported nested food builder expression: {body}")
    nutrition, modifier = 0, 0.0
    food, consumable = {}, dict(vanilla_items["minecraft:apple"]["minecraft:consumable"])
    for method, value in calls:
        if method == "nutrition" and value.isdigit():
            nutrition = int(value)
        elif method == "saturationModifier" and re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?[fF]?", value):
            modifier = f32(value.rstrip("fF"))
        elif method == "alwaysEdible" and not value:
            food["can_always_eat"] = True
        elif method == "fast" and not value:
            consumable["consume_seconds"] = 0.8
        else:
            raise ValueError(f"Unsupported FoodProperties.Builder call {method}({value})")
    # FoodProperties.Builder.build calls FoodConstants.saturationByModifier.
    food.update(nutrition=nutrition, saturation=f32(f32(f32(nutrition) * modifier) * 2))
    return {"minecraft:food": food, "minecraft:consumable": consumable}


def convert(java, item_initializers, vanilla_items):
    declarations = dict(re.findall(r"\bFoodProperties\s+(\w+)\s*=\s*new FoodProperties.Builder\(\)([^;]*?)\.build\(\)\s*;",
                                   source(java / "FoodInit.java")))
    converted, skipped = {}, {}
    for item, init in item_initializers.items():
        if ".food(" not in init:
            continue
        ref = re.search(r"\.food\(\s*FoodInit\.(\w+)\s*\)", init)
        if not ref or ref[1] not in declarations:
            skipped[item] = "Unknown Java food declaration"
            continue
        try:
            converted[item] = components(declarations[ref[1]], vanilla_items)
        except ValueError as error:
            skipped[item] = str(error)
    return converted, skipped

