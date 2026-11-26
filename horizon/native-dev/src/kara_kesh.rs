//! Adapts the original hand-device use, living target interaction, and feedback.
use mod_api::{self, *};
use std::{collections::hash_map::RandomState, hash::BuildHasher, sync::{LazyLock, Mutex}};

// Minecraft uses the process-wide Math.random stream to separate coincident centers.
static SEPARATION_RANDOM: LazyLock<Mutex<LegacyRandom>> = LazyLock::new(|| {
    Mutex::new(LegacyRandom::new(RandomState::new().hash_one(()) as i64))
});

include!("kara_kesh_generated.rs");
#[allow(warnings)]
#[path="kara_kesh_rules.rs"]
mod rules;
use rules::KaraKeshRules;

struct KaraKesh;
struct Message { contents: &'static str, color: &'static str, translated: bool }

pub(crate) fn register(registrar: &mut dyn Registrar) {
    for &id in ITEMS {
        let key = registrar.item_key(id);
        registrar.item_part(key,KaraKesh);
    }
    for &(id,contents,color,translated) in MESSAGES {
        let key=registrar.item_key(id);
        registrar.item_part(key,Message{contents,color,translated});
    }
}

pub(crate) fn components(event:&mut ComponentTypesEvent<'_>) {
    event.types.push(MODE.to_owned());
}

fn is_terror(stack:&ItemStack)->bool {
    matches!(stack.components().and_then(|c|c.as_nbt().get(&MODE.into())),Some(Tag::String(v)) if v.to_string_lossy()==TERROR)
}

fn label((key,color,italic):(&str,&str,bool))->Text {
    let mut text=Text::translate(key,vec![]);
    text.style.color=Some(color.into());
    text.style.italic=Some(italic);
    text
}

#[mod_api::horizon_part]
impl ItemPart for Message {
    fn use_item(&self,side:HostSide<'_>,e:&mut UseItemEvent<'_>)->Option<InteractionResult>{
        if let HostSide::Server(host)=side {
            let player=host.player(e.player)?;
            let mut text=if self.translated{Text::translate(self.contents,vec![])}else{Text::literal(self.contents)};
            text.style.color=Some(self.color.into());
            player.action_bar(host,text);
        }
        Some(InteractionResult::Success)
    }
}

#[mod_api::horizon_part]
impl ItemPart for KaraKesh{
    fn use_item(&self,side:HostSide<'_>,event:&mut UseItemEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(host)=side else{return None};
        let player=host.player(event.player)?;
        if !KaraKeshRules::can_switch_mode(true,player.entity().is_shift_key_down(host)?){return None;}
        let slot=if event.hand==Hand::Off{-106}else{i32::try_from(player.selected_slot(host)?).ok()?};
        let target=if is_terror(event.stack){KNOCKBACK}else{TERROR};
        let place=ItemPlace::PlayerSlot{player:event.player,slot};
        let key=ComponentId::new(MODE)?;
        let writer=ItemComponentHandler::new(place,key);
        let commit: Result<(),()> = host.transaction(|host,tx|{
            writer.write(host,tx,Some(Tag::String(target.into()))).then_some(()).ok_or(())
        });
        commit.ok()?;
        player.action_bar(host,label(TIPS[usize::from(target!=TERROR)]));
        Some(InteractionResult::SuccessServer)
    }

