"""Read DHD reserve/acceptance and both registered energy core contracts."""
import re
import json
from stage_mesh import source
from stage_machine_harvest import method


def generate(common, registry, match, item, component, field_setting):
    configs={k:source(common/f"config/{k}.java") for k in ("CommonTechConfig","CommonDHDConfig","StargateJourneyConfig","CommonNaquadahGeneratorConfig","CommonStargateConfig","CommonZPMConfig","CommonCrystalConfig")}
    def value(config,key):
        pattern = (r'\b'+re.escape(key)+r'\s*=\s*server\b[^;]*?\.defineInRange\("server\.[^"]+",\s*([\d_]+L?)'
                   if config=="CommonCrystalConfig" else
                   r'\.define(?:InRange)?\("server\.'+re.escape(key)+r'",\s*(true|false|[\d_]+L?)')
        return match(pattern, configs[config])[1].replace("_","").rstrip("L")
    dhd=source(common/"block_entities/dhd/AbstractDHDEntity.java")
    reserve=match(r'returnenergyStorage.getTrueMaxEnergyStored\(\)\*(\d+)/(\d+);',method(dhd,"minStoredEnergy")).groups()
    if "if(energyStorage.getTrueEnergyStored()<minStoredEnergy())" not in method(dhd,"outputEnergy") or (
            "energyCore.maxGeneratedEnergy(energyStack,energyItemHandler.getStackInSlot(1))<=(energyStorage.getTrueMaxEnergyStored()-energyStorage.getTrueEnergyStored())"
            not in method(dhd,"tryStoreEnergy")):
        raise ValueError("DHD energy core acceptance changed")
    fallback=match(r'returnthis.energyTarget<0\?CommonStargateConfig\.(\w+).get\(\):this.energyTarget;',method(dhd,"getEnergyTarget"))[1]
    energy_tag=match(r'ENERGY\s*=\s*"([^"]+)"',source(common/"block_entities/tech/EnergyBlockEntity.java"))[1]
    relay=method(dhd,"tryPowerStargate")
    for expected in ("SGJourneyEnergy.energyToTarget(getEnergyTarget(),stargate.getEnergyStored(),maxEnergyTransfer())",
                     "if(InventoryUtil.stackHasEnergy(energyStack))","elseif(SyncedConfig.dhd_holds_zpm.get()&&zpmEnergy.hasEnergy())",
                     "stargate.receiveEnergy(simulatedOutputAmount,true)","energyStorage.depleteEnergy(simulatedReceiveAmount,false)"):
        if expected not in relay:raise ValueError("Changed DHD relay: "+expected)
    caps=source(common.parent/"StargateJourney.java")
    crystal=source(common/"items/crystals/EnergyCrystalItem.java")
    ids=source(common/"init/ItemInit.java")
    item_fields=[]
    crystals=[]
    for impl,fields in re.findall(r'event\.registerItem\(Capabilities\.EnergyStorage\.ITEM,\s*\(stack,\s*context\)\s*->\s*new\s+([\w.]+)\(stack\),\s*([^;]+)\);',caps):
        for key in re.findall(r'ItemInit\.(\w+)',fields):
            ident=item(key)
            item_fields.append(ident)
            if impl!="EnergyCrystalItem.Energy":continue
            cls=match(r'\b'+key+r'\s*=\s*ITEMS\.register\("[^"]+",\s*\(\)\s*->\s*new\s+(EnergyCrystalItem(?:\.\w+)?)\(',ids)[1]
            body=crystal if "." not in cls else crystal.split("class "+cls.split(".")[1]+" extends EnergyCrystalItem",1)[1]
            cap,limit=[value("CommonCrystalConfig",field_setting(method(body,k))) for k in ("getCapacity","getTransfer")]
            crystals.append(f'({json.dumps(ident)},{cap},{limit})')
    if not crystals:raise ValueError("Missing original Forge crystal FE capabilities")
    storage=crystal.split("class Energy extends SGJourneyEnergy.Item",1)[1]
    for getter,expected in (("loadEnergy","returngetEnergy(stack);"),("onEnergyChanged","stack.set(DataComponentInit.ENERGY,this.energy);")):
        if method(storage,getter)!=expected:raise ValueError("Changed Java crystal energy component")
    if method(dhd,"isCorrectEnergySide")!="returnside!=Direction.UP;" or method(dhd,"getMaxEnergyExtract")!="return0;":
        raise ValueError("Changed Java DHD energy sided access")
    bindings=[]
    for eid,cls in re.findall(r'BLOCK_ENTITIES\.register\("([^"]+)",\s*\(\)\s*->\s*BlockEntityType\.Builder\.of\((\w+DHDEntity)::new',registry):
        code=source(common/"block_entities/dhd"/(cls+".java"))
        cap,receive=(value("CommonDHDConfig",field_setting(method(code,fun))) for fun in ("getEnergyCapacity","getMaxEnergyReceive"))
        cost=value("CommonDHDConfig",field_setting(method(code,"buttonPressEnergyCost")))
        limit_key=match(r'returnthis.maxEnergyTransfer<0\?CommonDHDConfig\.(\w+).get\(\):this.maxEnergyTransfer;',method(code,"maxEnergyTransfer"))[1]
        limit=value("CommonDHDConfig",limit_key)
        bindings.append(f'DhdProfile{{id:"sgjourney:{eid}",capacity:{cap},receive:{receive},transfer:{limit},cost:{cost}}}')
    if not bindings:raise ValueError("No original DHD core storage")
    core=source(common/"items/energy_cores/NaquadahGeneratorCoreItem.java")
    fusion=source(common/"items/energy_cores/FusionCoreItem.java")
    delta=match(r'^longprogress=reactionProgress\(energyCore\);if\(progress<getMaxReactionProgress\(\)\)\{energyCore.set\(DataComponentInit.REACTION_PROGRESS,progress\+(\d+)\);returnmaxGeneratedEnergy\(energyCore,input\);\}return0;$',method(core,"doReaction"))[1]
    reset=match(r'^longenergy=doReaction\(energyCore,input\);if\(energy==0&&input.getItem\(\)instanceofNaquadahFuelRodItem&&NaquadahFuelRodItem.getFuel\(input\)>0\)\{NaquadahFuelRodItem.depleteFuel\(input\);energyCore.set\(DataComponentInit.REACTION_PROGRESS,(\d+)L\);\}returnenergy;$',method(core,"generateEnergy"))[1]
    infinite, fuel, amount=match(r'^if\(CommonTechConfig\.(\w+)\.get\(\)\)returnmaxGeneratedEnergy\(energyCore,input\);intfuel=getFuel\(energyCore\);if\(fuel>0\)\{energyCore.set\(DataComponentInit\.(\w+),fuel-(\d+)\);returnmaxGeneratedEnergy\(energyCore,input\);\}elsereturn0;$',method(fusion,"generateEnergy")).groups()
    sources={name:field_setting(method(fusion,method_name)) for name,method_name in (("fuel","getMaxFuel"),("rate","maxGeneratedEnergy"))}
    label = lambda code: match(r'Component\.translatable\("([^"]+)"\)\.append\(Component.literal\(": "',code)[1]
    show=match(r'^return!StargateJourneyConfig\.(\w+)\.get\(\)&&!SyncedConfig\.(\w+)\.get\(\);$',method(fusion,"showEnergy"))
    disabled=match(r'\b'+show[1]+r'\s*=\s*new SGJourneyConfigValue.BooleanValue\(server,\s*"[^"]+",\s*(true|false),',configs["StargateJourneyConfig"])[1]
    color=match(r'return(\d+);',method(fusion,"getBarColor"))[1]
    out=[f"const CORE_STEP:i64={delta};",f"const CORE_REFILL:i64={reset};",f"const CORE_RATE:i64={value('CommonNaquadahGeneratorConfig',field_setting(method(core,'maxGeneratedEnergy')))};",
         f"const FUSION:&str={json.dumps(item('FUSION_CORE'))};",f"const FUSION_FUEL:&str={json.dumps(component(fuel))};",f"const FUSION_COST:i32={amount};",
         f"const FUSION_INFINITE:bool={value('CommonTechConfig',infinite)};",f"const FUSION_CAP:i32={value('CommonTechConfig',sources['fuel'])};",
         f"const FUSION_RATE:i64={value('CommonTechConfig',sources['rate'])};",f"const FUSION_BAR_COLOR:u32={color};",
         f"const SHOW_FUSION:bool=!{disabled}&&!{value('CommonTechConfig',show[2])};",
         f"const CORE_LABEL:&str={json.dumps(label(core))};",f"const FUSION_LABEL:&str={json.dumps(label(fusion))};",
         f"const RESERVE:[i64;2]=[{reserve[0]},{reserve[1]}];",
         f"pub(crate) const DHD_ENERGY_KEY:&str={json.dumps(energy_tag)};",f"const DEFAULT_TARGET:i64={value('CommonStargateConfig',fallback)};",
         f"const DHD_HOLDS_ZPM:bool={value('CommonZPMConfig','dhd_holds_zpm')};",
         "const DHD_PROFILES:&[DhdProfile]=&["+",".join(bindings)+"];"]
    out.extend(("pub(crate) const POWER_ITEM_CAPS:&[&str]=&"+json.dumps(item_fields)+";",
                "pub(crate) const ENERGY_CRYSTALS:&[(&str,i64,i64)]=&["+ ",".join(crystals)+"];",
                "const DHD_ACCEPTS_ZPM:bool=DHD_HOLDS_ZPM||"+value("CommonZPMConfig","stargates_use_zero_point_energy")+";"))
    return out, [label(core),label(fusion)]
