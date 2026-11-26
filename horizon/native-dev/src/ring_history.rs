//! Preserve which Java overload was dialled through chunk loading and activation.
use super::{identity::Id, Pos};
use mod_api::{Compound, LevelRef, ServerHost, Tag};

include!("ring_history_generated.rs");

#[derive(Clone, Copy)]
pub(crate) enum Destination { Id(Id), Coordinates(Pos) }

pub(crate) struct Failure { pub(crate) message: &'static str, code: Option<i32>, cost:Option<i64> }

impl Failure {
    pub(crate) fn has_feedback(&self,expected:i32)->bool{self.code==Some(expected)}
    pub(crate) fn feedback(message: &'static str, code: i32) -> Self { Self {message,code:Some(code),cost:None} }
}

impl Failure {
    pub(super) fn with_cost(mut self, value:i64) -> Self {self.cost=Some(value); self}
    pub(super) fn translated(&self) -> Option<mod_api::Text> {
        let (key,color) = error_key(self.code?)?;
        let args = self.cost.into_iter()
            .map(|value| mod_api::Text::literal(crate::energy::format_energy(value)))
            .collect();
        let mut text = mod_api::Text::translate(key,args);
        text.style.color = Some(color.to_owned());
        Some(text)
    }
}

impl From<&'static str> for Failure {
    fn from(message: &'static str) -> Self { Self {message,code:None,cost:None} }
}

pub(super) fn record(host: &mut dyn ServerHost, level: LevelRef, platform: Pos, dial: Destination, feedback: i32) {
    let (coords,symbols) = match dial {
        Destination::Id(id) => (false,id.to_vec()),
        Destination::Coordinates(pos) => (true,pos.to_vec()),
    };
    record_attempt(host,level,platform,coords,symbols,feedback);
}

pub(super) fn record_attempt(host:&mut dyn ServerHost,level:LevelRef,platform:Pos,coordinates:bool,symbols:Vec<i32>,feedback:i32) {
    let write = |host:&mut dyn ServerHost| -> Option<()> {
        let tick = level.game_time(host)?;
        let entity = host.block_entity(level,platform)?;
        let data = entity.data(host)?;
        super::migrate_slots(host,entity,&data,super::source::CELL_SLOT).ok()?;
        let (key,field) = if coordinates {(COORDS,COORDS_FEEDBACK)} else {(ID,ID_FEEDBACK)};
        let result = Compound::from([(key.into(),Tag::IntArray(symbols)), (field.into(), Tag::Int(feedback))]);
        let entry = crate::crystal_memory::transporter_result(tick,coordinates,RESULT,result);
        crate::crystal_memory::record_history(host,level,platform,1..super::source::CELL_SLOT,entry).ok()
    };
    if write(host).is_none() {
        eprintln!("[StargateJourney] Could not write ring dial history at {platform:?}");
    }
}

pub(super) fn completed(host: &mut dyn ServerHost, level: LevelRef, platform: Pos, dial: Destination, result: Result<i32,Failure>) -> Result<(),&'static str> {
    let code = match &result { Ok(code) => Some(*code), Err(err) => err.code };
    if let Some(code) = code { record(host,level,platform,dial,code); }
    result.map(|_|()).map_err(|e| e.message)
}


#[cfg(test)]mod coordinate_lookup_tests{
    use super::*;
    #[test]fn block_check_precedes_network_lookup_and_both_failures_use_original_feedback(){
        assert_eq!(coordinate_lookup(false,||->Option<i32>{panic!("queried a non-transporter")}),Err(NO_COORDS));
        assert_eq!(coordinate_lookup::<i32>(true,||None),Err(NO_COORDS));
        assert_eq!(coordinate_lookup(true,||Some(23)),Ok(23));
    }
}
