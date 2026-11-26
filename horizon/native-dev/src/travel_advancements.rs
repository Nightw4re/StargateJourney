//! Fire the Java advancement trigger for a confirmed Horizon wormhole trip.

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};

use mod_api::serde_json::{self, Value};
use mod_api::{
    CriterionContext, CriterionTest, CriterionTestError, Identifier, LevelRef,
    PlayerChangedDimensionEvent, PlayerRef, ServerHost,
};

use crate::advancement_triggers_generated as source;
use crate::connection_rules::ConnectionRules;
use crate::transit_entities::{self as travelers,source as policy};
use crate::universe::{self, RouteRegion};
use crate::wormhole_rules::WormholeRules;

#[derive(Default)]
pub(crate) struct TravelAdvancements(Mutex<BTreeMap<u128, Trip>>);

pub(crate) struct Trip {
    motion:Option<[f64;3]>,
    rings:bool,
    requested_at:Option<i64>,
    position: [f64; 3],
    criterion: TravelCriterion,
}

struct TravelCriterion {
    from: String,
    to: String,
    origin: Option<RouteRegion>,
    destination: Option<RouteRegion>,
    connection: &'static str,
    distance: Option<i64>,
}

impl Trip {
    pub(crate) fn new(
        host: &dyn ServerHost, from: LevelRef, to: LevelRef, start: [f64; 3], position: [f64; 3], rings:bool,
    ) -> Self {
        let distance = from.dimension_type(host).zip(to.dimension_type(host)).map(|(a, b)| {
            let [ax, ay, az] = start;
            let [bx, by, bz] = position;
            WormholeRules::distance_across_dimensions_sqr(
                a.coordinate_scale, b.coordinate_scale, ax, ay, az, bx, by, bz,
            ).sqrt().round() as i64
        });
        let requested_at=from.game_time(host);
        let from = from.dimension_id().to_owned();
        let to = to.dimension_id().to_owned();
        let origin = universe::route_dimension(&from);
        let destination = universe::route_dimension(&to);
        let same_region = origin.as_ref().zip(destination.as_ref()).is_some_and(|(a, b)| a.id == b.id);
        let common_galaxy = origin.as_ref().zip(destination.as_ref()).is_some_and(|(a, b)| a.shares_galaxy(b));
        let connection = if rings {if from==to{policy::RING_DIMENSIONAL}else{policy::RING_SYSTEM_WIDE}} else {match ConnectionRules::connection_type(from == to, same_region, common_galaxy) {
            ConnectionRules::SYSTEM_WIDE => source::SYSTEM_WIDE,
            ConnectionRules::INTERSTELLAR => source::INTERSTELLAR,
            _ => source::INTERGALACTIC,
        }};
        Self {
            motion:None,rings,requested_at,
            position,
            criterion: TravelCriterion { from, to, origin, destination, connection, distance },
        }
    }

    pub(crate) fn award(self, host: &mut dyn ServerHost, player: PlayerRef) {
        if let Some(motion)=self.motion {let _=player.set_velocity(host,motion);}
        let (uses,distance,trigger)=if self.rings{
            (policy::RING_USES,policy::RING_DISTANCE,policy::RING_TRIGGER)
        }else{(policy::GATE_USES,policy::GATE_DISTANCE,source::TRIGGER)};
        let _=player.award_stat(host,mod_api::StatType::Custom,uses,1);
        if let Some(blocks)=self.criterion.distance{
            let _=player.award_stat(host,mod_api::StatType::Custom,distance,(blocks as i32).wrapping_mul(100));
        }
        let trigger = Identifier::parse(trigger).expect("valid generated wormhole trigger");
        if let Err(error) = player.trigger_criterion(host, &trigger, Arc::new(self.criterion)) {
            eprintln!("Stargate Journey could not evaluate the wormhole advancement: {error:?}");
        }
    }
}

impl TravelAdvancements {
    pub(crate) fn move_group(&self,host:&mut dyn ServerHost,entity:mod_api::EntityRef,
        group:&[(mod_api::EntityRef,Option<PlayerRef>)],from:LevelRef,to:LevelRef,position:[f64;3],
        rotation:Option<[f32;2]>,motion:Option<[f64;3]>,rings:bool)->bool{
        let mut local=None;
        let mut requests=Vec::new();
        for &(member,player) in group{
            let Some(p)=player else{continue};
            let Some(start)=member.position(host)else{continue};
            let mut trip=Trip::new(host,from,to,start,position,rings);
            if from==to{
                if member==entity{local=Some((p,trip));}
            }else{
                trip.motion=motion;
                self.expect_arrival(p.uuid(),trip);
                requests.push(p.uuid());
            }
        }
        if !travelers::move_root(host,entity,from,to,position,rotation,motion){
            for id in requests{self.cancel(id)}
            return false
        }
        if let Some((p,trip))=local{trip.award(host,p);}
        true
    }

    pub(crate) fn expect_arrival(&self, player: u128, trip: Trip) {
        self.0.lock().unwrap().insert(player, trip);
    }

    pub(crate) fn cancel(&self, player: u128) {
        self.0.lock().unwrap().remove(&player);
    }

    pub(crate) fn arrived(&self, host: &mut dyn ServerHost, event: &PlayerChangedDimensionEvent<'_>) {
        let mut arrivals = self.0.lock().unwrap();
        let Some(trip) = arrivals.get(&event.player) else { return };
        if trip.criterion.from != event.from || trip.criterion.to != event.to {
            arrivals.remove(&event.player);
            return;
        }
        let Some(player) = host.player(event.player) else { return };
        let confirmed = at_exit(host, player, trip);
        let trip = if confirmed { arrivals.remove(&event.player) } else { None };
        drop(arrivals);
        if let Some(trip) = trip {
            trip.award(host, player);
        }
    }

