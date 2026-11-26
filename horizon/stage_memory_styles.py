"""Transcribe memory entry colors and screen decorations declared by the upstream Java."""
import json
import re

from stage_mesh import body, source
from stage_machine_harvest import method

# Vanilla ChatFormatting's sixteen named colors, in GUI ARGB.
COLORS = dict(zip(
    "BLACK DARK_BLUE DARK_GREEN DARK_AQUA DARK_RED DARK_PURPLE GOLD GRAY DARK_GRAY BLUE GREEN AQUA RED LIGHT_PURPLE YELLOW WHITE".split(),
    "000000 0000aa 00aa00 00aaaa aa0000 aa00aa ffaa00 aaaaaa 555555 5555ff 55ff55 55ffff ff5555 ff55ff ffff55 ffffff".split()))


def require(pattern,text,where):
    found=re.search(pattern,text)
    if not found:raise ValueError(f"Unrecognized Java PDA style in {where}: {pattern}")
    return found


def ink(name):
    return f'Ink({json.dumps(name.lower())},0xff{COLORS[name]})'


def stage(java,package):
    sg=java/"common/sgjourney"
    memories=sg/"memory_entry"
    base=source(memories/"MemoryEntry.java")
    screens=java/"client/screens/crystal_computer"
    main=source(screens/"PocketCrystalComputerMainScreen.java")
    edit=source(screens/"PocketCrystalComputerEditScreen.java")
    delete=source(screens/"PocketCrystalComputerDeleteScreen.java")
    name=require(r'''Component.literal\('\[' \+ name \+ "\] "\).withStyle\(ChatFormatting\.(\w+)\)''',base,"MemoryEntry name")[1]
    title=require(r'Component.literal\(memoryEntry.entryString\(\)\).withStyle\(memoryEntry.getChatFormatting\(\)\)\s*:\s*'
                  r'Component.literal\(memoryEntry.name\(\)\).withStyle\(ChatFormatting\.(\w+)\)',main,"main title")[1]
    index=require(r'Component.literal\("\[" \+ logicIndex \+ "\] "\).withStyle\(ChatFormatting\.(\w+)\).append\(memoryEntry.toComponent\(\)\)',main,"main tip")[1]
    require(r'entryTypeComponent.getStyle\(\).getColor\(\).getValue\(\)',edit,"type label")
    require(r'Component.literal\(memoryEntry.entryString\(\)\).withStyle\(memoryEntry.getChatFormatting\(\)\)',edit,"save name")
    types=re.findall(r'\bType<([\w.]+)>\s+\w+\s*=\s*register\(Component.translatable\("([^"]+)"\)'
                     r'\.withStyle\(ChatFormatting\.(\w+)\),\s*[\w.]+::new\)',base)
    if len(types)!=len(re.findall(r'\bType<[\w.]+>\s+\w+\s*=\s*register\(',base)):raise ValueError("Unconverted memory type style")
    confirm,cancel=(require(rf'Component.translatable\("screen.sgjourney.crystal_computer.{key}_delete"\).append\(": "\)'
                            r'\.withStyle\(ChatFormatting\.(\w+)\).append\(memoryEntry.toComponent\(\)\)',delete,key)[1] for key in ("confirm","cancel"))
    default_color=re.fullmatch(r'returnChatFormatting\.(\w+);',method(base,"getChatFormatting"))[1]
    result=[]
    entry_lookup=[]
    address_kind=[]
    unknown=None
    for cls,key,style in types:
        root,_,nested=cls.partition(".")
        if root=="Unknown":
            unknown_type=key
            unknown=re.search(r'Component.translatable\("([^"]+)"\).withStyle\(getChatFormatting\(\)\)',base)[1]
            entry_lookup.append((key,"Some("+ink(default_color)+")"))
            continue
        code=source(memories/(root+".java"))
        if nested:
            decl=require(rf'\bclass {nested}\s+extends\s+MemoryEntry<[^>]+>[^{{]*\{{',code,cls)
            code=body(code,decl.end()-1)[0]
        if root=="CoordinateEntry":
            require(r'Component.literal\(Conversion.vec3iToString\(entry\)\).withStyle\(getChatFormatting\(\)\)',code,root)
        elif re.search(r'\bMutableComponent toComponent\s*\(',code):
            raise ValueError(f"Review {cls}.toComponent")
        fmt=method(code,"getChatFormatting") if "getChatFormatting()" in code and re.search(r'ChatFormatting getChatFormatting\s*\(',code) else "returnChatFormatting."+default_color+";"
        if fmt=="returnentry.getChatFormatting();" and root=="TransporterIDEntry":
            fmt=method(source(sg/"TransporterID.java"),"getChatFormatting")
        if fmt=="returnentry.getChatFormatting();" and root=="AddressEntry":
            address=source(sg/"Address.java")
            if method(address,"getChatFormatting")!="returngetType().getChatFormatting();":
                raise ValueError("Review original address color")
            address_enum=re.findall(r'\b(ADDRESS_\w+)\(\(byte\)\s*(\d+),\s*ChatFormatting\.(\w+)\)',address)
            switch=dict(re.findall(r'case\s+(\d+)\s*->\s*(\w+);',address[address.index("static Address.Type fromLength"):]))
            enum_colors={field:color for field,_,color in address_enum}
            default=require(r'default\s*->\s*(ADDRESS_\w+);',address[address.index("static Address.Type fromLength"):],"invalid address")[1]
            address_kind=[enum_colors[default],*[enum_colors[switch[str(n)]] for n in (7,8,9)]]
            entry_lookup.append((key,"Some(address_ink(entry))"))
            continue
        color=re.fullmatch(r'returnChatFormatting\.(\w+);',fmt)
        if not color:raise ValueError(f"Review {cls}.getChatFormatting")
        entry_lookup.append((key,"Some("+ink(color[1])+")"))
        if root in ("StargateConnectionEntry","TransporterConnectionEntry"):
            result.append((key,color[1]))
    if not result:raise ValueError("No original connection result memory entries")
    lines=[f'const {sym}:Ink={ink(color)};' for sym,color in (
        ("NAMED",name),("TITLE_NAME",title),("INDEX",index),("CONFIRM",confirm),("CANCEL",cancel))]
    if len(address_kind)!=4 or unknown is None:raise ValueError("Missing memory text, address or Unknown registration")
    lines.append("const ADDRESS_INKS:[Ink;4]=["+ ",".join(ink(c) for c in address_kind)+"];")
    lines.append("const UNKNOWN_TYPE:&str="+json.dumps(unknown_type)+";")
    lines.append("const UNKNOWN_KEY:&str="+json.dumps(unknown)+";")
    lines.append("fn entry_ink(entry:&Compound,label:&str)->Option<Ink>{match label{")
    lines.extend(f"{json.dumps(key)}=>{expr}," for key,expr in entry_lookup)
    lines.append("_=>None, } }")
    for func, data in (("type_ink",[(key,style) for _,key,style in types]),):
        lines.append(f'fn {func}(label:&str)->Option<Ink>{{match label {{')
        lines.extend(f'{json.dumps(key)}=>Some({ink(style)}),' for key,style in data)
        lines.append('_=>None, } }')
    (package/"src/memory_styles_generated.rs").write_text("\n".join(lines)+"\n",encoding="utf8")
    return {"connection_result_styles": dict(result),"entry_type_labels":len(types)}
