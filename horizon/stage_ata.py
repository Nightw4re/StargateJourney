"""Stage original ATA-gene inheritance, syringe content variants, configuration and messages."""
import json
import re
from stage_assets import stage_translations
from stage_machine_harvest import method
from stage_mesh import source


def stage(java, resources, pack):
    common=java/"common"
    syringe=source(common/"items/SyringeItem.java")
    cap=source(common/"capabilities/AncientGene.java")
    events=source(common/"events/ForgeEvents.java")
    registry=source(java/"StargateJourney.java")
    config=source(common/"config/CommonGeneticConfig.java")
    def find(regex,text):
        m=re.search(regex,text,re.S)
        if not m:raise ValueError("Changed ATA gene source: "+regex)
        return m
    def init(file):return source(common/"init"/(file+".java"))
    string=lambda s:json.dumps(s,ensure_ascii=False)
    declarations=[]
    def var(name,value):declarations.append(f"const {name}:&str={string(value)};")
    var("ITEM","sgjourney:"+find(r'SYRINGE\s*=\s*ITEMS.register\("([^"]+)",\s*\(\) -> new SyringeItem',init("ItemInit"))[1])
    var("CONTENTS","sgjourney:"+find(r'SYRINGE_CONTENTS = register\("([^"]+)"',init("DataComponentInit"))[1])
    attach,initial=find(r'ATA_GENE = ATTACHMENT_TYPES.register\("([^"]+)".*?builder\(\(\) -> AncientGene.ATAGene.(\w+)',init("AttachmentTypeInit")).groups()
    var("ATTACHMENT",attach)
    genes=dict((name,key) for name,key in re.findall(r'(\w+)\("([^"]+)", (?:true|false)\)',cap))
    for name,key in genes.items():var(name,key)
    from stage_ata_commands import commands, rust
    gene_commands=commands(init("CommandInit"),registry,genes)
    declarations.append(rust(gene_commands))
    var("INITIAL",genes[initial])
    rows={name:(key,tip,color.lower()) for name,key,tip,color in re.findall(r'(\w+)\("([^"]+)", "([^"]+)", ChatFormatting.(\w+)\)',syringe)}
    var("EMPTY",rows[find(r'getOrDefault\(DataComponentInit.SYRINGE_CONTENTS, Contents.(\w+)\)',syringe)[1]][0])
    var("TOOLTIP",find(r'tooltipComponents.add\(Component.translatable\("([^"]+)"',syringe)[1])
    defs=dict((key,int(n)) for key,n in re.findall(r'IntValue\(server,\s*"server.(\w+)",\s*(\d+),',config))
    therapies=dict(re.findall(r'case (\w+):\s*return applyAncientGene\(target, CommonGeneticConfig.(\w+).get\(\)\);',syringe))
    if set(rows)-set(therapies)!=set(re.findall(r'case (\w+):\s*return false;',syringe)):
        raise ValueError("Review updated syringe actions")
    declarations.append("const VARIANTS:&[(&str,&str,&str,Option<i32>)]=&[")
    for key,(id,tip,color) in rows.items():
        value=f"Some({defs[therapies[key]]})" if key in therapies else "None"
        declarations.append(f'("{id}","{tip}","{color}",{value}),')
    declarations.append("];")
    tabs=init("TabInit")
    variant_ids=[rows[k][0] for k in re.findall(r'items.accept\(SyringeItem.addContents\(SyringeItem.Contents.(\w+)\)\)',tabs)]
    declarations.append("const CREATIVE:&[&str]=&"+str([string(s) for s in variant_ids]).replace("'","")+";")
    table=[]
    for key,colour in re.findall(r'player.sendSystemMessage\(Component.translatable\("([^"]+)"\).withStyle\(ChatFormatting.(\w+)\)',syringe):
        table.append((key,colour.lower()))
    if len(table)!=2:raise ValueError("Syringe feedback changed")
    declarations.append("const MESSAGES:[(&str,&str);2]=["+",".join(f'("{s}","{c}")' for s,c in table)+"];")
    overrides=re.findall(r'CommonGeneticConfig.(\w+).get\(\).contains\(player.getName\(\).getString\(\)\) \|\| CommonGeneticConfig.\1.get\(\).contains\(player.getStringUUID\(\)\)\)\s*AncientGene.(\w+)\(player\);',events)
    declarations.append("const OVERRIDES:&[(&str,&str)]=&[")
    for setting,apply in overrides:
        fn=find(rf'\.defineList\("server\.{setting}", (\w+::\w+),',config)[1]
        state=find(r'setGene\(ATAGene.(\w+)\)',method(cap,apply))[1]
        if fn=="List::of":continue
        if not fn.startswith("StargateJourney::"):raise ValueError("Unsupported gene override source "+fn)
        names=re.findall(r'"([^"]+)"',method(registry,fn.split("::")[1]))
        declarations.extend(f'({string(name)},{string(genes[state])}),' for name in names)
    declarations.append("];")
    if not overrides or 'seed+=player.getUUID().hashCode();' not in method(events,"onPlayerJoined"):
        raise ValueError("Review player inheritance initialization")
    registration=re.findall(r'registerEntity\(AncientGene.ANCIENT_GENE_CAPABILITY, (.*?),',registry)
    if set(registration)!={"EntityType.PLAYER","EntityType.VILLAGER","EntityInit.HUMAN.get()"}:raise ValueError("Review new ATA gene carriers")
    var("PLAYER","minecraft:"+next(r.split(".")[1].lower() for r in registration if r=="EntityType.PLAYER"))
    human="sgjourney:"+find(r'HUMAN = ENTITIES.register\("([^"]+)"',init("EntityInit"))[1]
    vars={"PLAYER_CHANCE":defs[find(r'spawnInheritedGene\(seed, player, CommonGeneticConfig.(\w+).get\(\)\)',events)[1]]}
    for key,id in (("villager","minecraft:villager"),("human",human)):
        setting=find(rf'spawnInheritedGene\({key}, CommonGeneticConfig.(\w+).get\(\)\)',events)[1]
        var(key.upper(),id)
        vars[key.upper()+"_CHANCE"]=defs[setting]
    for name,val in vars.items():declarations.append(f"const {name}:i32={val};")
    for name,text in (("THERAPY",syringe),("HEREDITY",cap)):
        bounds=set(re.findall(r'nextInt\((\d+), (\d+)\)',text))
        if len(bounds)!=1:raise ValueError("ATA chance distribution changed")
        lo,end=map(int,bounds.pop())
        if end<=lo:raise ValueError("Empty probability interval")
        declarations.append(f"const {name}_ROLL:(i32,i32)=({lo},{end-1});")
    if 'tryToApplyEffects(player,player.getItemInHand(hand))' not in method(syringe,"use") or 'returnInteractionResultHolder.fail(' not in method(syringe,"use"):
        raise ValueError("Syringe activation mechanic changed")
    for clause in ("if(cap==null)returnfalse;", "if(cap.isLacking())", "cap.setGene(AncientGene.ATAGene.ARTIFICIAL)", "returntrue;"):
        if clause not in method(syringe,"applyAncientGene"):raise ValueError("Review original treatment dispatch "+clause)
    for name,text,left,right in (("therapy",syringe,"chance","probability"),("inherits",cap,"randomValue","inheritanceChance")):
        op=find(rf'if\(\s*{left}\s*(<=|<|>=|>|==|!=)\s*{right}\s*\)',text)[1]
        declarations.append(f"fn {name}(roll:i32,percent:i32)->bool{{roll {op} percent}}")
    detector=source(common/"blocks/ATAGeneDetectorBlock.java")
    measured=re.findall(r'case(\w+):measured=(\d+);break;',method(detector,"useWithoutItem"))
    default=int(find(r'default:measured=(\d+);',method(detector,"useWithoutItem"))[1])
    if not measured:raise ValueError("Original ATA detector category assignments changed")
    declarations.append("pub(crate) fn measurement(gene:&str)->i32{match gene{"+",".join(f'{name}=>{value}' for name,value in measured)+f",_=>{default}"+"}}")
    stage_translations(resources/"assets/sgjourney",pack/"assets/sgjourney",{r[1] for r in rows.values()}|{k for k,_ in table}|set(re.findall(r'Component.translatable\("([^"]+)"',syringe)))
    out=pack/"src/ata_generated.rs"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text("\n".join(declarations)+"\n",encoding="utf8")
    from stage_ata_settings import stage as stage_settings
    settings=stage_settings(java,pack)
    return {"server_settings":settings,"commands":[entry[0] for entry in gene_commands],
            "java_callbacks":[entry[-1] for entry in gene_commands],"gene_states":len(genes),
            "syringe_contents":len(rows),"therapies":len(therapies),"configured_name_lists":len(overrides)}

