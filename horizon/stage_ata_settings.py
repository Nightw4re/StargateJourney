"""Convert original per-server ATA inheritance and therapy settings, including ordered identity lists."""
import argparse
import json
import re
from pathlib import Path

from stage_creative_settings import Settings
from stage_machine_harvest import method
from stage_mesh import source


def schema(java):
    common=java/"common"
    config=source(common/"config/CommonGeneticConfig.java")
    events=source(common/"events/ForgeEvents.java")
    cap=source(common/"capabilities/AncientGene.java")
    registry=source(java/"StargateJourney.java")
    genes=dict(re.findall(r'(\w+)\("([^"]+)", (?:true|false)\)',cap))
    settings=Settings(common)
    chance={}
    for actor in ("player","human","villager"):
        call=re.search(rf'spawnInheritedGene\((?:seed,\s*)?{actor},\s*CommonGeneticConfig\.(\w+)\.get\(\)\)',events)
        if not call:raise ValueError(f"Review {actor} ATA inheritance source")
        chance[actor]=settings.reference("CommonGeneticConfig",call[1])
    syringe=source(common/"items/SyringeItem.java")
    variants=dict(re.findall(r'(\w+)\("([^"]+)", "[^"]+", ChatFormatting.\w+\)',syringe))
    treatment={variants[variant]:settings.reference("CommonGeneticConfig",key)
               for variant,key in re.findall(r'case (\w+):\s*return applyAncientGene\(target, CommonGeneticConfig.(\w+).get\(\)\);',syringe)}
    lists=[]
    checks=re.findall(r'CommonGeneticConfig\.(\w+)\.get\(\)\.contains\(player.getName\(\).getString\(\)\) \|\| CommonGeneticConfig\.\1\.get\(\)\.contains\(player.getStringUUID\(\)\)\)\s*AncientGene.(\w+)\(player\);',events)
    for field,apply in checks:
        key,supplier=re.search(rf'\b{field}\s*=\s*server\b[^;]+?defineList\("server\.([^"]+)", (\w+::\w+),',config).groups()
        state=re.search(r'setGene\(ATAGene.(\w+)\)',method(cap,apply))[1]
        if supplier=="List::of":default=[]
        elif supplier.startswith("StargateJourney::"):
            default=re.findall(r'"([^"]+)"',method(registry,supplier.split("::")[1]))
        else:raise ValueError("Review default identity list "+supplier)
        lists.append((key,genes[state],default))
    if len(checks)!=len(re.findall(r'\.defineList\(',config)) or len(settings.rows)!=len(re.findall(r'new SGJourneyConfigValue.IntValue\(',config)):
        raise ValueError("Unmapped server ATA configuration registration")
    return settings.rows,chance,treatment,lists


def stage(java,pack):
    nums,chance,therapy,lists=schema(java)
    fmt=json.dumps
    out=["const CHANCES:&[(&str,i32,i32,i32)]=&["]+[f"({fmt(k)},{d},{lo},{hi})," for k,(_,d,lo,hi) in nums.items()]+["];"]
    out+=[f"const {actor.upper()}_CHANCE_KEY:&str={fmt(k)};" for actor,k in chance.items()]
    out+=["const THERAPY_KEYS:&[(&str,&str)]=&["]+[f"({fmt(v)},{fmt(k)})," for v,k in therapy.items()]+["];"]
    out+=["const OVERRIDE_GROUPS:&[(&str,&str,&[&str])]=&["]+[f"({fmt(k)},{fmt(g)},&{fmt(names)})," for k,g,names in lists]+["];"]
    (pack/"src/ata_settings_generated.rs").write_text("\n".join(out)+"\n",encoding="utf8")
    return {"integers":list(nums),"player_groups_in_order":[k for k,_,_ in lists]}


def import_config(java,original,destination):
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib
    nums,_,_,lists=schema(java)
    keys={k for k,_,_ in lists}
    with original.open("rb") as stream:table=tomllib.load(stream).get("server",{})
    out={}
    for key,value in table.items():
        if key in nums:
            _,_,lo,hi=nums[key]
            if type(value)!=int or not lo<=value<=hi:raise ValueError(f"Expected integer {lo}..{hi} at server.{key}")
        elif key in keys:
            if not isinstance(value,list) or not all(isinstance(v,str) for v in value):raise ValueError(f"Expected strings at server.{key}")
        else:continue
        out[key]=value
    if not out:raise ValueError("No recognized Java genetic settings")
    destination.parent.mkdir(parents=True,exist_ok=True)
    with destination.open("x",encoding="utf8") as stream:
        json.dump(out,stream,ensure_ascii=False,indent=2)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--import-config",type=Path,required=True)
    p.add_argument("--settings-output",type=Path,required=True)
    args=p.parse_args()
    import_config(Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney",args.import_config,args.settings_output)
