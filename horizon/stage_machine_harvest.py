"""Read the original powered-machine harvest callbacks and their dropped block IDs."""
import json
import re

from stage_assets import stage_translations, write_json
from stage_mesh import body, source


def method(code, name):
    found = re.search(r"\b" + name + r"\s*\([^{};]*\)\s*\{", code)
    if not found:
        raise ValueError(f"Missing Java machine method {name}")
    return re.sub(r"\s+", "", body(code, found.end() - 1)[0])


def direct_harvest_only(code,owner):
    # A custom response to explosions/removal can emit additional items.
    for callback in ("onBlockExploded","onExplosionHit","wasExploded","onRemove","getDrops","spawnAfterBreak"):
        if re.search(r"\b"+callback+r"\s*\(",code):
            raise ValueError(f"Review non-player machine removal in {owner}: {callback}")


def stage(java, resources, dest):
    namespace = re.search(r'\bMODID\s*=\s*"([\w.-]+)"', source(java / "StargateJourney.java"))[1]
    registry = source(java / "common/init/BlockInit.java")
    entries = re.findall(r'\b(\w+)\s*=\s*registerBlock\("([\w./-]+)",\s*\(\)\s*->\s*new\s+(\w+)\(', registry)
    blocks = {field: identifier for field, identifier, _ in entries}
    folder = java / "common/blocks/tech"
    families = ("AbstractLiquidizer", "AbstractCrystallizer")
    policy = {}
    for family in families:
        block = family + "Block"
        direct_harvest_only(source(folder/(block+".java")),block)
        expected = """
            BlockEntity blockentity = level.getBlockEntity(pos);
            if(blockentity instanceof ENTITY) {
              if(!level.isClientSide() && !player.isCreative() && player.hasCorrectToolForDrops(state)) {
                ItemStack itemstack = new ItemStack(getDroppedBlock());
                blockentity.saveToItem(itemstack, level.registryAccess());
                ItemEntity itementity = new ItemEntity(level, (double)pos.getX() + 0.5D, (double)pos.getY() + 0.5D,
                    (double)pos.getZ() + 0.5D, itemstack);
                itementity.setDefaultPickUpDelay(); level.addFreshEntity(itementity);
              }
            }
            return super.playerWillDestroy(level, pos, state, player);
        """.replace("ENTITY", family + "Entity")
        if method(source(folder / (block + ".java")), "playerWillDestroy") != re.sub(r"\s+", "", expected):
            raise ValueError(f"Unsupported Java playerWillDestroy in {block}")
        for _, identifier, cls in entries:
            path = folder / (cls + ".java")
            if not path.exists():
                continue
            code = source(path)
            if not re.search(r"\bclass\s+" + cls + r"\s+extends\s+" + block + r"\b", code):
                continue
            direct_harvest_only(code,cls)
            if "playerWillDestroy(" in re.sub(r"\s+", "", code):
                raise ValueError(f"Unsupported Java harvest override in {cls}")
            result = re.fullmatch(r"returnBlockInit\.(\w+)\.get\(\);", method(code, "getDroppedBlock"))
            if not result or result[1] not in blocks:
                raise ValueError(f"Unknown machine drop in {cls}")
            if blocks[result[1]] != identifier:
                raise ValueError(f"Cannot carry {identifier} block-entity data into a different drop {blocks[result[1]]}")
            if (resources / f"data/{namespace}/loot_table/blocks/{identifier}.json").exists():
                raise ValueError(f"Review Java loot table alongside playerWillDestroy for {identifier}")
            policy[identifier] = blocks[result[1]]
    direct_harvest_only(source(folder/"BatteryBlock.java"),"BatteryBlock")
    from stage_battery import stage as stage_battery
    battery, battery_report = stage_battery(java, resources, dest, method)
    if (resources / f"data/{namespace}/loot_table/blocks/{battery}.json").is_file():
        raise ValueError(f"Review source loot alongside battery player harvest for {battery}")
    policy[battery] = battery
    if not policy:
        raise ValueError("No Java machines using playerWillDestroy")
    liquidizer = source(folder / "AbstractLiquidizerBlock.java")
    tooltip = method(liquidizer, "appendHoverText")
    label = re.fullmatch(
        r'CompoundTagblockEntityTag=InventoryUtil.getBlockEntityTag\(stack\);longenergy=0;'
        r'if\(blockEntityTag!=null\)\{if\(blockEntityTag.contains\(TransporterControllerEntity.ENERGY,Tag.TAG_LONG\)\)'
        r'energy=blockEntityTag.getLong\(TransporterControllerEntity.ENERGY\);\}'
        r'tooltipComponents.add\(ComponentHelper.energy\("([^"]+)",energy,getEnergyCapacity\(\)\)\);', tooltip)
    helper = source(java / "common/misc/ComponentHelper.java")
    color = re.search(r'energy\(String name, long energy, long maxEnergy\)\s*\{\s*return Component.translatable\(name\)'
                      r'\.append\(": " \+ SGJourneyEnergy.energyToString\(energy, maxEnergy\)\)'
                      r'\.withStyle\(ChatFormatting\.(\w+)\)', helper)
    if label is None or color is None:
        raise ValueError("Unsupported Java liquidizer energy tooltip")
    stage_translations(resources / "assets" / namespace, dest / "assets" / namespace, [label[1]])
    output = dest / "src/machine_harvest_generated.rs"
    output.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"const LIQUIDIZER_ENERGY_LABEL: &str = {json.dumps(label[1])};",
             f"const LIQUIDIZER_ENERGY_COLOR: &str = {json.dumps(color[1].lower())};",
             "fn original_drop(block: &str) -> Option<&'static str> {", "    match block {"]
    for block, item in sorted(policy.items()):
        lines.append(f'        "{namespace}:{block}" => Some("{namespace}:{item}"),')
        # The callback creates a single harvested stack. The drop event attaches
        # its saved data only to this loot carrier; other loot is left alone.
        write_json(dest / f"data/{namespace}/loot_table/blocks/{block}.json", {
            "type": "minecraft:block", "pools": [{"rolls": 1, "entries": [
                {"type": "minecraft:item", "name": f"{namespace}:{item}"}]}]})
    output.write_text("\n".join(lines + ["        _ => None,", "    }", "}", ""]), encoding="utf-8")
    return {"drops": policy, "battery":battery_report, "savedComponent": "minecraft:block_entity_data",
            "explosion_removal_without_inventory_spill":sorted(policy),
            "deferred_nonplayer_removal": {
                "Native containers may spill loose inventory during other replacements (e.g. setblock)":
                    "Explosion removal is handled on the live entity immediately before the engine writes air. "
                    "For generic replacement, spill.rs takes the entity out before calling pre_remove_side_effects, "
                    "which receives an immutable entity snapshot and only appends part drops. "
                    "The hook edits only added part drops, and BlockPart.remove_block supplies a state "
                    "without changing write flags. The original machine emits the saved stack only in playerWillDestroy."
            }}

