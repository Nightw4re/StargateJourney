"""Bind the original stored generator fields and the EnergyBlockItem setup conditions."""
import json
import re

from stage_machine_harvest import method
from stage_mesh import source


def generate(common, entity, energy_block, registry, storage, key):
    item = source(common / "items/blocks/EnergyBlockItem.java")
    def require(snippet, text):
        if snippet not in text:
            raise ValueError("Review Java generator item placement: " + snippet)

    require("registerEnergyBlockItem(name,toReturn,getter,rarity);", method(registry, "registerEnergyBlock"))
    require("newEnergyBlockItem.Getter(", method(registry, "registerEnergyBlockItem"))
    require("returnupdateBlockEntityTag(level,player,pos,stack);", method(item, "updateCustomBlockEntityTag"))
    update = method(item, "updateBlockEntityTag")
    setup = method(item, "setupBlockEntity")
    require("compoundtag1.merge(compoundtag);", update)
    require("returnsetupBlockEntity(stack,blockentity);", update)
    require("}else{BlockEntitybaseEntity=level.getBlockEntity(pos);returnsetupBlockEntity(stack,baseEntity);}", update)
    condition = re.search(r"if\((!?)compoundtag1\.equals\(compoundtag2\)\)\{blockentity\.loadCustomOnly", update)
    if condition is None:
        raise ValueError("Review EnergyBlockItem NBT merge condition")
    require("if(stack.has(DataComponentInit.ENERGY))energyBlockEntity.getEnergyStorage().setEnergy(stack.get(DataComponentInit.ENERGY));",setup)
    require("this.energy=energy;", method(storage,"setEnergy"))
    require("this.energy=0;", method(storage,"SGJourneyEnergy"))
    require("tag.putLong(ENERGY,energyStorage.getTrueEnergyStored());", method(energy_block,"saveAdditional"))
    require("tag.put(INVENTORY,itemStackHandler.serializeNBT(registries));", method(entity,"saveAdditional"))
    require("tag.putInt(REACTION_PROGRESS,reactionProgress);", method(entity,"saveAdditional"))
    require("itemStackHandler.deserializeNBT(registries,tag.getCompound(INVENTORY));", method(entity,"loadAdditional"))
    require("privateintreactionProgress=0;", re.sub(r"\s+", "", entity))
    slots = re.search(r"returnnewItemStackHandler\((\d+)\)", method(entity,"createHandler"))
    if slots is None or int(slots[1]) != 1:
        raise ValueError("Review generator fuel slot layout")
    accept = "changed" if condition[1] else "!changed"
    return [f"const SAVED_ENERGY: &str = {json.dumps(key('ENERGY', energy_block))};",
            f"const ROD_INVENTORY: &str = {json.dumps(key('INVENTORY', entity))};",
            f"const ROD_SLOTS: i32 = {slots[1]};",
            f"fn setup_after_java_merge(changed: bool) -> bool {{ {accept} }}"]
