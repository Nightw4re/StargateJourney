"""Stage the registered naquadah generators and their rod from original Java."""
import argparse
import json
import re
import shutil
from pathlib import Path
import stage_generator_cores
import stage_generator_ports
import stage_generator_placement
from stage_machine_harvest import direct_harvest_only, method
from stage_mesh import source
from stage_assets import write_json, stage_translations


def match(pattern,text):
    value=re.search(pattern,text,re.S)
    if not value: raise ValueError("Unsupported Java generator source: " + pattern[:96])
    return value


def config_settings(config):
    setting = r'\b(\w+)\s*=\s*server\b(?:(?!;).)*?\.defineInRange\("server\.([^"]+)",\s*([\d_]+)L?,\s*([\d_]+)L?,\s*(Integer\.MAX_VALUE|Long\.MAX_VALUE|[\d_]+L?)\);'
    limits = {"Integer.MAX_VALUE": 2**31 - 1, "Long.MAX_VALUE": 2**63 - 1}
    def number(value):
        return limits[value] if value in limits else int(value.rstrip("L").replace("_", ""))
    return {name: (key, number(default), number(low), number(high))
            for name, key, default, low, high in re.findall(setting, config, re.S)}


def import_generator_config(config, original, destination):
    try:
        import tomllib as toml
    except ModuleNotFoundError:
        import tomli as toml
    bounds = {key: (low, high) for key, _, low, high in config_settings(config).values()}
    with original.open("rb") as stream:
        server = toml.load(stream).get("server", {})
    if not isinstance(server, dict):
        raise ValueError("Expected a NeoForge [server] configuration table")
    fields = {key: server[key] for key in sorted(bounds.keys() & server.keys())}
    if not fields:
        raise ValueError("No supported generator settings in the NeoForge configuration")
    for key, value in fields.items():
        low, high = bounds[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"server.{key} must be an integer from {low} to {high}")
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("sgjourney-generator-settings-v1\n")
        for key, value in fields.items():
            stream.write(f"{key}\t{value}\n")