    pub(crate) fn check_loaded_arrivals(&self, host: &mut dyn ServerHost, level: LevelRef) {
        // A cancelled engine transition may return true while leaving the player
        // in the origin. The SDK processes accepted player moves after that tick.
        if let Some(now)=level.game_time(host){
            self.0.lock().unwrap().retain(|id,trip|{
                !(trip.criterion.from==level.dimension_id() && trip.requested_at.is_some_and(|t|now.saturating_sub(t)>1)
                    && host.player(*id).is_none_or(|p|p.level(host)==Some(level)))
            });
        }
        if !self.0.lock().unwrap().values().any(|trip| trip.criterion.to == level.dimension_id()) {
            return;
        }
        let Some(players) = level.online_players(host) else { return };
        for player in players {
            let mut arrivals = self.0.lock().unwrap();
            let arrived = arrivals.get(&player.uuid()).is_some_and(|trip| {
                trip.criterion.to == level.dimension_id() && at_exit(host, player, trip)
            });
            let trip = if arrived { arrivals.remove(&player.uuid()) } else { None };
            drop(arrivals);
            if let Some(trip) = trip {
                trip.award(host, player);
            }
        }
    }

    pub(crate) fn clear(&self) {
        self.0.lock().unwrap().clear();
    }
}

fn at_exit(host: &dyn ServerHost, player: PlayerRef, trip: &Trip) -> bool {
    // The destination's first ticks can already apply gravity and remaining movement.
    let body=player.entity().root_vehicle(host).unwrap_or(player.entity());
    body.position(host).is_some_and(|actual| {
        actual.iter().zip(trip.position).all(|(a, b)| (a - b).abs() <= 1.0)
    })
}

fn matches_id(value: &Value, actual: Option<&str>) -> bool {
    value.is_null() || value.as_str().is_some_and(|expected| {
        actual.is_some_and(|actual| {
            expected == actual || actual.strip_prefix("minecraft:") == Some(expected)
        })
    })
}

fn matches_galaxy(value: &Value, region: Option<&RouteRegion>) -> bool {
    value.is_null() || region.is_some_and(|region| {
        region.galaxies.iter().any(|member| matches_id(value,Some(member.as_str())))
    })
}

impl CriterionTest for TravelCriterion {
    fn test(&self, criterion: &dyn CriterionContext) -> Result<bool, CriterionTestError> {
        let conditions: Value = serde_json::from_str(&criterion.conditions_json())
            .map_err(|_| CriterionTestError::Unavailable)?;
        if let Some(conditions) = conditions.as_object()
            && conditions.keys().any(|key| !matches!(
                key.as_str(), "player" | "connection_type" | "distance" | "from_dimension" |
                "to_dimension" | "from_address_region" | "to_address_region" | "from_galaxy" | "to_galaxy"
            ))
        {
            return Ok(false);
        }
        let connection = &conditions["connection_type"];
        let distance = &conditions["distance"];
        Ok((conditions.is_object() || conditions.is_null())
            && (connection.is_null() || connection.as_str() == Some(self.connection))
            && matches_id(&conditions["from_dimension"], Some(&self.from))
            && matches_id(&conditions["to_dimension"], Some(&self.to))
            && matches_id(&conditions["from_address_region"], self.origin.as_ref().map(|r|r.id.as_str()))
            && matches_id(&conditions["to_address_region"], self.destination.as_ref().map(|r|r.id.as_str()))
            && matches_galaxy(&conditions["from_galaxy"], self.origin.as_ref())
            && matches_galaxy(&conditions["to_galaxy"], self.destination.as_ref())
            && (distance.is_null() || distance.as_i64().zip(self.distance).is_some_and(|(min, actual)| actual >= min)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Conditions(&'static str);

    impl CriterionContext for Conditions {
        fn conditions_json(&self) -> String {
            self.0.to_owned()
        }

        fn item(&self, _: &str, _: &mod_api::ItemStack) -> bool {
            false
        }
    }

    #[test]
    fn travel_criteria_combine_endpoints_galaxies_and_inclusive_distance() {
        let mut travel = TravelCriterion {
            from: "minecraft:overworld".to_owned(),
            to: "sgjourney:athos".to_owned(),
            origin: universe::route_dimension("minecraft:overworld"),
            destination: universe::route_dimension("sgjourney:athos"),
            connection: source::INTERGALACTIC,
            distance: Some(50_000),
        };
        let covered = Conditions(r#"{"from_dimension":"overworld","to_dimension":"sgjourney:athos",
            "connection_type":"intergalactic","to_galaxy":"sgjourney:pegasus","distance":50000}"#);
        assert!(travel.test(&covered).unwrap());
        travel.destination.as_mut().unwrap().galaxies=vec!["imported:other".into()];
        assert!(!travel.test(&covered).unwrap());
        assert!(travel.test(&Conditions(r#"{"to_galaxy":"imported:other"}"#)).unwrap());
        travel.destination=universe::route_dimension("sgjourney:athos");
        travel.distance = Some(49_999);
        assert!(!travel.test(&covered).unwrap());
        assert!(travel.test(&Conditions("{}")).unwrap());
        assert!(!travel.test(&Conditions(r#"{"to_galaxy":"sgjourney:milky_way"}"#)).unwrap());
    }
}
