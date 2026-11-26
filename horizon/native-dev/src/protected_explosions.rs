//! Filter the native affected-block list using ForgeEvents.onDetonate's original removeIf.
use mod_api::{Host,LevelRef,ServerHost,Tag};
use std::sync::{OnceLock,RwLock};
use crate::common_config::{OptionSpec,Values};

include!("protected_explosions_generated.rs");
#[path="protected_inventory.rs"]pub(crate) mod inventory;
fn allows_energy_inventory(protected:bool)->bool {
    !protected || settings().read().unwrap().value(&OPTIONS[ACCESS])!=0
}
static SETTINGS:OnceLock<RwLock<Values>>=OnceLock::new();
fn settings()->&'static RwLock<Values>{SETTINGS.get_or_init(||RwLock::new(Values::default()))}

pub(crate) fn load(host:&dyn Host) {
    *settings().write().unwrap()=Values::load(host,"stargatejourney_dev/protected-permissions.tsv",OPTIONS);
}

pub(crate) fn command_target(id: &str) -> Option<(bool,u8)> {
    let (_, _, gate) = RULES.iter().find(|row| row.0 == id)?;
    Some((*gate, required(id, 0)))
}
pub(crate) fn protection_field() -> &'static str { PROTECTED }
pub(crate) fn may_change(protected: bool, permission: u8, required: u8) -> bool {
    !player_keeps(protected, permission >= required)
}

pub(crate) fn required(id:&str, original:u8)->u8 {
    let index=RULES.iter().find(|&&(block,_,_)|block==id).and_then(|row|row.1);
    index.map_or(original,|i|settings().read().unwrap().value(&OPTIONS[i]) as u8)
}
pub(crate) fn required_at(host:&dyn ServerHost,level:LevelRef,pos:[i32;3],original:u8)->u8 {
    let Some(state)=level.block_state(host,pos).and_then(|s|host.block_state_string(s)) else{return original};
    required(state.split('[').next().unwrap_or(&state),original)
}
#[derive(Clone,Copy)]
pub(crate) enum Source { Other, Player(u8), Unavailable }
impl Source {
    pub(crate) fn capture(host:&mut dyn ServerHost,id:Option<u32>)->Self {
        let Some(id)=id else{return Self::Other};
        let Some(uuid)=host.entity(id).and_then(|e|e.uuid(host)) else{return Self::Unavailable};
        match host.player(uuid) {
            None=>Self::Other,
            Some(player)=>player.permission_level(host).map_or(Self::Unavailable,Self::Player),
        }
    }
}
pub(crate) fn filter(host:&mut dyn ServerHost,level:LevelRef,owner:Source,blocks:&mut Vec<[i32;3]>) {
    let values=settings().read().unwrap();
    let rules:Vec<_>=RULES.iter().filter_map(|&(id,required,uses_gate)|{
        Some((host.block_key(id)?,(required,uses_gate)))
    }).collect();
    blocks.retain(|&pos| {
        let Some(state)=level.block_state(host,pos) else{return true};
        let Some(&(_,(required,shield)))=rules.iter().find(|(key,_)|*key==state.block()) else{return true};
        let non_player_keeps=!non_player(values.value(&OPTIONS[IGNORE])!=0);
        if let Source::Other=owner{return non_player_keeps}
        if let Source::Unavailable=owner {
            if non_player_keeps{return true}
            // Remove only when both possible Java owners remove this position.
            if required.is_some_and(|i|values.value(&OPTIONS[i])>0){return true}
        }
        let player=if let Source::Player(level)=owner {level} else {0};
        let Some(required)=required else{return false};
        let pos=if shield {
            let Some(state)=host.block_state_string(state) else{return true};
            let Some(base)=crate::milky_way::iris::protection_owner(host,level,pos,&state) else{return false};
            base
        } else {pos};
        let protected=host.block_entity(level,pos).and_then(|be|be.data(host)).is_some_and(|nbt|
            matches!(nbt.get(&PROTECTED.into()),Some(Tag::Byte(value)) if *value!=0));
        player_keeps(protected,i64::from(player)>=values.value(&OPTIONS[required]))
    });
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn original_affected_list_remove_if_keeps_unauthorized_players_blocks() {
        assert!(!player_keeps(false,false));
        assert!(!player_keeps(false,true));
        assert!(player_keeps(true,false));
        assert!(!player_keeps(true,true));
        assert!(non_player(false));
        assert!(!non_player(true));
    }
    #[test] fn default_permissions_and_per_world_overrides_work_for_each_registry_family() {
        for &(id,required,_) in RULES {
            let Some(i)=required else{continue};
            assert_eq!(Values::default().value(&OPTIONS[i]),0,"{id}");
            let changed=Values::decode(OPTIONS,&format!("{}\t3\n",OPTIONS[i].key)).unwrap();
            assert_eq!(changed.value(&OPTIONS[i]),3);
        }
        assert!(is_gate_base("sgjourney:universe_stargate"));
        assert!(!is_gate_base("sgjourney:universe_shielding"));
    }
}
