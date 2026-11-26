"""Read the active battery registry, slots, limits, and screen directly from Java."""
import json
import re
import shutil

from stage_assets import stage_translations
from stage_mesh import source


def quick_move_slots(menu, inventory, method):
    """Read which of the displayed battery slots the inherited quick move can reach."""
    if not re.search(r'class\s+BatteryMenu\s+extends\s+InventoryMenu\s*<', menu):
        raise ValueError("BatteryMenu changed superclass")
    for name in ("quickMoveStack", "moveItemStackToBlockEntity", "isBlockEntitySlot",
                 "blockEntityInventorySlotCount", "isPlayerInventorySlot", "addBlockEntitySlot"):
        if re.search(r'\b' + name + r'\s*\([^;{}]*\)\s*\{', menu):
            raise ValueError(f"BatteryMenu overrides {name}")
    count = re.search(r'private\s+int\s+blockEntityInventorySlotCount\s*=\s*(\d+)\s*;', inventory)
    if not count or method(inventory, "addBlockEntitySlot") != "this.blockEntityInventorySlotCount++;returnthis.addSlot(slot);":
        raise ValueError("InventoryMenu slot registration changed")
    if method(inventory, "blockEntityInventorySlotCount") != "returnblockEntityInventorySlotCount;":
        raise ValueError("InventoryMenu slot count changed")
    source = re.sub(r"\s+", "", inventory)
    for rule in ("returnindex<BLOCK_ENTITY_INVENTORY_FIRST_SLOT_INDEX+blockEntityInventorySlotCount();",
                 "returnmoveItemStackToBlockEntity(sourceStack,0,blockEntityInventorySlotCount(),false);",
                 "if(isPlayerInventorySlot(index)){if(!moveItemStackToBlockEntity(sourceStack))returnItemStack.EMPTY;}"
                 "elseif(isBlockEntitySlot(index)){if(!moveItemStackToPlayerInventory(sourceStack))returnItemStack.EMPTY;}"):
        if rule not in source:
            raise ValueError("InventoryMenu inherited quick move changed")
    slots = int(count[1]) + len(re.findall(r'\baddBlockEntitySlot\s*\(', menu))
    if slots:
        raise ValueError("BatteryMenu now has reachable quick-move slots; verify new routing")
    return slots


