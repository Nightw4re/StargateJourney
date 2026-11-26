"""Read the Auto Dialer's original edit screen, packet and power-budget declarations."""
import re
import shutil
import unicodedata
from stage_mesh import source, expression
from stage_machine_harvest import method
from stage_assets import stage_translations

def stage(java,resources,pack):
    common=java/"common"
    screen=source(java/"client/screens/AutoDialerScreen.java")
    item=source(common/"items/AutoDialerItem.java")
    address=source(common/"sgjourney/Address.java")
    def find(pattern,text):
        m=re.search(pattern,text,re.S)
        if not m:raise ValueError("Unsupported AutoDialer source: "+pattern)
        return m
    out=[]
    def char(name,text):out.append(f'pub(crate) const {name}:&str="{text}";')
    def number(name,value):out.append(f'pub(crate) const {name}:i32={int(value)};')
    init=source(common/"init/ItemInit.java")
    char("ITEM","sgjourney:"+find(r'AUTO_DIALER\s*=\s*ITEMS.register\("([^"]+)",\s*\(\) -> new AutoDialerItem',init)[1])
    components=source(common/"init/DataComponentInit.java")
    for field in ("ADDRESS_IMMUTABLE","DO_KAWOOSH"):
        char(field,"sgjourney:"+find(rf'{field}\s*=\s*register\("([^"]+)"',components)[1])
    char("SYMBOLS",find(r'String SYMBOLS = "([^"]+)"',address)[1])
    for field,cls in (("OPEN","ClientboundAutoDialerOpenScreenPacket"),("UPDATE","ServerboundAutoDialerUpdatePacket")):
        packet=source(common/"packets"/(cls+".java"))
        char(field,"sgjourney:"+find(r'Type<>\(StargateJourney.sgjourneyLocation\("([^"]+)"',packet)[1])
    vals={k:int(v) for k,v in re.findall(r'\bint (EDIT_BOX_WIDTH|EDIT_BOX_HEIGHT|BUTTON_WIDTH|BUTTON_HEIGHT|imageWidth|imageHeight)\s*=\s*(\d+);',screen)}
    ctx={**vals,"leftPos":0,"topPos":0}
    def rect(name,args):
        nums=[int(expression(a.strip(),ctx)) for a in args.split(",")]
        if len(nums)!=4:raise ValueError("Review source bounds for "+name)
        out.append(f"const {name}:[f32;4]=["+",".join(str(float(n)) for n in nums)+"];")
    rect("DONE",find(r'\.bounds\(([^)]+)\)\.build\(',screen)[1])
    rect("TOGGLE",find(r'\.create\((leftPos[^,]+,\s*topPos[^,]+,\s*BUTTON_WIDTH,\s*BUTTON_HEIGHT),',screen)[1])
    rect("FIELD",find(r'new EditBox\(font, (.+?), Component.translatable',screen)[1])
    out.append(f'const SIZE:[f32;2]=[{float(vals["imageWidth"])},{float(vals["imageHeight"])}];')
    label=[int(find(rf'this.titleLabel{axis} = (\d+);',screen)[1]) for axis in "XY"]
    out.append(f"const LABEL:[f32;2]=[{float(label[0])},{float(label[1])}];")
    number("MAX_TEXT",find(r'editBox.setMaxLength\((\d+)\)',screen)[1])
    number("SOURCE_RADIUS",find(r'getNearestStargate\(level, player.getOnPos\(\).above\(\), (\d+)\)',item)[1])
    char("TITLE",find(r'super\(Component.translatable\("([^"]+)"',screen)[1])
    char("NO_ADDRESS",find(r'if\(address.isEmpty\(\)\).*?Component.translatable\("([^"]+)"',item)[1])
    char("KAWOOSH",find(r'BUTTON_HEIGHT, Component.translatable\("([^"]+)"',screen)[1])
    on,off=find(r'value \? Component.translatable\("([^"]+)"\) : Component.translatable\("([^"]+)"\)',screen).groups()
    char("KAWOOSH_ON",on);char("KAWOOSH_OFF",off)
    texture=find(r'sgjourneyLocation\("textures/(.+?)\.png"',screen)[1]
    dest=pack/"assets/sgjourney/textures"/(texture+".png")
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(resources/"assets/sgjourney/textures"/(texture+".png"),dest)
    char("GUI","sgjourney:"+texture)
    # Java tests each UTF-16 char using Character.isDigit. Surrogate pairs are rejected
    # by the original filter; BMP decimal digits are accepted by Integer.parseInt.
    if "returncharacter=='-'||Character.isDigit(character);" not in method(address,"isAllowedInAddress"):
        raise ValueError("Review original address text filter")
    zeros=[n for n in range(0x10000) if unicodedata.decimal(chr(n),None)==0]
    if not all(unicodedata.decimal(chr(z+i),None)==i for z in zeros for i in range(10)):
        raise ValueError("Unsupported BMP digit numbering")
    out.append("const DECIMAL_ZERO:&[u32]=&["+ ",".join(map(str,zeros))+"];")
    policy=method(item,"instaDialStargate")
    ticks=find(r'extractEnergy\(type.getEstablishingPowerCost\(\)\+type.getPowerDraw\(false\)\*(\d+),true\)',policy)[1]
    if f'energyNeeded=type.getEstablishingPowerCost()-stargateEnergy+type.getPowerDraw(false)*{ticks};' not in policy:
        raise ValueError("Funding calculation no longer matches original simulation")
    info=source(common/"sgjourney/StargateInfo.java")
    slow_rules=source(common/"block_entities/stargate/UniverseStargateEntity.java")
    speed=find(r'return doKawoosh \? [^:]+: ChevronLockSpeed\.(\w+);',slow_rules)[1]
    speeds=set(re.findall(r'return doKawoosh \? [^:\n]+: ChevronLockSpeed\.(\w+);',"".join(source(p) for p in (common/"block_entities/stargate").glob("*StargateEntity.java"))))
    if speeds!={speed}:raise ValueError("Review per-family no-kawoosh receiver timing")
    multiplier=int(find(rf'\b{speed}\((\d+)\)',info)[1])
    wait=int(find(r'return this.multiplier \* (\d+);',info)[1])
    steps=int(find(r'return getChevronWaitTicks\(\) \* (\d+);',info)[1])
    out.append(f"pub(crate) const FAST_RECEIVER_DELAY:i64={multiplier*wait*steps};")
    prefix=find(r'Component.translatable\("([^"]+)" \+ feedback, additionalInfo\)',info[info.index("private static Component createInfo"):])[1]
    out.append("pub(crate) fn established(feedback:i32)->Option<&'static str>{match feedback{")
    for key in re.findall(r'case (CONNECTION_ESTABLISHED_\w+) ->',item):
        code,suffix=find(rf'{key}\((\d+), FeedbackType.INFO, "([^"]+)"\)',info).groups()
        out.append(f'{code}=>Some("{prefix}{suffix}"),')
    out.append("_=>None}}")
    out.append(f"pub(crate) fn reserve(opening:i64,draw:i64)->i64{{opening.wrapping_add(draw.wrapping_mul({ticks}))}}")
    if "Address.Immutable.extendWithPointOfOrigin(newAddress.Immutable(address))" not in method(screen,"save"):
        raise ValueError("Review automatic point of origin")
    errors=re.findall(r'ParsingResult.failure\(Component.translatable\("([^"]+)"',source(common/"sgjourney/Address.java"))
    if len(errors)!=4:raise ValueError("Review original address validation")
    out.append("const ERROR_KEYS:[&str;4]=["+",".join(f'"{e}"' for e in errors)+"];")
    tips=re.findall(r'tooltipComponents.add\((?:Component.translatable|ComponentHelper.(?:usage|description))\("([^"]+)"',item)
    out.append("const TIPS:&[&str]=&["+",".join(f'"{t}"' for t in tips)+"];")
    stage_translations(resources/"assets/sgjourney",pack/"assets/sgjourney",set(tips+errors)|set(re.findall(r'Component.translatable\("([^"]+)"',item+screen)))
    dest=pack/"src/auto_dialer_generated.rs"
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text("\n".join(out)+"\n",encoding="utf8")
    return {"widgets":3,"source_radius":int(find(r'getNearestStargate\(level, player.getOnPos\(\).above\(\), (\d+)\)',item)[1]),"reserve_ticks":int(ticks)}

