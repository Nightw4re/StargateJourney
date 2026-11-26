"""Stage the original shaped interface recipes and generate their item/component bindings."""

import argparse
import json
import re
from pathlib import Path

from stage_assets import read_json, write_json


ROOT = Path(__file__).resolve().parent.parent


def source(path):
    return path.read_text(encoding="utf-8-sig")


def one(pattern, text, label):
    matches = re.findall(pattern, text)
    if len(matches) != 1:
        raise ValueError(f"{label}: expected one Java binding, found {len(matches)}")
    return matches[0]


def ids(bindings, fields, namespace):
    return sorted({f"{namespace}:{bindings[field]}" for field in fields})


def discover(java):
    mod = source(java / "StargateJourney.java")
    namespace = one(r'\bMODID\s*=\s*"([a-z0-9_]+)"', mod, "mod ID")
    common = java / "common"
    serializer = one(
        r'\bNBTRetainingShapedRecipe\s*\.\s*Serializer\.INSTANCE',
        source(common / "init/RecipeTypeInit.java"),
        "retaining recipe serializer class",
    )
    serializer = one(
        rf'SERIALIZERS\.register\("([a-z0-9_./-]+)",\s*\(\)\s*->\s*{re.escape(serializer)}\)',
        source(common / "init/RecipeTypeInit.java"),
        "retaining recipe serializer ID",
    )
    recipe = source(common / "recipe/NBTRetainingShapedRecipe.java")
    block = source(common / "items/blocks/EnergyBlockItem.java")
    interface = source(common / "items/blocks/InterfaceBlockItem.java")
    # These branches have direct equivalents in the host-free Horizon callback.
    # Flag changed upstream read/write semantics so the rebase does not silently
    # retain stale behavior.
    for label, text, statements in (
        ("recipe reduction", recipe, (
            "long energy = 0;",
            "long energyTarget = -1;",
            "energy += sgjourneyEnergy.getTrueEnergyStored();",
            "energy += energyBlockItem.getEnergy(containerStack);",
            "energyTarget = Math.max(energyTarget, interfaceBlockItem.getEnergyTarget(containerStack));",
            "energyBlockItem.setEnergy(result, totalEnergy);",
            "interfaceBlockItem.setEnergyTarget(result, energyTarget);",
        )),
        ("block energy", block, (
            "blockEntityTag.contains(EnergyBlockEntity.ENERGY, Tag.TAG_LONG)",
            "return stack.getOrDefault(DataComponentInit.ENERGY, 0L);",
            "stack.set(DataComponentInit.ENERGY, energy);",
        )),
        ("interface target", interface.split("public long getEnergyTarget", 1)[-1], (
            "blockEntityTag.contains(AbstractInterfaceEntity.ENERGY_TARGET, Tag.TAG_LONG)",
            "return 0L;",
        )),
    ):
        normalized = re.sub(r"\s+", "", text)
        for statement in statements:
            if re.sub(r"\s+", "", statement) not in normalized:
                raise ValueError(f"Java {label} changed: {statement}")
    if "DataComponentInit.ENERGY_TARGET" in interface.split("public long getEnergyTarget", 1)[-1]:
        raise ValueError("Java now reads the standalone interface target")
    components = source(common / "init/DataComponentInit.java")
    component_ids = {}
    for field in ("ENERGY", "ENERGY_TARGET"):
        key = one(
            rf'\b{field}\s*=\s*register\("([a-z0-9_./-]+)",\s*builder\s*->\s*builder\.persistent\(Codec\.LONG\)',
            components, field,
        )
        component_ids[field] = f"{namespace}:{key}"
    block_definitions = source(common / "init/BlockInit.java")
    block_ids = {
        role: sorted(f"{namespace}:{item}" for item in re.findall(
            rf'\bregister{role}Block\("([a-z0-9_./-]+)"', block_definitions,
        ))
        for role in ("Energy", "Interface")
    }
    if not all(block_ids.values()) or "new InterfaceBlockItem(" not in block_definitions:
        raise ValueError("Could not bind Java energy/interface item classes")
    item_ids = dict(re.findall(
        r'\b(\w+)\s*=\s*ITEMS\.register\("([a-z0-9_./-]+)"',
        source(common / "init/ItemInit.java"),
    ))
    capabilities = re.findall(
        r'registerItem\(Capabilities\.EnergyStorage\.ITEM,\s*\(stack, context\)\s*->\s*new (\w+)\.Energy\(stack\),\s*([^;]+)\);',
        mod,
    )
    crystal = source(common / "items/crystals/EnergyCrystalItem.java")
    if "return getEnergy(stack);" not in crystal or "return stack.getOrDefault(DataComponentInit.ENERGY, 0L);" not in crystal:
        raise ValueError("Energy crystal capability no longer exposes its stored long")
    component_backed = [owner for owner, _ in capabilities if owner in ("EnergyCrystalItem", "PowerCellItem")]
    if set(component_backed) != {"EnergyCrystalItem", "PowerCellItem"}:
        raise ValueError("Could not bind Java energy crystal/Power Cell capabilities")
    power_cell = source(common / "items/PowerCellItem.java")
    one(r"long loadEnergy\(ItemStack stack\)\s*\{\s*return stack\.getOrDefault\(DataComponentInit\.ENERGY, 0L\);", power_cell, "Power Cell stored energy")
    zpm_default = zpm_capability(common,{owner for owner,_ in capabilities})
    capability_ids = {"component": [], "zpm": [], "unsupported": []}
    for owner, items in capabilities:
        key = "component" if owner in component_backed else "zpm" if owner=="ZeroPointModule" else "unsupported"
        capability_ids[key].extend(ids(item_ids, re.findall(r"ItemInit\.(\w+)", items), namespace))
    return namespace, {
        "SERIALIZER": f"{namespace}:{serializer}",
        "ENERGY_COMPONENT": component_ids["ENERGY"],
        "TARGET_COMPONENT": component_ids["ENERGY_TARGET"],
        "ENERGY_NBT": one(
            r'\bString\s+ENERGY\s*=\s*"([^"]+)"',
            source(common / "block_entities/tech/EnergyBlockEntity.java"), "block energy key",
        ),
        "TARGET_NBT": one(
            r'\bString\s+ENERGY_TARGET\s*=\s*"([^"]+)"',
            source(common / "block_entities/tech_interface/AbstractInterfaceEntity.java"), "interface target key",
        ),
        "ENERGY_BLOCKS": sorted(set(block_ids["Energy"] + block_ids["Interface"])),
        "INTERFACES": block_ids["Interface"],
        "KNOWN_INPUTS": sorted({f"{namespace}:{key}" for key in item_ids.values()} |
            {f"{namespace}:{key}" for key in re.findall(r'\b\w+\s*=\s*register\w*Block\("([a-z0-9_./-]+)"',block_definitions)}),
        "ZPM_DEFAULT": zpm_default,
        "ZPM_ITEMS": sorted(set(capability_ids["zpm"])),
        "COMPONENT_ENERGY_ITEMS": sorted(set(capability_ids["component"])),
        "UNSUPPORTED_ENERGY_ITEMS": sorted(set(capability_ids["unsupported"])),
    }