def stage(java, resources, pack, method):
    common = java/"common"
    registry = source(common/"init/BlockInit.java")
    entity = source(common/"block_entities/tech/BatteryBlockEntity.java")
    block = source(common/"blocks/tech/BatteryBlock.java")
    items = source(common/"init/ItemInit.java")
    menu = source(common/"menu/BatteryMenu.java")
    screen = source(java/"client/screens/BatteryScreen.java")
    main = source(java/"StargateJourney.java")
    from stage_battery_settings import generate, schemas
    settings, common_keys, _ = schemas(common)
    def match(pattern, text):
        result = re.search(pattern,text,re.S)
        if not result:
            raise ValueError(f"Unrecognized Java battery rule: {pattern}")
        return result
    reg = match(r'(\w+)\s*=\s*registerEnergyBlock\("([^"]+)",\s*\(\) -> new BatteryBlock\.(\w+)\([^;]*?\(\) -> CommonTechConfig\.(\w+)\.get\(\)',registry)
    field, name, variant, capacity_key = reg.groups()
    if name != match(rf'{field}\s*=\s*BLOCK_ENTITIES.register\("([^"]+)",\s*\(\) -> BlockEntityType.Builder.of\(BatteryBlockEntity.{variant}::new, BlockInit.{field}.get\(\)',source(common/"init/BlockEntityInit.java"))[1]:
        raise ValueError("Unmatched battery block and entity registrations")
    if re.search(r'new BatteryItem\(',items):
        raise ValueError("Newly enabled portable battery needs its item registry and capability")
    if method(block,"getStateForPlacement") != "returnthis.defaultBlockState().setValue(FACING,context.getNearestLookingDirection());":
        raise ValueError("Review Java battery placement")
    tick=method(entity,"tick")
    slots=match(r'if\(level.isClientSide\(\)\)return;battery.extractItemEnergy\(battery.itemHandler.getStackInSlot\((\d+)\)\);battery.fillItemEnergy\(battery.itemHandler.getStackInSlot\((\d+)\)\);battery.updateClient\(\);',tick).groups()
    poss = re.findall(r'new SlotItemHandler\(itemHandler, (\d+), (\d+), (\d+)\)',menu)
    move_slots = quick_move_slots(menu, source(common/"menu/InventoryMenu.java"), method)
    size = int(match(r'new ItemStackHandler\((\d+)\)',entity)[1])
    if [int(s) for s,*_ in poss] != list(range(size)) or size!=2 or not re.fullmatch(r"return\d+;",method(entity,"getSlotLimit")):
        raise ValueError("Unsupported battery slot definitions")
    slot_limit=int(re.fullmatch(r"return(\d+);",method(entity,"getSlotLimit"))[1])
    if not 0 < slot_limit <= 2**31-1:raise ValueError("Invalid Java battery slot limit")
    valid = method(entity,"isItemValid")
    if valid!="returnstack.getCapability(Capabilities.EnergyStorage.ITEM)!=null;":
        raise ValueError("Changed Java battery slot predicate")
    caps=[]
    for targets in re.findall(r'event.registerItem\(Capabilities.EnergyStorage.ITEM,[^;]*?stack\),\s*([^;]+)\);',main):
        for item in re.findall(r'ItemInit\.(\w+)',targets):
            id=match(rf'\b{item}\s*=\s*[^;]*?(?:register\w*|register)\("([^"]+)"',items)[1]
            caps.append("sgjourney:"+id)
    if not caps or f'BlockEntityInit.{field}.get(), EnergyBlockEntity::getEnergyHandler' not in main:
        raise ValueError("Missing Java battery capabilities")
    original = source(common/"block_entities/tech/EnergyBlockEntity.java")
    zpm=str(bool(settings.rows[common_keys["ZPM"]][1])).lower()
    if method(block,"playerWillDestroy").replace("BatteryBlockEntity","AbstractLiquidizerEntity")!=method(source(common/"blocks/tech/AbstractLiquidizerBlock.java"),"playerWillDestroy"):
        raise ValueError("Changed battery player harvest")
    if method(block.split("class "+variant+" extends BatteryBlock")[1],"getDroppedBlock")!=f"returnBlockInit.{field}.get();":
        raise ValueError("Battery drops a different kind of block")
    block_item = source(common/"items/blocks/EnergyBlockItem.java")
    if method(original, "isCorrectEnergySide") != "returntrue;":
        raise ValueError("Battery energy faces changed")
    setup = method(block_item, "setupBlockEntity")
    if "if(stack.has(DataComponentInit.ENERGY))energyBlockEntity.getEnergyStorage().setEnergy(stack.get(DataComponentInit.ENERGY));" not in setup:
        raise ValueError("Battery placement energy priority changed")
    if method(block_item, "isBarVisible") != "returngetEnergy(stack)>0;":
        raise ValueError("Battery charge indicator changed")
    bar_width = match(r'returnMath\.round\(([\d.]+)F\*\(float\)getEnergy\(stack\)/getCapacity\(\)\);', method(block_item,"getBarWidth"))[1]
    storage = source(common/"capabilities/SGJourneyEnergy.java")
    if (method(storage, "setEnergyNoUpdate") != "this.energy=energy;" or
        method(storage, "setEnergy") != "longoldEnergy=this.energy;this.energy=energy;onEnergyChanged(this.energy-oldEnergy,false);returnenergy;" or
        "energyStorage.setEnergyNoUpdate(tag.getLong(ENERGY));" not in method(original, "loadAdditional")):
        raise ValueError("Review raw signed Java battery energy restore")
    read = method(block_item, "getEnergy")
    if "if(blockEntityTag!=null&&blockEntityTag.contains(EnergyBlockEntity.ENERGY,Tag.TAG_LONG))returnblockEntityTag.getLong(EnergyBlockEntity.ENERGY);" not in read:
        raise ValueError("Review Java charged-block item read precedence")
    empty = match(r"returnstack\.getOrDefault\(DataComponentInit\.ENERGY,(-?\d+)L\);$", read)[1]
    texture=match(r'sgjourneyLocation\("textures/(.+?)\.png"\)',screen)[1]
    src = resources/"assets/sgjourney"
    dest = pack/"assets/sgjourney/textures"/(texture+".png")
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(src/"textures"/(texture+".png"),dest)
    inventory=match(r'addPlayerInventory\(inventory, (\d+), (\d+)\)',menu).groups()
    gauge=match(r'renderEnergy\(graphics, x \+ (\d+), y \+ (\d+)\)',screen).groups()
    gauge_size=match(r'graphics.blit\(TEXTURE, x, y \+ (\d+) - actual, (\d+), (\d+), (\d+), actual\)',screen).groups()
    hints=re.findall(r'itemHint\(graphics, TEXTURE, x \+ (\d+), y \+ (\d+), (\d+), (\d+), (\d+)\)',screen)
    cap,limit=(settings.rows[common_keys[role]][1] for role in ("CAPACITY","TRANSFER"))
    title=match(r'getDisplayName\(\)[^{}]*\{\s*return Component.translatable\("([^"]+)"\);',block)[1]
    label=match(r'Component.translatable\("([^"]+)"\)',screen)[1]
    stage_translations(src,pack/"assets/sgjourney",[label,title])
    menu_id=match(r'registerMenuType\(BatteryMenu::new, "([^"]+)"\)',source(common/"init/MenuInit.java"))[1]
    names={"BLOCK":"sgjourney:"+name, "MENU":"sgjourney:"+menu_id, "GUI":"sgjourney:"+texture,"LABEL":label,"TITLE":title}
    output="".join(f"pub const {k}:&str={json.dumps(v)};\n" for k,v in names.items())
    def point(v): return "["+",".join(str(float(n)) for n in v)+"]"
    output+=f"pub const CAPACITY:i64={cap};\npub const TRANSFER:i64={limit};\npub const ACCEPTS_ZPM:bool={zpm};\n"
    output+=f"pub const BAR_WIDTH:f32={float(bar_width)};\n"
    output+=f"pub const SLOT_LIMIT:u32={slot_limit};\n"
    output+=f"pub const QUICK_MOVE_SLOTS:usize={move_slots};\n"
    output+=f"fn item_charge(saved:Option<i64>, component:Option<i64>)->i64 {{ saved.or(component).unwrap_or({empty}) }}\n"
    output+="pub const ENERGY_ITEMS:&[&str]=&"+json.dumps(caps)+";\n"
    output+="pub const SLOT_ORDER:[u32;2]=["+ ",".join(slots)+"];\n"
    output+="pub const POS:[[f32;2];2]=["+ ",".join(point((x,y)) for _,x,y in poss)+"];\n"
    output+="pub const INVENTORY:[f32;2]="+point(inventory)+";\n"
    height,u,v,width=gauge_size
    output+="pub const GAUGE:[f32;6]="+point([*gauge,u,v,width,height])+";\n"
    output+="pub const HINTS:&[([f32;4],usize)]=&["+ ",".join(f"({point((x,y,u,v))},{slot})" for x,y,u,v,slot in hints)+"];\n"
    dest=pack/"src/battery_generated.rs"
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(output,encoding="utf8")
    generate(settings,common_keys,dest.with_name("battery_settings_generated.rs"))
    return name, {"block":"sgjourney:"+name,"capacity":cap,"transfer":limit,"slots":list(map(int,slots)),"slot_limit":slot_limit,"quick_move_slots":move_slots,"common_settings":common_keys,
                  "menu":"sgjourney:"+menu_id,"unregistered_source_classes":["BatteryItem"],
                  "deferred_external_item_filter":["BatteryMenu wraps the Java ItemStackHandler whose isItemValid queries Capabilities.EnergyStorage.ITEM on the candidate stack. Horizon MenuPart::menu_slot_rules has &dyn Host; ItemPlace::capability requires &mut dyn ServerHost. Registrar::is_item_capability_registered reports a provider registration, not whether it returns a handler for this stack. Known SGJourney FE items are accepted; actual two-way transfers already query ITEM_ENERGY transactionally."]}

