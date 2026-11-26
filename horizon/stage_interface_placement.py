"""Bind InterfaceBlockItem.setupBlockEntity to the original data components and saved fields."""
import json
import re

from stage_machine_harvest import method
from stage_mesh import source


def bindings(common, namespace):
    item = source(common/"items/blocks/InterfaceBlockItem.java")
    parent = source(common/"items/blocks/EnergyBlockItem.java")
    data = source(common/"init/DataComponentInit.java")
    registry = source(common/"init/BlockInit.java")
    interface = source(common/"block_entities/tech_interface/AbstractInterfaceEntity.java")
    energy = source(common/"block_entities/tech/EnergyBlockEntity.java")
    setters = {"getEnergyStorage().setEnergy": (energy,"ENERGY"), "setEnergyTarget": (interface,"ENERGY_TARGET")}
    setup = method(item, "setupBlockEntity")
    guard = "if(baseEntityinstanceofAbstractInterfaceEntityinterfaceEntity){"
    tail = "returntrue;}returnfalse;"
    if not setup.startswith(guard) or not setup.endswith(tail):
        raise ValueError("Review Java interface item placement guard")
    body = setup[len(guard):-len(tail)]
    pairs = []
    while body:
        m=re.match(r"if\(stack\.has\(DataComponentInit\.(\w+)\)\)interfaceEntity\.(getEnergyStorage\(\)\.setEnergy|setEnergyTarget)\(stack\.get\(DataComponentInit\.\1\)\);",body)
        if not m:raise ValueError("Review Java interface item placement setter")
        cls, field = setters[m[2]]
        component = re.search(rf'\b{m[1]}\s*=\s*register\("([^"]+)",\s*builder\s*->\s*builder\.persistent\(Codec\.LONG\)',data)
        nbt = re.search(rf'\bString\s+{field}\s*=\s*"([^"]+)"',cls)
        if not component or not nbt: raise ValueError("Review interface placement field binding")
        pairs.append((namespace+":"+component[1],nbt[1]))
        body=body[m.end():]
    update=method(parent,"updateBlockEntityTag")
    if (not pairs or "returnsetupBlockEntity(stack,baseEntity);" not in update
        or "compoundtag1.merge(compoundtag);if(!compoundtag1.equals(compoundtag2))" not in update
        or "newInterfaceBlockItem(" not in re.sub(r"\s+","",registry)
        or method(interface,"setEnergyTarget")!="this.energyTarget=energyTarget;"
        or "this.energy=energy;" not in method(source(common/"capabilities/SGJourneyEnergy.java"),"setEnergy")
        or "tag.putLong(ENERGY_TARGET,energyTarget);" not in method(interface,"saveAdditional")
        or "tag.putLong(ENERGY,energyStorage.getTrueEnergyStored());" not in method(energy,"saveAdditional")):
        raise ValueError("Review Java interface setup after block entity data merge")
    return "const ITEM_PLACEMENT_FIELDS:&[(&str,&str)]=&["+",".join(
        "("+json.dumps(component)+","+json.dumps(nbt)+")" for component,nbt in pairs)+"];\n"
