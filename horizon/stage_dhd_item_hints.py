"""Translate inherited Java DHD block-item tooltips into an ordered list of SDK text fields."""
import json
import re
from pathlib import Path
from stage_mesh import source


def generate(java,translations):
    common=java/"common"
    folder=common/"blocks/dhd"
    base=source(folder/"AbstractDHDBlock.java")
    crystal=source(folder/"CrystalDHDBlock.java")
    base=base.split("void appendHoverText(",1)[1].split("super.appendHoverText",1)[0]
    crystal=crystal.split("void appendHoverText(",1)[1].split("super.appendHoverText",1)[0]
    init=source(common/"init/BlockInit.java")
    constructors=re.findall(r'registerDHDBlock\("([^"]+)",\s*\(\) -> new (\w+)\(',init)
    if not constructors:raise ValueError("Missing source DHD blocks")
    for _,kind in constructors:
        part=source(folder/(kind+".java"))
        if "extends CrystalDHDBlock" not in part or "void appendHoverText" in part:
            raise ValueError(f"Unknown DHD tooltip chain on {kind}")
    helpers=source(common/"misc/ComponentHelper.java")
    styles={"DARK_GRAY":0xff555555,"GRAY":0xffaaaaaa,"DARK_RED":0xffaa0000,"DARK_PURPLE":0xffaa00aa,"LIGHT_PURPLE":0xffff55ff,"YELLOW":0xffffff55}
    def row(field,key,style):
        colors=re.findall(r'withStyle\(ChatFormatting\.(\w+)\)',style)
        if not colors or set(colors)-set(styles)-{"ITALIC"}:raise ValueError("Unknown original tooltip style")
        if key:translations.append(key)
        return f'(Field::{field},{json.dumps(key)},0x{styles[colors[0]]:08x},{str("ITALIC" in colors).lower()})'
    rows=[]
    for method in (crystal,base):
        for statement in re.findall(r'tooltipComponents\.add\((.*?)\);',method,re.S):
            wrapped=re.match(r'ComponentHelper\.(description|usage|energy)\("([^"]+)"',statement)
            if wrapped:
                helper,key=wrapped.groups()
                style=re.search(r'static MutableComponent '+helper+r'\((?:MutableComponent component|String name, long energy)\)\s*\{([^}]+)',helpers)
                if not style:raise ValueError(helper)
                rows.append(row("Energy" if helper=="energy" else "Text",key,style[1]));continue
            key=re.match(r'Component\.translatable\("([^"]+)"',statement)
            if "ClientSymbols.symbolsOrSet()" in statement:field,key="Symbols",""
            elif key:
                key=key[1]
                if "pointOfOriginString" in statement:field="Origin"
                elif method==crystal:field="Crystal"
                elif "generates_inside_structure" in key:field="Ungenerated"
                else:raise ValueError(statement)
            else:raise ValueError(statement)
            rows.append(row(field,key,statement))
    if len(rows)!=8:raise ValueError("Changed DHD tooltip fields")
    def string(path,name):
        return re.search(r'String '+name+r' = "([^"]+)";',source(path))[1]
    symbols=source(java/"client/resourcepack/symbols/ClientSymbols.java")
    labels=re.search(r'ClientStargateConfig\.\w+\.get\(\) \? "([^"]+)" : "([^"]+)";',symbols)
    tags={"ORIGIN":string(common/"block_entities/dhd/AbstractDHDEntity.java","POINT_OF_ORIGIN"),"SYMBOLS":string(common/"block_entities/dhd/AbstractDHDEntity.java","SYMBOLS"),
          "CRYSTALS":string(common/"block_entities/dhd/CrystalDHDEntity.java","CRYSTAL_INVENTORY"),"ENERGY":string(common/"block_entities/tech/EnergyBlockEntity.java","ENERGY"),
          "STEP":string(common/"block_entities/StructureGenEntity.java","GENERATION_STEP")}
    registry=source(common/"init/ItemInit.java")
    condition=re.search(r'getCompound\((\d+)\);\s*if\(list1\.contains\("([^"]+)", Tag.TAG_STRING\) && list1\.getString\("\2"\)\.equals\(InventoryUtil.itemName\(ItemInit\.(\w+)\.get\(\)\)\) && list1\.contains\("([^"]+)", Tag.TAG_INT\) && list1\.getInt\("\4"\) > (\d+)\)',crystal)
    if not condition or "Step.GENERATED != StructureGenEntity.Step.fromByte" not in base:raise ValueError("Changed conditional DHD tooltip")
    slot,id_field,item,count,minimum=condition.groups()
    tags.update(ID=id_field,COUNT=count,ITEMS=re.search(r'getList\("([^"]+)", Tag.TAG_COMPOUND\)',crystal)[1],CONTROL="sgjourney:"+re.search(r'\b'+item+r' = ITEMS.register\("([^"]+)"',registry)[1],
        ERROR=re.search(r'ClientSymbols.translationName\([^;]+, "([^"]+)"\)',base)[1])
    steps=source(common/"block_entities/StructureGenEntity.java")
    if "default -> GENERATED;" not in steps:raise ValueError("Changed DHD step enum")
    pending=[int(n) for n,v in re.findall(r'case (\d+) -> (\w+);',steps) if v!="GENERATED"]
    translations.extend([*labels.groups(),tags["ERROR"]])
    return "\n".join([f"const {k}:&str={json.dumps(v)};" for k,v in tags.items()]+[
        "const LABELS:[&str;2]="+json.dumps(list(labels.groups()))+";",f"const FIRST:usize={slot};const MINIMUM:i32={minimum};",
        "const PENDING:&[i8]=&"+json.dumps(pending)+";","const BLOCKS:&[&str]=&"+json.dumps(["sgjourney:"+name for name,_ in constructors])+";",
        "const ROWS:&[(Field,&str,u32,bool)]=&["+ ",".join(rows)+"];"])
