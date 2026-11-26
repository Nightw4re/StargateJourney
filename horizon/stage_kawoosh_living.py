"""Generate the living-entity kawoosh hitbox and ordered Java effects."""
import json
import re

from stage_mesh import methods, source
from stage_machine_harvest import method
from stage_creative_settings import Settings


def body(code, name, result):
    return re.sub(r"\s+", "", next(methods(code, name, result)))


def settings(common):
    gate = source(common/"block_entities/stargate/AbstractStargateEntity.java")
    guard = method(gate, "doKawoosh")
    field = re.search(r"if\(CommonStargateConfig\.(\w+)\.get\(\)\)disintegrateEntities\(", guard)
    if not field:
        raise ValueError("Review the Java entity pulse config guard")
    schema = Settings(common)
    key = schema.reference("CommonStargateConfig", field[1])
    kind, default, _, _ = schema.rows[key]
    if kind != "Bool":
        raise ValueError("Expected BooleanValue for the entity pulse")
    return key, bool(default)


def stage(common, pack, amplitudes):
    gate = source(common/"block_entities/stargate/AbstractStargateEntity.java")
    hit = body(gate, "disintegrateEntities", "void")
    number = r"(-?\d+(?:\.\d+)?)"
    # Read the four independent relative offsets and clamp. Refuse changed
    # vector composition or event ordering, including an added cancel branch.
    pattern = (r"Vec3centerVector=this\.getCenter\(\);Vec3backVector=centerVector\.relative\(axisDirection,"+number+
        r"\)\.relative\(Orientation\.getCenterDirection\(getDirection\(\),getOrientation\(\)\),"+number+
        r"\);frontMultiplier=frontMultiplier>"+number+r"\?"+number+
        r":frontMultiplier;Vec3facingVector=Orientation\.getForwardVector\(direction,getOrientation\(\)\);"
        r"facingVector=facingVector\.multiply\(frontMultiplier,frontMultiplier,frontMultiplier\);"
        r"facingVector=facingVector\.add\(centerVector\);facingVector=facingVector\.relative\(axisDirection,"+number+
        r"\)\.relative\(Orientation\.getCenterDirection\(getDirection\(\),getOrientation\(\)\),"+number+
        r"\);AABBkawooshHitbox=newAABB\(backVector\.x\(\),backVector\.y\(\),backVector\.z\(\),"
        r"facingVector\.x\(\),facingVector\.y\(\),facingVector\.z\(\)\);"
        r"this\.level\.getEntitiesOfClass\(Entity\.class,kawooshHitbox\)\.stream\(\)\.forEach\(entity->\{"
        r"if\(shouldDisintegrate\(entity\)&&entity\.isAlive\(\)\)\{if\(entityinstanceofPlayerplayer\)"
        r"player\.awardStat\(StatisticsInit\.(\w+)\.get\(\)\);entity\.hurt\(DamageSourceInit\.damageSource\("
        r"level\.getServer\(\),DamageSourceInit\.(\w+)\),Float\.MAX_VALUE\);entity\.kill\(\);\}\}\);")
    m = re.fullmatch(pattern, hit)
    filt = re.fullmatch(r"if\(entityinstanceofPlayerplayer&&player\.isCreative\(\)\)returnfalse;"
        r"if\(!CommonStargateConfig\.\w+\.get\(\)&&entityinstanceofItemEntity\)returnfalse;"
        r"if\(entity\.getType\(\)\.is\(TagInit\.Entities\.(\w+)\)\)returnfalse;returntrue;",
        body(gate, "shouldDisintegrate", "boolean"))
    if not m or not filt:
        raise ValueError("Review upstream kawoosh entity selection, bounds or hit order")
    back_x, back_y, threshold, limit, front_x, front_y = map(float, m.groups()[:6])
    def identifier(file, pattern):
        found = re.search(pattern, source(common/"init"/file))
        if not found:
            raise ValueError("Review Java registration in "+file)
        return "sgjourney:"+found[1]
    stat = identifier("StatisticsInit.java", rf'\b{m[7]}\s*=\s*STATISTICS\.register\("([^"]+)"')
    dmg = identifier("DamageSourceInit.java", rf'\b{m[8]}\s*=\s*ResourceKey\.create\(Registries\.DAMAGE_TYPE,\s*StargateJourney\.sgjourneyLocation\("([^"]+)"')
    immune = identifier("TagInit.java", rf'EntityType<\?>\s*>\s+{filt[1]}\s*=\s*tag\("([^"]+)"')
    depths = [limit if v > threshold else v for v in amplitudes]
    out = f"""const FRONTS: &[f64] = &{depths};
const BACK: [f64;2] = [{back_x},{back_y}];
const FRONT: [f64;2] = [{front_x},{front_y}];
const STAT: &str = {json.dumps(stat)};
const IMMUNE: &str = {json.dumps(immune)};
const LIVING_DAMAGE: [&str;2] = [{json.dumps(dmg)},"minecraft:generic_kill"];
"""
    (pack/"src/kawoosh_living_generated.rs").write_text(out, encoding="utf8")
    return {"source":"AbstractStargateEntity.disintegrateEntities + LivingEntity.kill", "damage":dmg,
            "stat":stat,"immunity_tag":immune,"living_only":True,
            "deferred_runtime":{"nonstandard_kill": (
                "The pinned entity API has no virtual kill call. Vanilla Entity and ArmorStand remove the victim "
                "before emitting ENTITY_DIE with that victim as the source, but Horizon invalidates its handle on "
                "removal. Ender Dragons and End Crystals also update their fight. The bounding-box query omits "
                "item frames, paintings and tridents. Custom living entities may override kill or its side effects."
            )}}
