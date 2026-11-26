"""Stage Java VillagerInit professions, complete workstation selectors and regular MerchantOffers."""
import argparse
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path
from stage_assets import read_json,stage_translations,write_json
from stage_mesh import source
from stage_treasure_maps import Maps

ID=r"[\w.]+"
STACK=r"(Items|BlockInit)\.(\w+)(?:\.get\(\))?,\s*(\d+)"
OFFER=re.compile(r"new MerchantOffer\(new ItemCost\("+STACK+r"\), new ItemStack\("+STACK+r"\), (\d+), (\d+), ([\d.]+)F\)")

def stage(project,out,config_file=None):
    java=project/"src/main/java/net/povstalec/sgjourney/common"
    resources=project/"src/main/resources/assets"
    registry=source(java/"init/VillagerInit.java")
    blocks=dict(re.findall(r'\b(\w+) = register\w*Block\("([^"]+)"',source(java/"init/BlockInit.java")))
    events=source(java/"events/ForgeEvents.java")
    namespace=re.search(r'MODID\s*=\s*"([^"]+)"',source(java.parent/"StargateJourney.java"))[1]
    qualify=lambda name:f"{namespace}:{name}"
    def item(owner,name):
        return "minecraft:"+name.lower() if owner=="Items" else qualify(blocks[name])
    pois={constant:(id,blocks[block],int(capacity),int(distance))
          for constant,id,block,capacity,distance in re.findall(
              r'(\w+) = POI_TYPES.register\("([^"]+)",\s*\(\) -> new PoiType\(ImmutableSet.copyOf\(BlockInit.(\w+).get\(\).getStateDefinition\(\).getPossibleStates\(\)\), (\d+), (\d+)\)\)',registry)}
    professions=re.findall(r'(\w+) = VILLAGER_PROFESSIONS.register\("([^"]+)",\s*\(\) -> new VillagerProfession\("([^"]+)", x -> x.value\(\) == (\w+).get\(\), x -> x.value\(\) == (\w+).get\(\),\s*ImmutableSet.of\(\), ImmutableSet.of\(\), SoundEvents\.(\w+)\)\)',registry)
    if len(professions)!=registry.count("= VILLAGER_PROFESSIONS.register(") or len(pois)!=registry.count("= POI_TYPES.register("):
        raise ValueError("Unsupported VillagerInit profession or POI definition")
    branches=re.findall(r'if\(event.getType\(\) == (VillagerInit|VillagerProfession)\.(\w+)(?:.get\(\))?\)\s*(\w+)\(event\);',events)
    by_var={v:p for v,p,*_ in professions}
    assets=resources/namespace
    entries=[];emitted_pois=[];offer_count=0;deferred=[]
    maps = Maps(java, project, out, namespace, config_file)
    trade_levels=defaultdict(list)
    for owner,constant,callback in branches:
        profession=by_var[constant] if owner=="VillagerInit" else constant.lower()
        method=re.search(r"void "+callback+r"\(VillagerTradesEvent event\)\s*\{([^}]+)\}",events)[1]
        tiers=dict(re.findall(r'(\w+) = trades.get\((\d+)\);',method))
        by_tier=defaultdict(list)
        for var,expr in re.findall(r'(\w+)\.add\(([^;\n]+)\);',method):
            tier=int(tiers[var])
            if "new TreasureMapForEmeraldsTrade" in expr:
                by_tier[tier].append(maps.add(expr, profession, tier))
                continue
            m=OFFER.search(expr)
            if not m or owner!="VillagerInit":raise ValueError(f"Unsupported trade {expr}")
            a,ia,na,b,ib,nb,uses,xp,discount=m.groups()
            cost,result=item(a,ia),item(b,ib)
            name=f"{profession}/{tier}/{ia.lower()}_{ib.lower()}"
            if qualify(name) in by_tier[tier]:raise ValueError(f"Duplicate generated trade {name}")
            write_json(out/f"data/{namespace}/villager_trade/{name}.json",{
                "wants":{"id":cost,"count":int(na)},"gives":{"id":result,"count":int(nb)},
                "max_uses":int(uses),"xp":int(xp),"reputation_discount":float(discount)})
            by_tier[tier].append(qualify(name));offer_count+=1
        for tier,offers in sorted(by_tier.items()):
            key=f"{profession}/level_{tier}"
            tag_namespace = namespace if owner == "VillagerInit" else "minecraft"
            write_json(out/f"data/{tag_namespace}/tags/villager_trade/{key}.json",{"values":offers})
            if owner != "VillagerInit":
                continue
            write_json(out/f"data/{namespace}/trade_set/{key}.json",{
                "amount":2,"random_sequence":qualify(f"trade_set/{key}"),"trades":"#"+qualify(key)})
            trade_levels[profession].append((tier,qualify(key)))
    for _,prof,name,held,acquired,sound in professions:
        if held!=acquired or held not in pois or name!=prof:raise ValueError(f"Unsupported POI selectors for {prof}")
        poi,block,capacity,distance=pois[held]
        if (capacity,distance)!=(1,1):raise ValueError("Native custom workstation ticket/range has no public override")
        key=qualify(prof)
        sound="minecraft:entity.villager.work_"+sound.removeprefix("VILLAGER_WORK_").lower()
        tiers="&["+",".join(f"({level},{json.dumps(id)})" for level,id in trade_levels[prof])+"]"
        entries.append("("+",".join(map(json.dumps,(key,qualify(poi),qualify(block),sound)))+","+tiers+")")
        emitted_pois.append(qualify(poi))
        for mob in ("villager","zombie_villager"):
            path=Path(f"textures/entity/{mob}/profession/{prof}.png")
            if (assets/path).exists():
                dest=out/"assets"/namespace/path
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(assets/path,dest)
        stage_translations(assets,out/"assets"/namespace,[f"entity.minecraft.villager.{namespace}.{prof}"])
    src=out/"src/villager_professions_generated.rs"
    src.parent.mkdir(parents=True,exist_ok=True)
    src.write_text("// From VillagerInit.java and ForgeEvents.java.\npub const PROFESSIONS:&[(&str,&str,&str,&str,&[(u8,&str)])]=&[\n"+",\n".join(entries)+"\n];\n",encoding="utf-8")
    maps.finish()
    return {"map_offers":maps.offers,"registered_poi":emitted_pois,"professions":len(entries),"ordinary_offers":offer_count,
            "trade_levels":dict(trade_levels),"deferred_map_offers":deferred,
            "deferred_map_diagnostics":["SchrodingersMapItem.findOriginalSpawnPosition first checks WorldGenOptions.generateStructures and then chooses the first live UniqueStructurePlacement across the target tag's ordered structures. Horizon's pinned SDK exposes the seed and nearest structure, but neither the world's generation-enabled flag nor its ordered per-structure placements. The generated bounds alone cannot establish which coordinates to display."]}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage",type=Path,required=True);parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--generation-config",type=Path)
    args=parser.parse_args();report=read_json(args.report)
    report["villager_professions"]=stage(Path(__file__).resolve().parents[1],args.stage,args.generation_config)
    write_json(args.report,report)

