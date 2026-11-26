//! Adapter for GraverItem and ForgeEvents.onBlockModified.
use mod_api::{BlockUpdateFlags, CanPerformActionEvent, EquipmentSlot, GameEventContext, GameMode, Hand,
    Host, HostSide, InteractionResult, ItemPart, RandomSource, Registrar, ServerHost, SoundSource,
    Text, UseOnEvent};

#[path="gravers_generated.rs"]
mod original;
#[path="engraving.rs"] pub(crate) mod engraving;

struct Graver { tier: &'static str, custom: bool }

pub(crate) fn register(registrar:&mut dyn Registrar, registry: crate::gate_registry::GateRegistry) {
    engraving::register(registrar, registry);
    for &(id,tier,custom) in original::GRAVERS {
        let key=registrar.item_key(id);
        registrar.item_part(key,Graver{tier,custom});
    }
}

#[mod_api::horizon_part]
impl ItemPart for Graver {
    fn can_perform_action(&self, _: &dyn Host, event: &mut CanPerformActionEvent<'_>) {
        event.can_perform = event.ability == original::ABILITY;
    }

    fn use_on(&self, side:HostSide<'_>, e:&mut UseOnEvent<'_>)->Option<InteractionResult> {
        let HostSide::Server(host) = side else {return None};
        self.engrave(host,e)
    }
}

impl Graver {
    fn engrave(&self, host:&mut dyn ServerHost, e:&UseOnEvent<'_>)->Option<InteractionResult> {
        let player=host.player(e.player)?;
        let level=player.level(host)?;
        let state=host.block_state_string(level.block_state(host,e.pos)?)?;
        let id=state.split('[').next()?;
        let replacement=original::CHANGES.iter().find(|(before,_)| *before==id);
        if replacement.is_none() && !original::SPECIAL.contains(&id) {return Some(InteractionResult::Fail)}
        let key=host.block_key(id)?;
        if !original::allowed(self.tier,self.custom,|tag| host.block_in_tag(key,tag)==Some(true)) {
            let mut msg=Text::translate(original::LOW,vec![]);
            msg.style.color=Some("red".into());
            let _=player.action_bar(host,msg);
            return Some(InteractionResult::Fail)
        }
        // Special blocks run their own Java screens, which must commit an engraving before wear.
        let Some((_,target))=replacement else {return engraving::open(host,e.player,e.hand,e.pos,&state)};
        let after=host.block_state_id(target)?;
        let at=e.pos.map(|n| f64::from(n)+0.5);
        for &action in original::ACTIONS {
            use original::Step;
            match action {
                Step::Sound => {
                    let [volume,spread,base]=original::SOUND_PARAMS;
                    if let Some(pitch)=level.with_random(host,|rng|rng.next_float()*spread+base) {
                        let _=level.play_sound(host,original::SOUND,at,SoundSource::Blocks,volume,pitch);
                    }
                }
                Step::Write => {
                    // Java ignores setBlock's boolean; Horizon errors indicate an unavailable level/state.
                    if level.set_block(host,e.pos,after,BlockUpdateFlags::NEIGHBORS|BlockUpdateFlags::CLIENTS).is_err() {
                        return Some(InteractionResult::Fail);
                    }
                }
                Step::Notify => {
                    let _=level.game_event(host,"minecraft:block_change",at,
                        GameEventContext{source_entity:Some(player.entity()),affected_state:None});
                }
                Step::PlacedCriterion => {} // Horizon rejects vanilla criterion IDs.
                Step::Wear => {
                    if player.game_mode(host)!=Some(GameMode::Creative) {
                        let slot=if e.hand==Hand::Off {EquipmentSlot::OffHand} else {EquipmentSlot::MainHand};
                        if let Some(living)=host.living(player.entity()) {
                            let _=living.hurt_and_break(host,slot,original::WEAR);
                        }
                    }
                }
            }
        }
        Some(InteractionResult::SuccessServer)
    }
}

