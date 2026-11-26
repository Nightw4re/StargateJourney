"""Read the Kara Kesh's two modes, interactions and tooltips, and simple declarative item messages."""
import json
import re
from stage_assets import stage_translations
from stage_dhd_crystals import registered_items
from stage_machine_harvest import method
from stage_mesh import source


def stage(java, assets, pack):
    common = java / "common"
    active = registered_items(java)
    code = source(common / "items/KaraKeshItem.java")
    components = source(common / "init/DataComponentInit.java")
    def need(pattern, body):
        match = re.search(pattern,body,re.S)
        if not match:
            raise ValueError("Changed original Kara Kesh rule: "+pattern)
        return match
    modes=dict(re.findall(r'([A-Z_]+)\("([^"]+)"\)',code))
    default=need(r'returnstack.getOrDefault\(DataComponentInit\.(\w+),Mode\.(\w+)\);',method(code,"getMode"))
    key=need(rf'{default[1]}\s*=\s*register\("([^"]+)",\s*builder -> builder.persistent\(KaraKeshItem.Mode.CODEC\)\)',components)[1]
    if method(code,"canUse")!="returntrue;" or method(code,"canAttackBlock")!="returnKaraKeshRules.canAttackBlock(player.isCreative());":
        raise ValueError("Changed Kara Kesh user restrictions")
    interact = method(code,"interactLivingEntity")
    guard="if(KaraKeshRules.canAffectTarget(canUse(player),player.getCooldowns().isOnCooldown(this),player.isShiftKeyDown()))"
    if not interact.startswith(guard) or not interact.endswith("returnInteractionResult.PASS;}returnInteractionResult.FAIL;"):
        raise ValueError("Changed Kara Kesh interaction result or permission checks")
    knock=need(r'if\(getMode\(stack\)==Mode\.(\w+)\)\{target.knockback\(([\d.]+)F,player.getX\(\)-target.getX\(\),player.getZ\(\)-target.getZ\(\)\);player.getCooldowns\(\).addCooldown\(this,(\d+)\);\}',interact)
    effects=re.findall(r'target.addEffect\(newMobEffectInstance\(MobEffects\.(\w+),(\d+),(\d+)\)\);',interact)
    keys={"BLINDNESS":"blindness","WITHER":"wither","MOVEMENT_SLOWDOWN":"slowness"}
    if interact.count("target.addEffect(")!=len(effects) or not effects:
        raise ValueError("Unconverted Kara Kesh target effect")
    branch=need(r'else\{(?:target.addEffect\([^;]+;\s*)+player.getCooldowns\(\).addCooldown\(this,(\d+)\);\}',interact)
    sound=need(r'target.playSound\(SoundEvents\.(\w+),([\d.]+)F,player.level\(\).random.nextFloat\(\)\*([\d.]+)F\+([\d.]+)F\);',interact)
    if not knock.end() <= branch.start() < branch.end() <= sound.start() or interact.count("target.playSound(") != 1:
        raise ValueError("Changed order of Kara Kesh action, cooldown, or sound")
    if sound[1]!="BLAZE_SHOOT": raise ValueError("Unmapped Minecraft sound "+sound[1])
    toggle=need(r'setMode\(stack,oldMode==Mode\.(\w+)\?Mode\.(\w+):Mode\.(\w+)\);',method(code,"use"))
    if toggle[1]!=knock[1] or toggle[3]!=toggle[1] or default[2]!=knock[1]: raise ValueError("Original mode roles changed")
    tips=re.findall(r'Component.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.(\w+)\)(\.withStyle\(ChatFormatting.ITALIC\))?',method(code,"appendHoverText"))
    if len(tips)<2 or not re.search(rf'if\(getMode\(stack\)==Mode\.{toggle[2]}\)',method(code,"appendHoverText")):
        raise ValueError("Cannot identify Kara Kesh mode tooltip")
    t=method(code,"use")
    if "KaraKeshRules.canSwitchMode(canUse(player),player.isShiftKeyDown())" not in t or [row[:2] for row in tips[:2]]!=re.findall(r'displayClientMessage\(Component.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.(\w+)\),true\)',t):
        raise ValueError("Original mode feedback differs from tooltip")
    messages=[]
    for path in sorted((common/"items").glob("*.java")):
        if path.stem not in active: continue
        item=source(path)
        if not re.search(r'InteractionResultHolder<ItemStack>\s+use\(',item): continue
        body=method(item,"use")
        # Match the entire callback. Never discard additional item behavior.
        m=re.fullmatch(r'ItemStackstack=player.getItemInHand\(usedHand\);player.displayClientMessage\(Component\.(literal|translatable)\("([^"]+)"\).withStyle\(ChatFormatting\.(\w+)\),true\);returnInteractionResultHolder.success\(stack\);',body)
        if m:
            # method() removes whitespace including inside Java literals. Read the text from the source.
            raw=need(r'displayClientMessage\(Component\.(?:literal|translatable)\("([^"]+)"\)',item)[1]
            messages.extend((i,raw,m[3].lower(),m[1]=="translatable") for i in active[path.stem])
    name=active["KaraKeshItem"]
    quote=json.dumps
    rust="const ITEMS:&[&str]=&"+quote(name)+";\n"
    rust+=f'const MODE:&str="sgjourney:{key}";\nconst KNOCKBACK:&str="{modes[knock[1]]}";\nconst TERROR:&str="{modes[toggle[2]]}";\n'
    rust+=f'const STRENGTH:f64={float(knock[2])};\nconst TICKS:[i32;2]=[{knock[3]},{branch[1]}];\n'
    rust+='const EFFECTS:&[(&str,i32,i32)]=&['+",".join(f'("minecraft:{keys[k]}",{n},{a})' for k,n,a in effects)+'];\n'
    rust+=f'const SOUND:&str="minecraft:entity.blaze.shoot";\nfn sound_args(draw: impl FnOnce() -> f32) -> (f32, f32) {{ ({sound[2]}_f32, draw() * {sound[3]}_f32 + {sound[4]}_f32) }}\n'
    rust+='const TIPS:&[(&str,&str,bool)]=&['+",".join(f'({quote(k)},{quote(c.lower())},{str(bool(i)).lower()})' for k,c,i in tips)+'];\n'
    rust+='const MESSAGES:&[(&str,&str,&str,bool)]=&['+",".join(f'({quote(k)},{quote(t)},{quote(c)},{str(tr).lower()})' for k,t,c,tr in messages)+'];\n'
    stage_translations(assets,pack/"assets/sgjourney",[row[0] for row in tips]+[t for _,t,_,tr in messages if tr])
    path=pack/"src/kara_kesh_generated.rs"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(rust,encoding="utf8")
    return {"items":name,"component":"sgjourney:"+key,"effects":[keys[k] for k,_,_ in effects],
            "declarative_messages":[k for k,*_ in messages],
            "deferred_target_types":["Java calls the item after the living target passes its own interaction. Horizon item_interact_mob provides that result for native Mob only. Players and armor stands lack an equivalent callback; entity_interact and entity_interact_specific both precede the target interaction."],
            "deferred_external_knockback_hook":["Java LivingEntity.knockback lets NeoForge listeners cancel or adjust the strength and direction. The pinned SDK exposes the living_knockback listener but no dispatch method. EntityRef.set_velocity and EntityRef.push update motion directly."]}