    fn item_interact_mob(&self,side:HostSide<'_>,event:&mut ItemInteractMobEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(host)=side else{return None};
        let player=host.players().acting_player()?;
        let target=host.living(host.entity(u32::try_from(event.entity).ok()?)?)?;
        let item=event.stack.item().id(host);
        if !KaraKeshRules::can_affect_target(true,player.has_item_cooldown(host,&item)?,player.entity().is_shift_key_down(host)?){
            return Some(InteractionResult::Fail);
        }
        let level=player.level(host)?;
        let terror=is_terror(event.stack);
        if terror{
            for &(id,duration,amplifier) in EFFECTS{
                let key=host.effect_key(id)?;
                target.add_effect(host,&ActiveEffect::new(key,duration,amplifier,false,true,true));
            }
        }else{
            let pos=player.entity().position(host)?;
            let other=target.entity().position(host)?;
            let amount=STRENGTH*(1.-target.attribute_value(host,"minecraft:knockback_resistance")?);
            if amount>0. {
                let direction = knockback_direction([pos[0]-other[0], pos[2]-other[2]], || {
                    let mut random = SEPARATION_RANDOM.lock().unwrap_or_else(|e| e.into_inner());
                    [(random.next_double()-random.next_double())*0.01,
                     (random.next_double()-random.next_double())*0.01]
                });
                let old=target.entity().velocity(host)?;
                let grounded=target.entity().on_ground(host)?;
                let updated=knockback(old,grounded,amount,direction);
                if !target.entity().set_velocity(host,updated){return Some(InteractionResult::Fail);}
            }
        }
        let _=player.set_item_cooldown(host,&item,TICKS[usize::from(terror)]);
        let mut random=level.random(host)?;
        let (volume,pitch)=sound_args(|| random.next_float());
        level.set_random(host,random);
        target.entity().play_sound(host,SOUND,volume,pitch);
        Some(InteractionResult::Pass)
    }

    fn tooltip(&self,_:&dyn ClientHost,event:&mut TooltipEvent<'_>){
        event.lines.push((label(TIPS[usize::from(!is_terror(event.stack))]),0xffffffff));
        event.lines.extend(TIPS[2..].iter().map(|&tip|(label(tip),0xffffffff)));
    }
}

fn knockback_direction(mut direction: [f64; 2], mut sample: impl FnMut() -> [f64; 2]) -> [f64; 2] {
    while direction[0]*direction[0] + direction[1]*direction[1] < f64::from(1.0e-5_f32) {
        direction = sample();
    }
    direction
}

// Minecraft LivingEntity.knockback uses half the original horizontal momentum, and caps lifting on the ground.
fn knockback([x,y,z]:[f64;3],grounded:bool,amount:f64,[dx,dz]:[f64;2])->[f64;3]{
    let scale=amount/dx.hypot(dz);
    [x*0.5-dx*scale,if grounded{(y*0.5+amount).min(0.4)}else{y},z*0.5-dz*scale]
}

pub(crate) fn left_click(host:&dyn ServerHost)->Flow{
    if let Some(p)=host.players().acting_player() && let Some(mode)=p.game_mode(host)
        && !KaraKeshRules::can_attack_block(mode==GameMode::Creative)
        && host.living(p.entity()).and_then(|living|living.hand_item(host,Hand::Main))
            .is_some_and(|s|ITEMS.contains(&s.item().id(host).as_str())){
        return Flow::Cancel;
    }
    Flow::Continue
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn modes_follow_sneaking_and_item_cooldown(){
        assert!(KaraKeshRules::can_switch_mode(true,true));
        assert!(!KaraKeshRules::can_switch_mode(true,false));
        assert!(KaraKeshRules::can_affect_target(true,false,false));
        assert!(!KaraKeshRules::can_affect_target(true,true,false));
        assert!(!KaraKeshRules::can_affect_target(true,false,true));
        assert!(!KaraKeshRules::can_attack_block(true));
        assert!(KaraKeshRules::can_attack_block(false));
    }
    #[test]
    fn nearby_centers_resample_only_the_independent_direction() {
        assert_eq!(knockback_direction([0.01, 0.0], || unreachable!()), [0.01, 0.0]);
        let mut draws = [[0.001, 0.0], [0.006, -0.002]].into_iter();
        assert_eq!(knockback_direction([0.0, 0.0], || draws.next().unwrap()), [0.006, -0.002]);
        assert!(draws.next().is_none());
    }
    #[test]
    fn minecraft_impulse_respects_ground_and_existing_velocity(){
        assert_eq!(knockback([0.,1.,0.],false,2.,[0.,1.]),[0.,1.,-2.]);
        assert_eq!(knockback([2.,1.,0.],true,2.,[1.,0.]),[-1.,0.4,0.]);
    }
}

