"""Convert InventoryUtil.dumpIfPossible and validate both Java destination handlers."""
import re

from stage_machine_harvest import method
from stage_mesh import source


def generate(common):
    utility=source(common/"misc/InventoryUtil.java")
    body=method(utility,"dumpIfPossible")
    match=re.fullmatch(r"ItemStackstack=from\.extractItem\(fromSlot,(\d+),true\);"
        r"if\(to\.insertItem\(toSlot,stack,true\)\.isEmpty\(\)\)\{"
        r"from\.extractItem\(fromSlot,\1,false\);to\.insertItem\(toSlot,stack,false\);\}",body)
    if not match or not int(match[1]):
        raise ValueError("Review Java simulated container dump and extraction count")
    for family, creator in [("AbstractCrystallizerEntity","createOutputHandler"),("AbstractLiquidizerEntity","createFluidItemHandler")]:
        java=source(common/"block_entities/tech"/(family+".java"))
        declaration=re.search(r'\bprivate\s+ItemStackHandler\s+'+creator+r'\(',java)
        handler=method(java[declaration.start():],creator)
        if ("returnstack.getCapability(Capabilities.FluidHandler.ITEM)!=null;" not in handler or
            "if(!isItemValid(slot,stack))returnstack;returnsuper.insertItem(slot,stack,simulate);" not in handler):
            raise ValueError("Review destination container slot validation in "+family)
        if family=="AbstractLiquidizerEntity":
            limit=re.search(r"getSlotLimit\(intslot\)\{returninput\?\d+:(\d+);\}",handler)
            if not limit or int(limit[1]) != 64:
                raise ValueError("Review liquidizer output limit against the basic NeoForge handler")
        elif "getSlotLimit(" in handler:
            raise ValueError("Review crystallizer output handler limit")
    return f"""pub(super) fn dump_counts(source:u32, destination:u32, maximum:u32, accepts_fluid_items:bool) -> Option<(u32,u32)> {{
    let moved=source.min({match[1]});
    let total=destination.checked_add(moved)?;
    (accepts_fluid_items && moved>0 && total<=maximum.min({limit[1]})).then_some((source-moved,total))
}}
"""
