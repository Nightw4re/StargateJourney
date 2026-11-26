"""Extract the Goa'uld stack's saved health display and its native entity prerequisites."""
import json
import re
from stage_machine_harvest import method
from stage_pda_hosts import bindings
from stage_mesh import source


def stage(java, dest):
    common=java/"common"
    item=source(common/"items/GoauldItem.java")
    mob=source(common/"entities/Goauld.java")
    def match(pattern,text):
        m=re.search(pattern,text,re.S)
        if not m: raise ValueError("Unconverted Goa'uld item rule: "+pattern)
        return m
    registry=source(common/"init/ItemInit.java")
    name=match(r'ITEMS.register\("([^"]+)",\s*\(\) -> new GoauldItem\(',registry)[1]
    field=match(r'returnstack.getOrDefault\(DataComponentInit\.(\w+),newCompoundTag\(\)\);',method(item,"getInfoTag"))[1]
    component=match(rf'{field}\s*=\s*register\("([^"]+)",\s*builder -> builder.persistent\(CompoundTag.CODEC\)\)',source(common/"init/DataComponentInit.java"))[1]
    key=match(r'CompoundTagtag=getInfoTag\(stack\);if\(tag!=null&&tag.contains\(Goauld.Info\.(\w+),CompoundTag.TAG_FLOAT\)\)returntag.getFloat\(Goauld.Info\.\1\);return0;',method(item,"getHealth"))[1]
    field_name=match(rf'String {key} = "([^"]+)";',mob)[1]
    cap=match(r'floathealth=getHealth\(stack\);returnhealth>0&&health<Goauld\.(\w+);',method(item,"isBarVisible"))[1]
    maximum=match(rf'float {cap} = ([\d.]+)F;',mob)[1]
    width=match(rf'returnMath.round\(([\d.]+)F\*getHealth\(stack\)/Goauld\.{cap}\);',method(item,"getBarWidth"))[1]
    hue=match(rf'^floatf=Math.max\(0.0F,getHealth\(stack\)/Goauld\.{cap}\);returnMth.hsvToRgb\(f/([\d.]+)F,1.0F,1.0F\);$',method(item,"getBarColor"))[1]
    _,_,carriers=bindings(common)
    use=method(item,"interactLivingEntity")
    expected=('if(player.level().isClientSide())returnsuper.interactLivingEntity(stack,player,target,hand);'
              'GoauldHostcap=target.getCapability(GoauldHost.GOAULD_HOST_CAPABILITY);'
              'if(cap==null||!(targetinstanceofMobmob)||!cap.takeOverHost(stack,mob))returnInteractionResult.FAIL;'
              'target.hurt(player.damageSources().generic(),1);stack.shrink(1);returnInteractionResult.CONSUME;')
    if use!=expected:
        raise ValueError("Review GoauldItem host eligibility, failure and consumption order")
    carriers=[kind for kind in carriers if kind!="minecraft:player"]
    layout={"ITEM":"sgjourney:"+name,"COMPONENT":"sgjourney:"+component,"HEALTH":field_name}
    out=dest/"src/goauld_item_generated.rs"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text("".join(f"const {key}:&str={json.dumps(v)};\n" for key,v in layout.items())+
                   f"const MAX_HEALTH:f32={float(maximum)};\nconst WIDTH:f32={float(width)};\n"
                   f"const MOB_HOSTS:&[&str]=&{json.dumps(carriers)};\n"
                   f"fn display(health:f32)->Option<(i32,f32)> {{\n"
                   f"    (health>0.0 && health<MAX_HEALTH).then(||((WIDTH*health/MAX_HEALTH).round() as i32,"
                   f"(health/MAX_HEALTH).max(0.0)/{float(hue)}))\n}}\n",encoding="utf8")
    return {"stack":layout["ITEM"],"component":layout["COMPONENT"],"max_health":float(maximum),
            "mob_host_candidates":carriers,
            "deferred_living_behavior":["Placement and dropped-stack replacement need a living Goauld AgeableMob with its original AI and saved info. "
                "Successful mob takeover sets host state and target AI before hurting the target or shrinking the stack. "
                "On other mobs the post-interaction item hook returns the original failure without consuming anything. "
                "There is no equivalent post-PASS item callback for player targets."]}