def original_ingredients(recipe,resources):
    """Expand only tags shipped by this checkout, retaining unresolved external tag references."""
    items=set()
    missing=set()
    def walk(node,seen=()):
        if isinstance(node,list):
            for child in node:walk(child,seen)
            return
        if isinstance(node,dict):
            if "id" in node: node=node["id"]
            elif "tag" in node:node="#"+node["tag"]
            else:node=node["item"]
        if not node.startswith("#"):
            items.add(node);return
        tag=node[1:]
        if tag in seen:raise ValueError("Cyclic retaining recipe tag "+" -> ".join((*seen,tag)))
        ns,_,name=tag.partition(":")
        if not name:ns,name="minecraft",ns
        file=resources/"data"/ns/"tags/item"/(name+".json")
        if not file.is_file():missing.add(tag);return
        for value in read_json(file)["values"]:walk(value,(*seen,tag))
    for value in recipe["key"].values():walk(value)
    return {"items":sorted(items),"unresolved_pack_tags":sorted(missing)}


def zpm_capability(common,owners):
    """Only the current entropy level's stored energy is read by Java assemble."""
    from stage_machine_harvest import method
    item=source(common/"items/ZeroPointModule.java")
    cap=source(common/"capabilities/ZeroPointEnergy.java")
    base=source(common/"capabilities/SGJourneyEnergy.java")
    synced=source(common/"config/SyncedConfig.java")
    ctor=method(cap,"Item")
    match=re.search(r'this.energy=stack.getOrDefault\(DataComponentInit.ENERGY,SyncedConfig\.(\w+).get\(\)\);',ctor)
    if (not match or "ZeroPointModule" not in owners
            or not re.search(r'class\s+Energy\s+extends\s+ZeroPointEnergy.Item',item)
            or not re.search(r'class\s+Item\s+extends\s+ZeroPointEnergy',cap)
            or not re.search(r'class\s+ZeroPointEnergy\s+extends\s+SGJourneyEnergy',cap)
            or method(base,"getTrueEnergyStored")!="returnthis.energy;"
            or re.search(r'\bgetTrueEnergyStored\s*\(',item+cap)):
        raise ValueError("Review ZPM item capability before retaining energy")
    field=one(rf'\b{match[1]}\s*=\s*SYNCED_VALUES.create\(CommonZPMConfig\.(\w+).get\(\)\)',synced,"ZPM synced level")
    cfg=source(common/"config/CommonZPMConfig.java")
    literal=one(rf'\b{field}\s*=\s*server\b[^;]*?\.defineInRange\("[^"]+",\s*([\d_]+)L?',cfg,"ZPM level energy default")
    return int(literal.replace("_",""))