def stage(root, pack, entity_override=None):
    java=root/"src/main/java/net/povstalec/sgjourney"
    assets=root/"src/main/resources/assets/sgjourney"
    common=java/"common"
    block=source(common/"blocks/tech/NaquadahGeneratorBlock.java")
    entity=source(entity_override or common/"block_entities/tech/NaquadahGeneratorEntity.java")
    rod=source(common/"items/NaquadahFuelRodItem.java")
    core=source(common/"items/energy_cores/NaquadahGeneratorCoreItem.java")
    config=source(common/"config/CommonNaquadahGeneratorConfig.java")
    registry=source(common/"init/BlockEntityInit.java")
    blocks=source(common/"init/BlockInit.java")
    items=source(common/"init/ItemInit.java")
    components=source(common/"init/DataComponentInit.java")
    caps=source(java/"StargateJourney.java")
    menu=source(common/"menu/NaquadahGeneratorMenu.java")
    screen=source(java/"client/screens/NaquadahGeneratorScreen.java")
    settings = config_settings(config)
    def setting(key):
        return settings[key][1]
    def rust_setting(name, rust_type="i64"):
        key, default, low, high = settings[name]
        if not 1 <= low <= default <= high <= (2**31 - 1 if rust_type == "i32" else 2**63 - 1):
            raise ValueError(f"Unsupported bounds for Java configuration key {key}")
        return f"Setting {{ key: {json.dumps(key)}, default: {default}, min: {low}, max: {high} }}"
    def item(field):
        return "sgjourney:"+match(r'\b'+field+r'\s*=\s*ITEMS\.register\("([^"]+)"',items)[1]
    def component(field):
        return "sgjourney:"+match(r'\b'+field+r'\s*=\s*register\("([^"]+)"',components)[1]
    def java_text(field,code):
        return match(r'\b'+field+r'\s*=\s*"([^"]+)"',code)[1]
    def field_setting(getter):
        return match(r'return(?:CommonNaquadahGeneratorConfig|SyncedConfig|CommonDHDConfig)\.(\w+)\.get\(\);',getter)[1]
    bind = r'MachineProgressRules\.generatorAction\(isActive\(\),hasNaquadah\(\),reactionProgress,getReactionTime\(\),MachineProgressRules\.generatorCanStore\(energyStorage.getTrueEnergyStored\(\),getEnergyCapacity\(\),energyStorage.canReceive\(getEnergyPerTick\(\)\)\)\)'
    match(bind,method(entity,"doReaction"))
    match(r'if\(action==1&&NaquadahFuelRodItem.depleteFuel\(this.itemStackHandler.getStackInSlot\(0\)\)\)progressReaction\(\);elseif\(action==2\)progressReaction\(\);elseif\(action==3\)reactionProgress=0;',method(entity,"doReaction"))
    if method(entity,"progressReaction")!="this.generateEnergy(getEnergyPerTick());this.reactionProgress++;":
        raise ValueError("Changed Java generator reaction side effects")
    capability = "".join(source(common/"capabilities/SGJourneyEnergy.java").split())
    if ("booleancanReceive(longreceivedEnergy){returnEnergyRules.generationFits("
            "EnergyRules.generationTotal(energy,receivedEnergy),getTrueMaxEnergyStored());}") not in capability:
        raise ValueError("Changed Java generator capacity rule")
    energy_block = source(common/"block_entities/tech/EnergyBlockEntity.java")
    if method(energy_block, "generateEnergy") != (
            "longmoreEnergy=EnergyRules.generationTotal(energyStorage.getTrueEnergyStored(),energyGenerated);"
            "if(EnergyRules.generationFits(moreEnergy,this.getEnergyCapacity()))this.energyStorage.setEnergy(moreEnergy);"):
        raise ValueError("Changed Java generator storage rule")
    device_orientations = set()
    # The Java inventory belongs to the block entity's private ItemStackHandler.
    # Only playerWillDestroy saves it to an item. Reject changed blast/loot callbacks.
    direct_harvest_only(block, "NaquadahGeneratorBlock")
    available=[]
    device_settings = {}
    for ent,variant,field in re.findall(r'BLOCK_ENTITIES\.register\("([^"]+)",\s*\(\)\s*->\s*BlockEntityType\.Builder\.of\(NaquadahGeneratorEntity\.(\w+)::new,\s*BlockInit\.(\w+)\.get\(\)', registry):
        registration = match(r'\b' + field + r'\s*=\s*registerEnergyBlock\("([^"]+)",\s*\(\)\s*->\s*new\s+(\w+)\(', blocks)
        key, block_type = registration.groups()
        subclass = source(common / "blocks/tech" / (block_type + ".java"))
        if not re.search(r"\bclass\s+" + block_type + r"\s+extends\s+NaquadahGeneratorBlock\b", subclass):
            raise ValueError(f"Review registered generator block superclass for {key}")
        if re.search(r"\bplayerWillDestroy\s*\(", subclass):
            raise ValueError(f"Review generator harvest override in {block_type}")
        direct_harvest_only(subclass, block_type)
        pose_cases = set(re.findall(r"case([A-Z]+_[A-Z]+)->", method(subclass, "getShape")))
        if not pose_cases or (device_orientations and device_orientations != pose_cases):
            raise ValueError(f"Review FrontAndTop shape states on {key}")
        device_orientations = pose_cases
        cls=entity.split("class "+variant+" extends NaquadahGeneratorEntity",1)[1].split("public static class",1)[0]
        fields = [field_setting(method(cls, getter)) for getter in
                  ("getReactionTime", "getEnergyPerTick", "getEnergyCapacity", "getMaxEnergyExtract")]
        values = [setting(name) for name in fields]
        device_settings[key] = fields
        if method(cls,"getMaxEnergyReceive")!="return0;":
            raise ValueError("Java generator now receives energy")
        exposed=[bool(re.search(re.escape(cap)+r",\s*BlockEntityInit\."+field+r"\.get\(\)",caps))
                 for cap in ("Capabilities.EnergyStorage.BLOCK","Capabilities.ItemHandler.BLOCK")]
        available.append(("sgjourney:"+key,"sgjourney:"+ent,*values,*exposed))
    if not available:raise ValueError("No registered Java generators")
    texture=match(r'sgjourneyLocation\("textures/([^"]+)\.png"\)',screen)[1]
    file=pack/"assets/sgjourney/textures"/(texture+".png")
    file.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(assets/"textures"/(texture+".png"),file)
    fuel_field, max_key=match(r"returnstack.getOrDefault\(DataComponentInit\.(\w+),CommonNaquadahGeneratorConfig\.(\w+).get\(\)\);",method(rod,"getFuel")).groups()
    progress_field,core_default=match(r'returnenergyCore.getOrDefault\(DataComponentInit\.(\w+),(\d+)L\);',method(core,"reactionProgress")).groups()
    meter=match(r'returnMath.round\(([\d.]+)F\*\(float\)getFuel\(stack\)/getMaxFuel\(\)\);',method(rod,"getBarWidth"))[1]
    hue=match(r'returnMth.hsvToRgb\(f/([\d.]+)F,1.0F,1.0F\);',method(rod,"getBarColor"))[1]
    if method(rod,"depleteFuel")!="intfuel=getFuel(stack);if(fuel>0){fuel--;stack.set(DataComponentInit."+fuel_field+",fuel);returntrue;}returnfalse;":
        raise ValueError("Changed NaquadahFuelRodItem consumption")
    line = match(r'if\(tooltipFlag.isAdvanced\(\)\).*?Component.translatable\("([^"]+)"\).*?\.withStyle\(ChatFormatting\.(\w+)\)',rod)
    title=match(r'Component\.translatable\("(screen\.[^"]+)"\)',block)[1]
    core_rules,core_labels=stage_generator_cores.generate(common,registry,match,item,component,field_setting)
    stage_translations(assets,pack/"assets/sgjourney",[line[1],title,*core_labels])
    slot=match(r'new SlotItemHandler\(handler,\s*0,\s*(\d+),\s*(\d+)\)',menu).groups()
    inv=match(r'addPlayerInventory\(inventory,\s*(\d+),\s*(\d+)\)',menu).groups()
    gauges=[]
    for kind in ("Progress","Energy"):
        xy=match(r'this\.render'+kind+r'\(graphics,\s*x \+ (\d+),\s*y \+ (\d+)\);',screen).groups()
        code=method(screen,"render"+kind)
        width=match(r'Math.round\((\d+)\*percentage\)',code)[1]
        uvh=match(r'graphics.blit\(TEXTURE,x,y,(\d+),(\d+),actual,(\d+)\)',code).groups()
        gauges.append([float(v) for v in (*xy,uvh[0],uvh[1],width,uvh[2])])
    expected_drop=("BlockEntityblockentity=level.getBlockEntity(pos);if(blockentityinstanceofNaquadahGeneratorEntity){"
                   "if(!level.isClientSide()&&!player.isCreative()){ItemStackitemstack=newItemStack(asItem());"
                   "blockentity.saveToItem(itemstack,level.registryAccess());ItemEntityitementity=newItemEntity(level,"
                   "(double)pos.getX()+0.5D,(double)pos.getY()+0.5D,(double)pos.getZ()+0.5D,itemstack);"
                   "itementity.setDefaultPickUpDelay();level.addFreshEntity(itementity);}}returnsuper.playerWillDestroy(level,pos,state,player);")
    if method(block,"playerWillDestroy")!=expected_drop: raise ValueError("Changed Java saved generator harvest")
    placement=method(block,"getStateForPlacement")
    if "if(clickedDirection.getAxis()==Direction.Axis.Y)lookingDirection=context.getHorizontalDirection().getOpposite();elselookingDirection=Direction.UP;" not in placement or (
            "FrontAndTop.fromFrontAndTop(clickedDirection,lookingDirection)" not in placement):
        raise ValueError("Changed original generator placement")
    if "if(player.isShiftKeyDown()){if(state.getValue(ACTIVE))level.setBlock(pos,state.setValue(ACTIVE,false),3);elselevel.setBlock(pos,state.setValue(ACTIVE,true),3);}" not in method(block,"useWithoutItem"):
        raise ValueError("Changed Java generator switch")
    constants={"ROD":item("NAQUADAH_FUEL_ROD"),"CORE":item("NAQUADAH_GENERATOR_CORE"),"FUEL":component(fuel_field),
               "CORE_PROGRESS":component(progress_field),"PROGRESS":java_text("REACTION_PROGRESS",entity),
               "TITLE":title,"GUI":"sgjourney:"+texture,"FUEL_LABEL":line[1],"FUEL_COLOR":line[2].lower()}
    out=[f"const {name}: &str = {json.dumps(value)};" for name,value in constants.items()]
    ports, order = stage_generator_ports.table(entity, device_orientations)
    out.extend(stage_generator_placement.generate(common, entity, energy_block, blocks,
                                                 source(common / "capabilities/SGJourneyEnergy.java"), java_text))
    out.extend(core_rules)
    out.extend([f"const ROD_FUEL: Setting = {rust_setting(max_key, 'i32')};",f"const CORE_DEFAULT:i64={int(core_default)};",
                f"const CORE_MAX:i64={setting(field_setting(method(core,'getMaxReactionProgress')))};",
                f"const BAR:f32={meter};",f"const HUE:f32={hue};",f"const ROD_SLOT:[f32;2]={list(map(float,slot))};",
                f"const INVENTORY:[f32;2]={list(map(float,inv))};",f"const GAUGES:[[f32;6];2]={gauges};",
                stage_generator_ports.rust(ports),
                "const DEVICES:&[Device]=&["])
    for key,ent,period,rate,cap,limit,fe,slots in available:
        period_key, rate_key, capacity_key, limit_key = device_settings[key.split(":")[1]]
        out.append(f'Device{{id:{json.dumps(key)},entity:{json.dumps(ent)},period:{rust_setting(period_key)},rate:{rust_setting(rate_key)},capacity:{rust_setting(capacity_key)},limit:{rust_setting(limit_key)},external_fe:{str(fe).lower()},external_items:{str(slots).lower()}}},')
        loot="data/sgjourney/loot_table/blocks/"+key.split(":")[1]+".json"
        if (root/"src/main/resources"/loot).is_file():raise ValueError("Review generator playerWillDestroy alongside its loot")
        write_json(pack/loot,{"type":"minecraft:block","pools":[]})
        write_json(pack/"data/sgjourney/horizon/menu"/(key.split(":")[1]+".json"),{"slots":1,"data_slots":14})
    (pack/"src").mkdir(parents=True,exist_ok=True)
    (pack/"src/naquadah_generators_generated.rs").write_text("\n".join(out+["];",""]),encoding="utf-8")
    return {"devices":available,"fuel_rod":constants["ROD"],"action_rules":"MachineProgressRules.generatorAction","gui":texture,
            "explosion_removal_without_inventory_spill": [device[0] for device in available],
            "placement": {"java_item": "EnergyBlockItem.Getter", "inventory": java_text("INVENTORY", entity),
                          "energy": java_text("ENERGY", energy_block), "progress": java_text("REACTION_PROGRESS", entity)},
            "output_order":order,"oriented_energy_ports":ports,"dhd_cores":["naquadah_generator_core","fusion_core"],
            "world_settings": {key: [low, high] for key, _, low, high in settings.values()},
            "sdk_gaps":["The reactor cannot transfer items through automation in either engine. A third-party capability query can distinguish them: Horizon block_capability_covers registers ITEMS for every default block container even with empty inputs/outputs, while Java omits the reactor handler. The pinned entity.item_slot API needs that container for the manual fuel slot."]}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--import-config", type=Path)
    parser.add_argument("--settings-output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.import_config or args.settings_output:
        if not (args.import_config and args.settings_output) or args.stage or args.report:
            parser.error("Use --import-config and --settings-output together, separately from staging.")
        config = root / "src/main/java/net/povstalec/sgjourney/common/config/CommonNaquadahGeneratorConfig.java"
        import_generator_config(source(config), args.import_config, args.settings_output)
    else:
        if not (args.stage and args.report):
            parser.error("Staging requires --stage and --report.")
        report = json.loads(args.report.read_text(encoding="utf-8"))
        report["naquadah_generators"] = stage(root, args.stage)
        write_json(args.report, report)
