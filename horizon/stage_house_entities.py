"""Upgrade block entity data in the original 1.19 Jaffa house structure templates."""
import json


def migrate_house_entity(entity, nbt, registry):
    kind = str(entity["id"])
    if kind not in registry["minecraft:block_entity_type"]["entries"]:
        raise ValueError(f"Jaffa house block entity unavailable: {kind}")
    if kind not in {"minecraft:chest", "minecraft:campfire", "minecraft:smoker", "minecraft:lectern",
                    "minecraft:hopper", "minecraft:bed", "minecraft:banner", "minecraft:barrel", "minecraft:sign"}:
        raise ValueError(f"Unsupported Jaffa house block entity: {kind}")
    for stack in entity.get("Items", []):
        if set(stack) != {"Slot", "id", "Count"} or not 0 < int(stack["Count"]) <= 127:
            raise ValueError(f"Unsupported historical inventory components in {kind}")
        if str(stack["id"]) not in registry["minecraft:item"]["entries"]:
            raise ValueError(f"Unavailable item {stack['id']} in {kind}")
        stack["count"] = nbt.Int(int(stack.pop("Count")))
    if kind == "minecraft:smoker":
        for old, new in (("CookTime", "cooking_time_spent"), ("CookTimeTotal", "cooking_total_time"),
                         ("BurnTime", "lit_time_remaining")):
            entity[new] = nbt.Short(int(entity.pop(old)))
        if int(entity["lit_time_remaining"]):
            raise ValueError("A lit legacy smoker needs its original fuel duration")
        entity["lit_total_time"] = nbt.Short(0)
    elif kind == "minecraft:banner":
        if entity["Patterns"]:
            raise ValueError("Jaffa house banner needs legacy dye/pattern conversion")
        entity["patterns"] = entity.pop("Patterns")
    elif kind == "minecraft:sign":
        messages = []
        for index in range(1, 5):
            line = json.loads(str(entity.pop(f"Text{index}")))
            if not isinstance(line, dict) or set(line) != {"text"} or not isinstance(line["text"], str):
                raise ValueError("Unsupported legacy Jaffa house sign text component")
            messages.append(nbt.Compound({"text": nbt.String(line["text"])}))
        def side(color, glow, text):
            return nbt.Compound({"color": color, "has_glowing_text": glow, "messages": nbt.List[nbt.Compound](text)})
        entity["front_text"] = side(entity.pop("Color"), entity.pop("GlowingText"), messages)
        entity["back_text"] = side(nbt.String("black"), nbt.Byte(0), [nbt.Compound({"text": nbt.String("")}) for _ in range(4)])
        entity["allow_op_features"] = nbt.Byte(1)

