"""Convert source graver transformations, tool tiers, tag checks, sounds, and item durability."""
import argparse
import json
from pathlib import Path
import re

from stage_assets import read_json, stage_sounds, stage_translations, write_json
import stage_engraving
from stage_symbol_paper import implements, match


def rules(source, registry):
    java_map = match(source, r'DEFAULT_ENGRAVABLE = ([\s\S]*?)\.build\(\)')
    result = {}
    refs = re.findall(r'\.put\(Blocks\.(\w+), (Blocks|BlockInit)\.(\w+)(?:\.get\(\))?\.defaultBlockState\(\)\)', java_map)
    if not refs or java_map.count(".put(") != len(refs):
        raise ValueError("Unsupported GraverItem transformation. Update conversion before rebasing.")
    for before, owner, after in refs:
        target = ("minecraft:" + after.lower()) if owner == "Blocks" else "sgjourney:" + registry[after]
        result["minecraft:" + before.lower()] = target
    return result


def graver_ability(java):
    ability = match(java, r'GRAVER_ENGRAVE\s*=\s*ItemAbility.get\("([a-z0-9_]+)"\)')
    if not re.search(r'DEFAULT_GRAVER_ACTIONS\s*=\s*ItemInit.ofItemAbilities\(GRAVER_ENGRAVE\)\s*;', java):
        raise ValueError("Review the original graver ability set")
    if not re.search(r'canPerformAction\([^)]*\)\s*\{\s*return DEFAULT_GRAVER_ACTIONS.contains\(itemAbility\);\s*\}', java):
        raise ValueError("Review the original graver ability predicate")
    return ability


def transform_steps(java):
    """Lower the successful ordinary-block branch; a new statement must be reviewed."""
    from stage_machine_harvest import method
    body = method(java, "useOn")
    start = "if(newState!=null){if(isCorrectForEngraving(state)){"
    finish = "returnInteractionResult.sidedSuccess(level.isClientSide);"
    try:
        branch = body.split(start, 1)[1].split(finish, 1)[0]
        public, guarded = branch.split("ItemStackitemstack=context.getItemInHand();if(playerinstanceofServerPlayerserverPlayer){")
    except (IndexError, ValueError) as exc:
        raise ValueError("Review graver transformation control flow") from exc
    if finish not in body or not guarded.endswith("}"):
        raise ValueError("Review graver transformation result or server guard")
    actions = {
        r"level\.playSound\(player,pos,SoundInit\.\w+\.get\(\),SoundSource\.BLOCKS,[\d.]+F,level\.getRandom\(\)\.nextFloat\(\)\*[\d.]+F\+[\d.]+F\)": "Sound",
        r"level\.setBlock\(pos,newState,Block\.UPDATE_ALL_IMMEDIATE\)": "Write",
        r"level\.gameEvent\(player,GameEvent\.BLOCK_CHANGE,pos\)": "Notify",
    }
    server_actions = {
        r"CriteriaTriggers\.PLACED_BLOCK\.trigger\(serverPlayer,pos,itemstack\)": "PlacedCriterion",
        r"itemstack\.hurtAndBreak\(\d+,player,LivingEntity\.getSlotForHand\(context\.getHand\(\)\)\)": "Wear",
    }
    def parse(statements, patterns):
        result = []
        for statement in statements.removesuffix(";").split(";"):
            action = next((name for pattern, name in patterns.items() if re.fullmatch(pattern, statement)), None)
            if action is None:
                raise ValueError("Unsupported graver transformation statement: " + statement)
            result.append(action)
        return result
    return parse(public, actions) + parse(guarded[:-1], server_actions)


