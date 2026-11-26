"""Map registered vanilla tool constructors and their Stargate Journey tiers to item components."""
from copy import deepcopy
import re

from stage_mesh import source
from stage_foods import f32


KINDS = {"PickaxeItem": "pickaxe", "ShovelItem": "shovel", "HoeItem": "hoe", "SwordItem": "sword",
         "AxeItem": "axe", "GraverItem": "graver"}
VANILLA_TIERS = {"WOOD": "wooden", "GOLD": "golden", "STONE": "stone", "IRON": "iron",
                 "DIAMOND": "diamond", "NETHERITE": "netherite"}
NUM = r"-?\d+(?:\.\d+)?[fF]?"


def index(java):
    ns = re.search(r'String MODID\s*=\s*"([^"]+)"', source(java.parent.parent / "StargateJourney.java"))
    if not ns:
        raise ValueError("Missing mod namespace for tool registrations")
    modid = ns[1]
    names = dict(re.findall(r'\b(\w+)\s*=\s*ITEMS.register\("([^"]+)"', source(java / "ItemInit.java")))
    tags = dict(re.findall(r'\b(\w+)\s*=\s*tag\("([^"]+)"\)', source(java / "TagInit.java")))
    materials = source(java / "ToolMaterialInit.java")
    fields = {"getUses": "uses", "getSpeed": "speed", "getAttackDamageBonus": "damage",
              "getIncorrectBlocksForDrops": "incorrectBlocksForDrops", "getEnchantmentValue": "enchantmentValue",
              "getRepairIngredient": "repairIngredient.get()"}
    for getter, field in fields.items():
        expr = rf"\b{getter}\s*\(\s*\)\s*\{{\s*return\s+this\.{re.escape(field)}\s*;\s*\}}"
        if not re.search(expr, materials):
            raise ValueError(f"Java tool material getter {getter} needs conversion")
    # Order corresponds to the enum constructor: incorrectBlocksForDrops, uses, speed,
    # damage, enchantmentValue and repairIngredient.
    if not re.search(r'ToolMaterialInit\(TagKey<Block> incorrectBlockForDrops, int uses, float speed, float damage, int enchantmentValue, Supplier<Ingredient> repairIngredient\)', materials):
        raise ValueError("Unrecognized Java tool material constructor")
    pattern = (r'\b(\w+)\(TagInit.Blocks\.(\w+),\s*(\d+),\s*(' + NUM + r'),\s*(' + NUM +
               r'),\s*(\d+),\s*\(\)\s*->\s*Ingredient.of\(ItemInit\.(\w+)\.get\(\)\)\)')
    return {tier: (f"#{modid}:{tags[tag]}", int(uses), f32(speed.rstrip("fF")), f32(damage.rstrip("fF")),
                   int(enchant), f"{modid}:{names[repair]}")
            for tier,tag,uses,speed,damage,enchant,repair in re.findall(pattern, materials)}


def convert(initializer, tiers, vanilla):
    construct = re.search(r'new (\w+)\(\s*(Tiers|ToolMaterialInit)\.(\w+)', initializer)
    if not construct:
        known = re.search(r"\bnew\s+(" + "|".join(KINDS) + r")\s*\(", initializer)
        if known:
            raise ValueError(f"Unsupported Java tier expression for {known[1]}")
        return None
    if construct[1] not in KINDS:
        return None
    cls, family, tier = construct.groups()
    kind = KINDS[cls]
    if family == "Tiers":
        if kind != "graver" or tier not in VANILLA_TIERS:
            raise ValueError(f"Unsupported {cls} vanilla tier {tier}")
        base = vanilla[f"minecraft:{VANILLA_TIERS[tier]}_pickaxe"]
        return None, {key: deepcopy(base[key]) for key in ("minecraft:max_damage", "minecraft:damage",
                                                     "minecraft:repairable", "minecraft:enchantable")}
    if tier not in tiers:
        raise ValueError(f"Unknown Java tool tier {tier}")
    tag, uses, speed, bonus, enchant, repair = tiers[tier]
    result = {"minecraft:max_damage": uses, "minecraft:damage": 0, "minecraft:repairable": {"items": repair},
              "minecraft:enchantable": {"value": enchant}}
    if kind == "graver":
        return None, result
    attr = re.search(re.escape(cls) + r'\.createAttributes\(ToolMaterialInit\.' + re.escape(tier) +
                     r',\s*(' + NUM + r'),\s*(' + NUM + r')\)', initializer)
    if not attr:
        raise ValueError(f"Missing Java attribute construction for {cls} {tier}")
    reference = vanilla["minecraft:iron_" + kind]
    modifiers = deepcopy(reference["minecraft:attribute_modifiers"])
    amounts = {"minecraft:attack_damage": f32(bonus + f32(attr[1].rstrip("fF"))),
               "minecraft:attack_speed": f32(attr[2].rstrip("fF"))}
    for row in modifiers:
        row["amount"] = amounts.pop(row["type"])
    if amounts:
        raise ValueError("Pinned tool attributes differ from the registered Java constructor")
    tool = deepcopy(reference["minecraft:tool"])
    if kind == "sword":
        # The original SwordItem creates two rules, for cobwebs and sword-efficient blocks.
        tool["rules"] = [rule for rule in tool["rules"] if rule["blocks"] != "#minecraft:sword_instantly_mines"]
    else:
        for rule in tool["rules"]:
            if rule["blocks"] == "#minecraft:incorrect_for_iron_tool":
                rule["blocks"] = tag
            elif rule["blocks"] == "#minecraft:mineable/" + kind:
                rule["speed"] = speed
            else:
                raise ValueError(f"Unrecognized {kind} rule in pinned tool definitions")
    result.update({"minecraft:tool": tool, "minecraft:attribute_modifiers": modifiers,
                   "minecraft:weapon": deepcopy(reference["minecraft:weapon"])})
    return "minecraft:iron_" + kind, result

