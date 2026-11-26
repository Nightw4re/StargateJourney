//! Explosion drops use the nearest override in each registered Java block's ancestry.
use mod_api::{BlockKey,BlockPart,CanDropFromExplosionEvent,Flow,LevelHost,LevelWriteHost,OnBlockExplodedEvent,RandomTickEvent,Registrar,ServerHost,TickBlockEvent};
use std::{collections::BTreeMap,sync::Arc};
#[path="ore_reactions.rs"]mod reactions;
pub(crate) use reactions::{clear,detonate,flush,start};

include!("explosive_ores_generated.rs");

pub(super) fn register(registrar: &mut dyn Registrar) {
    let keys=Arc::new(EXPLOSION_LOOT.iter().map(|&(id,_)|(id,registrar.block_key(id))).collect::<BTreeMap<_,_>>());
    for &(id,drops) in EXPLOSION_LOOT{
        let key=keys[id];
        registrar.block_part(key,Ore{id,drops,key,keys:keys.clone()});
    }
}

struct Ore {id:&'static str,drops:bool,key:BlockKey,keys:Arc<BTreeMap<&'static str,BlockKey>>}

#[mod_api::horizon_part]
impl BlockPart for Ore {
    fn tick_block(&self,host:&mut dyn LevelWriteHost,e:&mut TickBlockEvent)->Flow{
        reactions::scheduled(host,e,self.key,self.id)
    }
    fn random_tick(&self,host:&mut dyn LevelWriteHost,e:&mut RandomTickEvent)->Flow{
        if reactions::rules(self.id).is_some_and(|r|r.1==reactions::Kind::Radiating){
            return reactions::random_tick(host,e,&self.keys)
        }
        Flow::Continue
    }
    fn on_block_exploded(&self,host:&mut dyn ServerHost,e:&mut OnBlockExplodedEvent<'_>){
        if reactions::rules(self.id).is_some_and(|r|r.1==reactions::Kind::Radiating){reactions::hit(host,e)}
    }
    fn can_drop_from_explosion(&self, _: &dyn LevelHost, _: &mut CanDropFromExplosionEvent<'_>) -> Option<bool> {
        Some(self.drops)
    }
}

