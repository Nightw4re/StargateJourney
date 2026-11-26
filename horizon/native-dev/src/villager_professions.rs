use mod_api::{Identifier,PoiKey,ProfessionDefinition,ProfessionKey,ProfessionWorkstation,RegisterVillagerProfessionsEvent,TradeSetKey};
#[path="villager_professions_generated.rs"]mod source;

pub(crate) fn register(event:&mut RegisterVillagerProfessionsEvent<'_>){
    let id=|value:&str|Identifier::parse(value).expect("validated Java registry identifier");
    for &(key,poi,block,sound,trades) in source::PROFESSIONS{
        let poi=PoiKey(id(poi));
        event.professions.register(ProfessionDefinition{
            key:ProfessionKey(id(key)),
            workstations:vec![ProfessionWorkstation{poi:poi.clone(),block:id(block),properties:Vec::new()}],
            held_poi:vec![poi.clone()],
            acquirable_poi:vec![poi],
            requested_items:Vec::new(),
            secondary_blocks:Vec::new(),
            work_sound:Some(id(sound)),
            trades:trades.iter().map(|&(tier,offer)|(tier,TradeSetKey(id(offer)))).collect(),
        });
    }
}

