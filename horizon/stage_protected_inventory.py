"""Read the registered NeoForge item capabilities exposed by ring-platform and panel inventories."""
import re

from stage_mesh import source
from stage_machine_harvest import method


def stage_inventory(java,schema,entities,blocks,registry):
    from stage_protected_explosions import parents
    mod=source(java/"StargateJourney.java")
    caps=re.findall(r'event.registerBlockEntity\(Capabilities.ItemHandler.BLOCK,\s*BlockEntityInit\.(\w+)\.get\(\),\s*'
        r'(?:(\w+)::getEnergyItemHandler|\(blockEntity,\s*direction\)\s*->\s*blockEntity.getEnergyItemHandler\(\))\);',mod)
    if not caps:raise ValueError("No registered energy inventory capabilities")
    ns=re.search(r'\bMODID\s*=\s*"([^"]+)"',mod)[1]
    identifiers=[]
    limits=set()
    options=set()
    for field,owner in caps:
        definition=re.search(rf'\b{re.escape(field)}\s*=\s*BLOCK_ENTITIES\.register\([^;]*?Builder\.of\((\w+)::new,\s*BlockInit\.(\w+)\.get\(\)\)\.build',registry)
        if not definition:raise ValueError(f"Review original energy inventory owner {field}")
        cls,block=definition.groups()
        tree=list(parents(cls,entities))
        if owner and owner not in {cls,*(parent for parent,_,_ in tree)}:raise ValueError(f"Changed registered provider parent {owner}")
        provider=next((c for _,_,c in tree if re.search(r'\bIItemHandler\s+getEnergyItemHandler\(',c)),None)
        constructor=next((c for _,_,c in tree if re.search(r'\bItemStackHandler\s+createEnergyItemHandler\(',c)),None)
        if provider is None or constructor is None:raise ValueError(f"Missing original energy inventory for {field}")
        rule=re.fullmatch(r'if\(!isProtected\(\)\|\|CommonPermissionConfig\.(\w+).get\(\)\)returnlazyEnergyItemHandler.get\(\);returnnull;',method(provider,"getEnergyItemHandler"))
        if not rule:raise ValueError("Changed protection of energy inventory")
        options.add(schema.reference("CommonPermissionConfig",rule[1]))
        factory=method(constructor,"createEnergyItemHandler")
        limit=re.search(r'publicintgetSlotLimit\(intslot\)\{return(\d+);\}',factory)
        if not (factory.startswith("returnnewItemStackHandler(1){") and limit
                and "returnstack.getCapability(Capabilities.EnergyStorage.ITEM)!=null;" in factory
                and "if(!isItemValid(slot,stack))returnstack;returnsuper.insertItem(slot,stack,simulate);" in factory):
            raise ValueError("Changed energy inventory slot count, validator, or item limit")
        limits.add(int(limit[1]))
        item=re.search(rf'\b{block}\s*=\s*[\w.]+\("([^"]+)"',blocks)[1]
        identifiers.append(ns+":"+item)
    if len(limits)!=1 or len(options)!=1:raise ValueError("Original ring energy inventories no longer have one shared policy")
    return sorted(identifiers),options.pop(),limits.pop()
