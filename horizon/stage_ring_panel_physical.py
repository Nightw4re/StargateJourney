"""Read the Goa'uld panel's physical placement and original single player drop."""
import json
import re
from stage_assets import write_json
from stage_machine_harvest import method
from stage_mesh import source


def rules(controller, panel, registry):
    placement = method(controller, "getStateForPlacement")
    expected = ("BlockStateblockstate=this.defaultBlockState();LevelReaderlevelreader=context.getLevel();"
                "BlockPosblockpos=context.getClickedPos();Direction[]adirection=context.getNearestLookingDirections();"
                "for(Directiondirection:adirection){if(direction.getAxis().isHorizontal()){"
                "blockstate=blockstate.setValue(FACING,direction.getOpposite());"
                "if(blockstate.canSurvive(levelreader,blockpos))returnblockstate;}}returnnull;")
    survival = method(controller, "canSurvive")
    if placement != expected or survival != (
            "Directiondirection=state.getValue(FACING);BlockPosblockpos=pos.relative(direction.getOpposite());"
            "BlockStateblockstate=reader.getBlockState(blockpos);returnblockstate.isFaceSturdy(reader,blockpos,direction);"):
        raise ValueError("Unsupported Java transporter controller facing or support rule")
    if method(controller,"onRemove") != (
            "if(level.isClientSide())return;if(oldState.getBlock()!=newState.getBlock()){"
            "BlockEntityblockEntity=level.getBlockEntity(pos);if(blockEntityinstanceofTransporterControllerEntitytransporterController)"
            "transporterController.transporterCache.clearTwoWays();}super.onRemove(oldState,level,pos,newState,isMoving);"):
        raise ValueError("Unsupported Java controller cache removal")
    drop = re.fullmatch(
        r"BlockEntityblockentity=level.getBlockEntity\(pos\);if\(blockentityinstanceofGoauldRingPanelEntity\)\{"
        r"if\(!level.isClientSide\(\)&&!player.isCreative\(\)\)\{"
        r"ItemStackitemstack=newItemStack\(BlockInit\.(\w+)\.get\(\)\);"
        r"blockentity.saveToItem\(itemstack,level.registryAccess\(\)\);"
        r"ItemEntityitementity=newItemEntity\(level,\(double\)pos.getX\(\)\+([\d.]+)D,"
        r"\(double\)pos.getY\(\)\+([\d.]+)D,\(double\)pos.getZ\(\)\+([\d.]+)D,itemstack\);"
        r"itementity.setDefaultPickUpDelay\(\);level.addFreshEntity\(itementity\);\}\}"
        r"returnsuper.playerWillDestroy\(level,pos,state,player\);", method(panel,"playerWillDestroy"))
    if not drop:
        raise ValueError("Unsupported Java ring panel harvest or saved item data")
    pattern = (r"\b" + re.escape(drop[1]) + r'\s*=\s*registerTransporterControllerBlock\("([^"]+)",'
               r"\s*\(\)\s*->\s*new GoauldRingPanelBlock\(")
    identifier = re.search(pattern,registry)
    if not identifier:
        raise ValueError("Ring panel drop and registration disagree")
    return identifier[1], [float(n) for n in drop.groups()[1:]]


def item_components(registry, name):
    registration = re.search(r'registerTransporterControllerBlock\("' + re.escape(name) + r'",[^;]+Rarity\.(\w+)\);', registry)
    factory = method(registry, "registerTransporterControllerBlock")
    limit = re.fullmatch(r"DeferredBlock<T>toReturn=BLOCKS.register\(name,block\);"
                         r"registerTransporterControllerItem\(name,toReturn,rarity,(\d+)\);returntoReturn;", factory)
    if not registration or not limit or method(registry,"registerTransporterControllerItem") != (
            "returnItemInit.ITEMS.register(name,()->newTransporterControllerItem(block.get(),"
            "newItem.Properties().rarity(rarity).stacksTo(stacksTo)));"):
        raise ValueError("Unsupported Java ring panel block item registration")
    return {"minecraft:rarity":registration[1].lower(),"minecraft:max_stack_size":int(limit[1])}


def generate(stage, java, assets):
    folder = java/"common/blocks/transporter_controller"
    registry = source(java/"common/init/BlockInit.java")
    name, offsets = rules(source(folder/"TransporterControllerBlock.java"), source(folder/"GoauldRingPanelBlock.java"), registry)
    components = item_components(registry,name)
    namespace = assets.name
    if (assets.parents[1]/"data"/namespace/"loot_table/blocks"/(name+".json")).exists():
        raise ValueError("Review original panel loot table alongside playerWillDestroy")
    block = stage/"data"/namespace/"horizon/block"/(name+".json")
    if block.is_file():
        definition = json.loads(block.read_text(encoding="utf-8"))
        definition.setdefault("components",{}).update(components)
        write_json(block,definition)
    # Java's explicit ItemEntity is the whole panel drop. Preserve any independent mod loot hooks.
    write_json(stage/"data"/namespace/"loot_table/blocks"/(name+".json"), {"type":"minecraft:block","pools":[]})
    (stage/"src/ring_panel_physical_generated.rs").write_text(
        f"const ID: &str = {json.dumps(namespace+':'+name)};\nconst DROP_OFFSET: [f64;3] = {json.dumps(offsets)};\n", encoding="utf-8")
    return {"block":namespace+":"+name,"item_components":components,"survival_drop":"one saved stack, including wrong tool","drop_offset":offsets,
            "support":"full supporting face, opposite facing","placement":"nearest horizontal supporting face for players",
            "non_player_placement":"Third-party place-as-player integrations have no player ItemPart.use_on snapshot"}