def stage(project, out):
    root = project / "src/main/java/net/povstalec/sgjourney/common"
    def source(path):
        return (root/path).read_text(encoding="utf-8")
    java = source("items/GraverItem.java")
    item_init = source("init/ItemInit.java")
    block_init = source("init/BlockInit.java")
    tag_init = source("init/TagInit.java")
    sound_init = source("init/SoundInit.java")
    if "event.setFinalState(newState)" not in source("events/ForgeEvents.java") or "DEFAULT_ENGRAVABLE.get(state.getBlock())" not in source("events/ForgeEvents.java"):
        raise ValueError("Review the original Forge graver modification event")
    classes = {f.stem:f.read_text(encoding="utf-8") for f in (root/"blocks").rglob("*.java")}
    registrations = re.findall(r'DeferredBlock<(\w+)>\s+(\w+)\s*=\s*[\w.]+\("([^"]+)"',block_init)
    blocks = {constant: path for _,constant,path in registrations}
    special = ["sgjourney:"+path for cls,_,path in registrations if implements(classes,cls,("SpecialEngravableBlock",))]
    changes = rules(java,blocks)
    custom = match(java,r'if\(getTier\(\) instanceof ToolMaterialInit tier\)[\s\S]*?case ([\w, ]+) -> true').split(", ")
    checks = re.findall(r'if\(state\.is\(TagInit\.Blocks\.(\w+)\)\)[\s\S]*?case ([\w, ]+) -> true;',java)
    if java.count("if(state.is(") != len(checks) or not checks:
        raise ValueError("Unsupported GraverItem tag precedence")
    tags = [("sgjourney:"+match(tag_init,name + r' = tag\("([^"]+)"'), tiers.split(", ")) for name,tiers in checks]
    items = re.findall(r'DeferredItem<GraverItem>\s+\w+\s*=\s*ITEMS\.register\("([^"]+)",\s*\(\) -> new GraverItem\((Tiers|ToolMaterialInit)\.(\w+),',item_init)
    if not items or len(items) != item_init.count("DeferredItem<GraverItem>"):
        raise ValueError("Unsupported graver registration")
    lines = []
    q = json.dumps
    lines.append("#[derive(Clone,Copy)] pub enum Step { Sound, Write, Notify, PlacedCriterion, Wear }")
    lines.append("pub const ACTIONS: &[Step] = &[" + ",".join("Step::" + step for step in transform_steps(java)) + "];")
    ability = graver_ability(java)
    lines.append(f"pub const ABILITY: &str = {q(ability)};")
    lines.append("pub const SPECIAL: &[&str] = &[" + ",".join(map(q,special)) + "];")
    lines.append("pub const TAGS: &[&str] = &[" + ",".join(q(tag) for tag,_ in tags) + "];")
    lines.append("pub const CHANGES: &[(&str,&str)] = &[" + ",".join(f"({q(k)},{q(v)})" for k,v in changes.items()) + "];")
    lines.append("pub const GRAVERS: &[(&str,&str,bool)] = &[")
    graver_items = {}
    for path, owner, tier in items:
        custom_tier = owner=="ToolMaterialInit"
        descriptor = out/f"data/sgjourney/horizon/item/{path}.json"
        components = read_json(descriptor).get("components", {})
        uses = components.get("minecraft:max_damage")
        if type(uses) is not int or uses <= 0 or components.get("minecraft:damage") != 0:
            raise ValueError(f"Tiered tool conversion missing durability for {path}")
        item = "sgjourney:"+path
        graver_items[item] = uses
        lines.append(f'({q(item)},{q(tier)},{str(custom_tier).lower()}),')
    lines += ["];","pub fn allowed(tier:&str, custom:bool, in_tag: impl Fn(&str)->bool)->bool {"]
    pattern = lambda names:"|".join(map(q,names))
    lines.append(f'if custom {{return matches!(tier,{pattern(custom)})}}')
    for tag,tiers in tags:
        lines.append(f'if in_tag({q(tag)}) {{return matches!(tier,{pattern(tiers)})}}')
    lines.append("true }")
    event = match(java,r'playSound\(player, pos, SoundInit\.(\w+)\.get\(\)')
    sound = "sgjourney:"+match(sound_init,event+r' = registerSoundEvent\("([^"]+)"')
    lines.append(f"pub const SOUND:&str={q(sound)};")
    low = match(java, r'Component.translatable\("([^"]+)"')
    lines.append(f"pub const LOW:&str={q(low)};")
    pitch = re.search(r'SoundSource.BLOCKS, ([\d.]+)F, level.getRandom\(\).nextFloat\(\) \* ([\d.]+)F \+ ([\d.]+)F',java)
    if not pitch or 'Block.UPDATE_ALL_IMMEDIATE' not in java or 'GameEvent.BLOCK_CHANGE' not in java:
        raise ValueError("Review changed graver block write, event, or sound")
    lines.append("pub const SOUND_PARAMS:[f32;3]=["+",".join(pitch.groups())+"];")
    lines.append("pub const WEAR:i32="+match(java,r'itemstack.hurtAndBreak\((\d+),')+";")
    (out/"src").mkdir(exist_ok=True)
    (out/"src/gravers_generated.rs").write_text("\n".join(lines)+"\n",encoding="utf-8")
    assets=project/"src/main/resources/assets/sgjourney"
    pack=out/"assets/sgjourney"
    (pack/"lang").mkdir(parents=True,exist_ok=True)
    stage_sounds(assets,pack,[sound])
    stage_translations(assets,pack,[low])
    return {
        "gravers": graver_items, "transformations": changes, "tierTags": [tag for tag, _ in tags],
        "engraving": stage_engraving.stage(project, out), "specialBlocks": special, "item_ability": ability,
        "sdk_gaps": {
            "minecraft:placed_block criterion": (
                "The original graver triggers it with the held tool after replacing the block. "
                "Horizon PlayerRef::trigger_criterion rejects minecraft IDs, and "
                "player_place_block explicitly does not trigger placed_block."
            ),
            "immediate client re-render flag": (
                "Horizon BlockUpdateFlags has neighbor and client notifications but no UPDATE_IMMEDIATE."
            ),
            "custom block tool transformation": (
                "Horizon can answer the imported graver ability for an item. "
                "LevelRef::block_transform only previews built-in ToolAbility variants; "
                "there is no graver variant or non-simulated custom block-tool dispatch."
            ),
        },
    }


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for opt in ("stage","report"):
        parser.add_argument("--"+opt, type=Path, required=True)
    args=parser.parse_args()
    report=read_json(args.report)
    report["gravers"]=stage(Path(__file__).resolve().parents[1],args.stage)
    overlays = report["gravers"]["engraving"]["glyph_overlays"]
    paper_missing = set(report.get("symbol_paper", {}).get("deferred_original_textures", ()))
    shared = paper_missing.intersection(overlays["deferred_original_textures"])
    overlays["shared_missing_symbol_paper_textures"] = sorted(shared)
    overlays["deferred_original_textures"] = [ref for ref in overlays["deferred_original_textures"] if ref not in shared]
    for block in overlays["rendered_blocks"]:
        report.get("deferred_model_overlays", {}).pop(block, None)
        report.get("deferred_block_behavior", {}).pop(block, None)
    write_json(args.report,report)

