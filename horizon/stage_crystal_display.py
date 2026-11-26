"""Lower the original EnergyCrystalItem and TransferCrystalItem hover lines and charge bar."""
import json
import re

from stage_mesh import methods, source
from stage_machine_harvest import method
from stage_assets import stage_translations


def generate(java, package):
    common=java/"common"
    energy=source(common/"items/crystals/EnergyCrystalItem.java")
    transfer=source(common/"items/crystals/TransferCrystalItem.java")
    helper=source(common/"misc/ComponentHelper.java")
    description=re.search(r'MutableComponent description\(MutableComponent component\)\s*\{\s*'
                          r'return component.withStyle\(ChatFormatting\.(\w+)\);',helper)[1].lower()
    def rows(cls):
        statements,=methods(cls,"appendHoverText")
        rows=[]
        for st in statements.split(";"):
            st=st.strip()
            if not st or re.fullmatch(r"long maxEnergyTransfer = getMaxTransfer\(\)",st):continue
            plain=re.fullmatch(r'tooltipComponents.add\(ComponentHelper.description\("([^"]+)"\)\)',st)
            if plain:
                rows.append(("Plain",plain[1],description,"",""))
                continue
            formatted=re.fullmatch(r'tooltipComponents.add\(Component.translatable\("([^"]+)"\)'
                    r'\.append\(Component.literal\("([^"]*)"\s*\+\s*(.+?)\)\)\.withStyle\(ChatFormatting\.(\w+)\)\)',st)
            if not formatted:raise ValueError(f"Unrecognized crystal tooltip line: {st}")
            label,prefix,expr,color=formatted.groups()
            suffix=""
            if end:=re.fullmatch(r'(.+?)\s*\+\s*"([^"]*)"',expr):
                expr,suffix=end.groups()
            kind={"SGJourneyEnergy.energyToString(getEnergy(stack),getCapacity())":"Stored",
                  "SGJourneyEnergy.energyToString(energyTargetIncrease())":"Target",
                  "SGJourneyEnergy.energyToString(maxEnergyTransfer)":"Rate",
                  "getEfficiencyMultiplier()":"Efficiency"}.get(expr.replace(" ",""))
            if not kind:raise ValueError(f"Unsupported crystal tooltip expression {expr}")
            rows.append((kind,label,color.lower(),prefix,suffix))
        return rows
    rows_by_type={k:rows(c) for k,c in (("ENERGY",energy),("TRANSFER",transfer))}
    scala=r"([0-9]+(?:\.[0-9]+)?)F?"
    width=re.fullmatch(r'returnMath.round\('+scala+r'\*\(float\)getEnergy\(stack\)/getCapacity\(\)\);',method(energy,"getBarWidth"))
    hue=re.fullmatch(r'floatf=Math.max\(0\.0F,\(float\)getEnergy\(stack\)/getCapacity\(\)\);'
                      r'returnMth.hsvToRgb\(f/'+scala+r',1\.0F,1\.0F\);',method(energy,"getBarColor"))
    flag=re.fullmatch(r'return!StargateJourneyConfig\.(\w+)\.get\(\)&&getEnergy\(stack\)>0;',method(energy,"isBarVisible"))
    energy_get=re.fullmatch(r'returnstack.getOrDefault\(DataComponentInit\.(\w+),(-?\d+)L\);',method(energy,"getEnergy"))
    join=re.search(r'String energyToString\(long energy, long capacity\)\s*\{\s*'
                   r'return energyToString\(energy\) \+ "([^"]*)" \+ energyToString\(capacity\);',
                   source(common/"capabilities/SGJourneyEnergy.java"))
    if not all((width,hue,flag,energy_get,join)):raise ValueError("Review Java crystal item bar or stored energy getter")
    component=re.search(rf'\b{energy_get[1]}\s*=\s*register\("([^"]+)"',source(common/"init/DataComponentInit.java"))[1]
    multiplier=[]
    for cls in re.split(r'public static (?:final )?class Advanced\b',transfer,maxsplit=1):
        symbol=re.fullmatch(r'return(\w+);',method(cls,"getEfficiencyMultiplier"))[1]
        multiplier.append(int(re.search(rf'\b{symbol}\s*=\s*(\d+);',transfer)[1]))
    lines=[f'const METER_WIDTH:f32={float(width[1])};',f'const HUE_DIVISOR:f32={float(hue[1])};',
           f'const ENERGY_COMPONENT:&str="sgjourney:{component}";',f'const DEFAULT_ENERGY:i64={energy_get[2]};',
           f'const CAPACITY_SEPARATOR:&str={json.dumps(join[1])};',f'const MULTIPLIERS:[i32;2]={multiplier};']
    keys=[]
    for label,records in rows_by_type.items():
        lines += [f'const {label}_LINES:&[Line]=&[']
        for kind,key,color,pre,post in records:
            keys.append(key)
            lines.append("    (Field::"+kind+","+ ",".join(json.dumps(v) for v in (key,color,pre,post))+"),")
        lines+=["];"]
    (package/"src/crystal_display_generated.rs").write_text("\n".join(lines)+"\n",encoding="utf8")
    stage_translations(java.parents[3]/"resources/assets/sgjourney",package/"assets/sgjourney",keys)
    return {"enabled":True,"energy_rows":len(rows_by_type["ENERGY"]),"transfer_rows":len(rows_by_type["TRANSFER"])}