def ingredient_tags(node, path):
    if isinstance(node, dict) and set(node) in ({"item"}, {"tag"}):
        return ingredient_tags(("#" if "tag" in node else "") + next(iter(node.values())), path)
    if isinstance(node, str):
        return {node[1:]} if node.startswith("#") else set()
    if isinstance(node, list) and node:
        return set().union(*(ingredient_tags(child, path) for child in node))
    raise ValueError(f"{path}: unsupported ingredient predicate")


def generate(java, resources, stage, report):
    namespace, values = discover(java)
    recipe_root = resources / "data" / namespace / "recipe"
    recipes = []
    source_inputs = {}
    tags = set()
    for path in sorted(recipe_root.rglob("*.json")):
        recipe = read_json(path)
        if recipe.get("type") != values["SERIALIZER"]:
            continue
        result = recipe["result"]
        if set(result) - {"id", "count"} or result["id"] not in values["ENERGY_BLOCKS"]:
            raise ValueError(f"{path}: unsupported retaining recipe result")
        if "neoforge:conditions" in recipe:
            raise ValueError(f"{path}: retaining recipe needs NeoForge load conditions")
        for ingredient in recipe["key"].values():
            tags.update(ingredient_tags(ingredient, path))
        recipes.append((path.relative_to(recipe_root), recipe))
        source_inputs[f"{namespace}:{path.relative_to(recipe_root).with_suffix('').as_posix()}"] = original_ingredients(recipe,resources)
    if not recipes:
        raise ValueError(f"{recipe_root}: no recipes use Java {values['SERIALIZER']}")
    values["TAGS"] = sorted(tags)
    declarations = []
    for key, value in values.items():
        rust_type = "&str" if isinstance(value,str) else "i64" if isinstance(value,int) else "&[&str]"
        literal = json.dumps(value, ensure_ascii=False)
        declarations.append(f"pub(super) const {key}: {rust_type} = {'&' if isinstance(value, list) else ''}{literal};")
    output = stage / "src/retaining_recipes_generated.rs"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("// Generated from Java interface, energy and serializer registrations.\n"
                      + "\n".join(declarations) + "\n", encoding="utf-8")
    for path, recipe in recipes:
        write_json(stage / "data" / namespace / "recipe" / path, recipe)
        if report.get("skipped_recipes", {}).pop(path.as_posix(), None) is not None:
            report["recipes"] = report.get("recipes", 0) + 1
    report["retaining_recipes"] = {
        "serializer": values["SERIALIZER"],
        "recipes": [f"{namespace}:{path.with_suffix('').as_posix()}" for path, _ in recipes],
        "source_pack_inputs": source_inputs,
        "energy_readers": {"component":values["COMPONENT_ENERGY_ITEMS"],"current_zpm_level":values["ZPM_ITEMS"]},
        "external_item_energy_capabilities": False,
        "deferred_runtime": (
            "Third-party energy items require a server capability lookup while assembling the original retaining recipe. "
            "CraftingRecipeKind::assemble(&Value, CraftingGrid) has no host. PrepareItemCraftEvent exposes "
            "player/name/pos, while MenuRef::slot reads the published guest grid or menu mirror. "
            "The recipe-book path fires prepare before publishing its new menu. ItemCraftedEvent inputs are post-take "
            "and CrafterCraftEvent only reports pos/recipe. An input outside the converted source registries is refused before matching "
            "and assembly, so crafting cannot consume unaccounted energy. The source_pack_inputs list records actual bundled members."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=ROOT / "src/main/resources")
    parser.add_argument("--java", type=Path, default=ROOT / "src/main/java/net/povstalec/sgjourney")
    args = parser.parse_args()
    report = read_json(args.report) if args.report.is_file() else {}
    generate(args.java, args.source, args.stage, report)
    write_json(args.report, report)
    print(f"Retaining recipes: staged {len(report['retaining_recipes']['recipes'])} original recipes.")


if __name__ == "__main__":
    main()
