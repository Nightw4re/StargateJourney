"""Map registered ArrowItem factories to native arrow carriers and the original breakable block tag."""
import json
import re
from stage_assets import read_json, write_json
from stage_machine_harvest import method
from stage_mesh import source


def stage(java, resources, pack):
    common=java/"common"
    registries=common/"init"
    item=source(common/"items/TriniumArrowItem.java")
    arrow=source(common/"entities/TriniumArrow.java")
    def match(pattern,code):
        m=re.search(pattern,code,re.S)
        if not m: raise ValueError("Unconverted trinium arrow source: "+pattern)
        return m
    factory=match(r'public class (\w+) extends ArrowItem\b',item)[1]
    entry=match(rf'(\w+)\s*=\s*ITEMS.register\("([^"]+)",\s*\(\) -> new {factory}\(',source(registries/"ItemInit.java"))
    target=match(r'returnnew(\w+)\(level,owner,ammo.copyWithCount\(1\),weapon\);',method(item,"createArrow"))[1]
    entity=match(rf'\b(\w+)\s*=\s*ENTITIES.register\("([^"]+)",\s*\(\) -> EntityType.Builder.<{target}>of\({target}::new, MobCategory.MISC\)',source(registries/"EntityInit.java"))
    if 'extends AbstractArrow' not in arrow or method(arrow,"getDefaultPickupItem")!=f"returnnewItemStack(ItemInit.{entry[1]}.get());":
        raise ValueError("Changed pickup item for TriniumArrow")
    action=method(arrow,"onHitBlock")
    tagfield=match(r'if\(TriniumArrowRules.breaksBlock\(this.level\(\).getBlockState\(blockHitResult.getBlockPos\(\)\).is\(TagInit.Blocks\.(\w+)\),this.getDeltaMovement\(\).lengthSqr\(\)\)\)this.level\(\).destroyBlock\(blockHitResult.getBlockPos\(\),true\);elsesuper.onHitBlock\(blockHitResult\);',action)[1]
    tag=match(rf'{tagfield}\s*=\s*tag\("([^"]+)"\)',source(registries/"TagInit.java"))[1]
    ammo="sgjourney:"+entry[2]
    registered=read_json(resources/"data/minecraft/tags/item/arrows.json")
    if ammo not in registered["values"]:
        raise ValueError("Original bow ammunition tag changed")
    render=match(rf'EntityRenderers.register\(EntityInit.{entity[1]}.get\(\),\s*(\w+)::new\)',source(java/"StargateJourney.java"))[1]
    texture=match(r'sgjourneyLocation\("([^"]+\.png)"\)',source(java/"client/render/entity"/(render+".java")))[1]
    if not (resources/"assets/sgjourney"/texture).is_file() or not (resources/f"data/sgjourney/tags/block/{tag}.json").is_file():
        raise ValueError("Missing source projectile resources")
    descriptor=pack/f"data/sgjourney/horizon/item/{entry[2]}.json"
    item_data=read_json(descriptor)
    item_data["template"]="minecraft:arrow"
    write_json(descriptor,item_data)
    out=pack/"src/trinium_arrow_generated.rs"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(f'const AMMO:&str={json.dumps(ammo)};\nconst BREAKABLE:&str="sgjourney:{tag}";\n',encoding="utf8")
    return {"ammunition":ammo,"source_projectile":"sgjourney:"+entity[2],"tag":"sgjourney:"+tag,
            "sdk_evidence": {"arrow_renderer": "horizon-client/src/game/mobs/creatures/mod.rs selects spectral, tipped or ordinary arrow textures directly for the native projectile. The pinned EntityRegistrar offers Snowball-style providers and no AbstractArrow renderer factory."},
            "deferred_entity_type":[f"Horizon uses its existing arrow entity for bows. The Java projectile's separate registry ID and texture {texture} require an AbstractArrow type and renderer factory. The pinned content registry only adds Snowball-style thrown types, and register_entity_renderers does not run on vanilla arrows."],
            "manual_validation":["Check native bow and crossbow pickup NBT retains the original ammunition stack; gameplay launch has not been exercised."]}

