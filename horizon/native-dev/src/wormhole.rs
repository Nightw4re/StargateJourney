use std::collections::{BTreeMap, BTreeSet, hash_map::RandomState};
use std::hash::BuildHasher;
use std::ops::Range;
use std::sync::Mutex;

use mod_api::{BlockShapeKind, EntityRef, GameMode, LegacyRandom, LevelRef, PlayerRef, RandomSource, ServerHost, SoundSource, Text};

use crate::milky_way::{self, Facing, Pos};
use crate::milky_way_generated::{
    WORMHOLE_ENTER_PITCH, WORMHOLE_ENTER_SOUND, WORMHOLE_ENTER_VOLUME,
};
use crate::travel_advancements::TravelAdvancements;
use crate::wormhole_rules::WormholeRules;
use crate::transit_entities::{self as travelers,source as policy};

#[path = "kawoosh_blocks.rs"]
mod block_pulse;
pub(crate) use block_pulse::apply as kawoosh_blocks;

#[path = "call_forwarding_route.rs"]
pub(crate) mod call_forwarding;

type Point = [f64; 3];
type Bounds = [[f64; 3]; 2];

#[derive(Clone, Copy)]
struct Portal {
    level: LevelRef,
    base: Pos,
    center: Point,
    facing: Facing,
}

impl Portal {
    fn open(host: &dyn ServerHost, level: LevelRef, base: Pos) -> Option<Self> {
        let facing = milky_way::connected_facing(host, level, base)?;
        Some(Self {
            level,
            base,
            center: milky_way::portal_center(host,level,base,facing)?,
            facing,
        })
    }

    fn has_candidate(self, [min, max]: Bounds) -> bool {
        let radius = WormholeRules::CANDIDATE_RADIUS;
        (0..self.center.len()).all(|axis| {
            max[axis] > self.center[axis] - radius && min[axis] < self.center[axis] + radius
        })
    }
}

fn crossing_point(center: Point, normal: Point, before: Point, after: Point) -> Option<(f64, Point)> {
    let relative = subtract(after, center);
    let distance_squared = dot(relative, relative);
    let start = dot(subtract(before, center), normal);
    let end = dot(relative, normal);
    if !distance_squared.is_finite()
        || !WormholeRules::can_enter_opening(distance_squared, start, end, end - start)
    {
        return None;
    }
    let fraction = start / (start - end);
    let point = std::array::from_fn(|axis| before[axis] + (after[axis] - before[axis]) * fraction);
    Some((fraction, point))
}

pub(crate) struct Route {
    gates: Vec<Portal>,
    forwarding: Vec<bool>,
    opened_at: i64,
}

impl Route {
    // Keep the sender first, then receiving gates in the connection's Java order.
    pub(crate) fn open_with_receivers(
        host: &dyn ServerHost, endpoints: impl IntoIterator<Item = (LevelRef, Pos, bool)>, opened_at: i64,
    ) -> Option<Self> {
        let (gates, forwarding): (Vec<_>, Vec<_>) = endpoints.into_iter()
            .map(|(level, pos, forwarding)| Some((Portal::open(host, level, pos)?, forwarding)))
            .collect::<Option<Vec<_>>>()?.into_iter().unzip();
        (gates.len() >= 2).then_some(Self { gates, forwarding, opened_at })
    }
}

struct Sample {
    entity_id: u32,
    center: Point,
    candidates: BTreeSet<(Pos, i64)>,
}

struct Frame {
    tick: i64,
    entities: BTreeMap<u128, Sample>,
}

#[derive(Default)]
pub(crate) struct Travel {
    frames: Mutex<BTreeMap<String, Frame>>,
    pub(crate) advancements: TravelAdvancements,
}

#[derive(Default)]
pub(crate) struct TravelActivity {
    pub(crate) crossed: Vec<Pos>,
    pub(crate) nearby: BTreeSet<Pos>,
}

impl Travel {
    pub(crate) fn tick(
        &self, host: &mut dyn ServerHost, level: LevelRef, tick: i64, routes: &[Route],
    ) -> TravelActivity {
        self.advancements.check_loaded_arrivals(host, level);
        let dimension = level.dimension_id().to_owned();
        let Ok(mut frames) = self.frames.lock() else { return TravelActivity::default() };
        let previous = frames.remove(&dimension).filter(|frame| frame.tick.checked_add(1) == Some(tick));
        drop(frames);
        if routes.is_empty() {
            return TravelActivity::default();
        }
        let mut frame = Frame { tick, entities: BTreeMap::new() };
        let mut activity = TravelActivity::default();
        let gates: Vec<_> = routes.iter().filter(|route| route.opened_at < tick)
            .flat_map(|route| route.gates.iter().copied().map(|gate| (gate, route.opened_at)))
            .filter(|(gate, _)| gate.level == level && !milky_way::iris::is_closed(host,level,gate.base)).collect();
        let mut residents=BTreeMap::new();
        let players=level.online_players(host).unwrap_or_default();
        for (gate,_) in &gates {
            let radius=WormholeRules::CANDIDATE_RADIUS;
            let min=gate.center.map(|n|n-radius);
            let max=gate.center.map(|n|n+radius);
            if let Some(found)=level.entities_in(host,min,max){
                for e in found{residents.insert(e.id(),e);}
            }
        }
        // The pinned entities_in query excludes spectators. Java's class query and
        // its creative/spectator return policy include them.
        for player in players {let e=player.entity();residents.insert(e.id(),e);}
        for entity in residents.into_values(){
            if !travelers::alive(host,entity){continue}
            let Some(kind)=entity.kind(host).map(|kind|kind.id(host))else{continue};
            if host.entity_type_in_tag(&kind,policy::IGNORE){continue}
            let Some(bounds)=entity.bounding_box(host)else{continue};
            let candidates:BTreeSet<_>=gates.iter().filter(|(g,_)|g.has_candidate(bounds))
                .map(|(g,t)|(g.base,*t)).collect();
            if candidates.is_empty(){continue}
            activity.nearby.extend(candidates.iter().map(|(pos,_)|*pos));
            if entity.is_passenger(host)!=Some(false)||host.entity_type_in_tag(&kind,policy::NO_TRAVEL){continue}
            let Some(id)=entity.uuid(host)else{continue};
            let center=std::array::from_fn(|i|(bounds[0][i]+bounds[1][i])*0.5);
            let before=previous.as_ref().and_then(|frame|frame.entities.get(&id)).filter(|s|s.entity_id==entity.id());
            if let Some(entry)=before.and_then(|sample| travel(&self.advancements,host,level,entity,bounds,sample,center,tick,routes)){
                activity.crossed.push(entry);
            }else{
                frame.entities.insert(id,Sample{entity_id:entity.id(),center,candidates});
            }
        }
        if let Ok(mut frames) = self.frames.lock() {
            frames.insert(dimension, frame);
        }
        activity
    }

    pub(crate) fn clear(&self) {
        if let Ok(mut frames) = self.frames.lock() {
            frames.clear();
        }
        self.advancements.clear();
    }
}

fn travel(
    advancements: &TravelAdvancements,
    host: &mut dyn ServerHost,
    level: LevelRef,
    entity: EntityRef,
    bounds: Bounds,
    before: &Sample,
    after: Point,
    tick: i64,
    routes: &[Route],
) -> Option<Pos> {
    let crossing = routes.iter().filter(|route| route.opened_at < tick)
        .flat_map(|route| route.gates.iter().copied().enumerate()
            .map(move |(index, entry)| (route, index, entry)))
        .filter(|(route, _, entry)| {
            entry.level == level && !milky_way::iris::is_closed(host, level, entry.base)
                && before.candidates.contains(&(entry.base, route.opened_at))
        })
        .filter_map(|(route, index, entry)| {
            crossing_point(entry.center, entry.facing.forward(), before.center, after)
                .map(|(fraction, point)| (fraction, point, route, index, entry))
        })
        .min_by(|a, b| a.0.total_cmp(&b.0));
    let (_, point, route, index, entry) = crossing?;
    if !milky_way::complete(host, entry.level, entry.base) {
        return None;
    }
    let player = travelers::player(host,entity);
    let feet = entity.position(host)?;
    play_crossing_sound(host, level, feet);
    let group=travelers::group(host,entity);
    let mode = player.and_then(|p| p.game_mode(host));
    let (return_mode, reverse_death) = crate::dhd::gate_policy::reverse_travel();
    if index != 0 && !return_mode.allows(matches!(mode, Some(GameMode::Creative | GameMode::Spectator))) {
        if entity.kind(host).is_some_and(|k|!host.entity_type_in_tag(&k.id(host),policy::IGNORE_REVERSE)){
            for &(e,p) in &group{
                if reverse_death && !travelers::alive(host,e) { continue; }
                if reverse_death && !travelers::privileged(host,p){
                    if let Some(p)=p{let _=p.award_stat(host,mod_api::StatType::Custom,policy::REVERSE_HITS,1);}
                    travelers::fatal(host,e,policy::REVERSE_DAMAGE);
                }else if let Some(p)=p{
                    let mut message = Text::translate(policy::REVERSE_MESSAGE, vec![]);
                    message.style.color = Some(policy::REVERSE_MESSAGE_COLOR.to_owned());
                    let _=p.action_bar(host,message);
                }
            }
        }
        return None;
    }
    let exit_index = call_forwarding::exit(
        index, route.gates.len() - 1, host.living(entity).is_some(), mode == Some(GameMode::Spectator),
        |endpoint| route.forwarding[endpoint], choose_receiver,
    )?;
    let exit = route.gates[exit_index];
    if !milky_way::complete(host, exit.level, exit.base) {
        return None;
    }
    // Map the crossing centre and observed movement into the receiving gate frame.
    let mirrored = |v: Point| entry.facing.map_vector(exit.facing, v);
    let local=mirrored(subtract(point,entry.center));
    let center=std::array::from_fn(|i|exit.center[i]+local[i]);
    let motion=mirrored(subtract(after,before.center));
    if milky_way::iris::blocks_travel(host,exit.level,exit.base,&group,center,motion){return Some(entry.base)}
    let [yaw, pitch] = entity.rotation(host)?;
    let Some(destination) = safe_exit(host, entity, entry, exit, point, feet, bounds) else {
        if let Some(p)=player{let _=p.tell(host,Text::literal("Stargate Journey: the destination exit is blocked or unloaded."));}
        return None;
    };
    let horizontal = f64::from(pitch).to_radians().cos();
    let turn = f64::from(yaw).to_radians();
    let look = mirrored([-turn.sin()*horizontal, -f64::from(pitch).to_radians().sin(), turn.cos()*horizontal]);
    let yaw = (look[2].atan2(look[0]).to_degrees() + 270.) as f32;
    let yaw = (yaw + 180.0).rem_euclid(360.0) - 180.0;
    if !advancements.move_group(host,entity,&group,entry.level,exit.level,destination,Some([yaw,pitch]),Some(motion),false){
        return None;
    }
    play_crossing_sound(host, exit.level, destination);
    Some(entry.base)
}

pub(crate) fn gate_forwards(
    registry: &crate::gate_registry::GateRegistry, host: &dyn ServerHost, level: LevelRef, base: Pos,
) -> bool {
    let Some(panel) = registry.linked_panel(host, level, base) else { return false };
    let Some(drawer) = host.block_entity(level, panel) else { return false };
    call_forwarding::drawer_enabled(|slot, id| {
        drawer.item_slot(host, slot).ok().flatten().is_some_and(|stack| stack.item().id(host) == id)
    })
}

fn choose_receiver(choices: Range<usize>) -> Option<usize> {
    if choices.len() == 1 {
        return Some(choices.start);
    }
    let min = i32::try_from(choices.start).ok()?;
    let max = i32::try_from(choices.end.checked_sub(1)?).ok()?;
    let mut random = LegacyRandom::new(RandomState::new().hash_one(()) as i64);
    usize::try_from(random.next_int_between_inclusive(min, max).ok()?).ok()
}

fn play_crossing_sound(host: &mut dyn ServerHost, level: LevelRef, at: Point) {
    let block_center = at.map(|coordinate| coordinate.floor() + 0.5);
    let _ = level.play_sound(
        host, WORMHOLE_ENTER_SOUND, block_center, SoundSource::Blocks,
        WORMHOLE_ENTER_VOLUME, WORMHOLE_ENTER_PITCH,
    );
}

fn safe_exit(
    host: &dyn ServerHost,
    entity: EntityRef,
    entry: Portal,
    exit: Portal,
    point: Point,
    feet: Point,
    bounds: Bounds,
) -> Option<Point> {
    let level = exit.level;
    let front = exit.facing.forward();
    let crossed = entry.facing.map_vector(exit.facing, subtract(point,entry.center));
    let relative_bounds = bounds.map(|position| subtract(position, feet));
    let midpoint: Point = std::array::from_fn(|i| (relative_bounds[0][i]+relative_bounds[1][i])*0.5);
    let half_depth = (0..3).map(|i| (relative_bounds[1][i]-relative_bounds[0][i])*0.5*front[i].abs()).sum::<f64>();
    let clearance = 0.55 + half_depth;
    let mut destination = std::array::from_fn(|i| exit.center[i]+crossed[i]+clearance*front[i]-midpoint[i]);
    let placed = |at: Point| relative_bounds.map(|offset| std::array::from_fn(|axis| at[axis] + offset[axis]));
    if front[1] == 0. && entity.on_ground(host) == Some(true) {
        let [min, max] = placed(destination);
        let [x, foot, z] = min;
        let probe = [x, foot - 1.25, z, max[0], foot + 1.0, max[2]];
        let floor = exit_collisions(host, level, probe)?.into_iter()
            .map(|shape| shape[4])
            .filter(|height| (probe[1]..=probe[4]).contains(height))
            .max_by(f64::total_cmp)?;
        destination[1] += floor - foot;
    }
    let [[x, y, z], [max_x, max_y, max_z]] = placed(destination);
    let [border_x, border_z, border_max_x, border_max_z] = level.world_border(host)?;
    if x < border_x || z < border_z || max_x > border_max_x || max_z > border_max_z {
        return None;
    }
    for bx in [x, max_x] {
        for by in [y, max_y] {
            for bz in [z, max_z] {
                if !level.is_loaded(host, [bx, by, bz].map(|coordinate| coordinate.floor() as i32)) {
                    return None;
                }
            }
        }
    }
    exit_collisions(host, level, [x, y, z, max_x, max_y, max_z])?.is_empty().then_some(destination)
}

fn exit_collisions(host: &dyn ServerHost, level: LevelRef, bounds: [f64; 6]) -> Option<Vec<[f64; 6]>> {
    if level.in_place(host) {
        return level.collision_boxes(host, bounds);
    }
    // The aggregate collision query refuses parked levels. Query the same empty-context
    // block shapes there, including neighboring cells whose shapes can extend past their block.
    let [min_x, min_y, min_z, max_x, max_y, max_z] = bounds.map(|v| v.floor() as i32);
    let (bottom, height) = level.height(host)?;
    let mut collisions = Vec::new();
    for x in min_x - 1..=max_x + 1 {
        for z in min_z - 1..=max_z + 1 {
            for y in (min_y - 1).max(bottom)..=(max_y + 1).min(bottom + height - 1) {
                let pos = [x, y, z];
                if !level.is_loaded(host, pos) {
                    return None;
                }
                let state = level.block_state(host, pos)?;
                for shape in level.block_shape(host, state, pos, BlockShapeKind::Collision)? {
                    let shape = std::array::from_fn(|i| shape[i] + f64::from(pos[i % 3]));
                    if overlaps(bounds, shape) {
                        collisions.push(shape);
                    }
                }
            }
        }
    }
    Some(collisions)
}

fn overlaps(a: [f64; 6], b: [f64; 6]) -> bool {
    (0..3).all(|axis| a[axis] < b[axis + 3] && b[axis] < a[axis + 3])
}

fn dot(a: Point, b: Point) -> f64 {
    a.into_iter().zip(b).map(|(a, b)| a * b).sum()
}

fn subtract(a: Point, b: Point) -> Point {
    std::array::from_fn(|axis| a[axis] - b[axis])
}

#[cfg(test)]
mod tests {
    use super::{crossing_point, overlaps};

    #[test]
    fn each_upright_facing_requires_entry_from_the_front_and_skips_the_departing_player() {
        let center = [8., 80., -20.];
        for normal in [[1., 0., 0.], [-1., 0., 0.], [0., 0., 1.], [0., 0., -1.]] {
            let front = std::array::from_fn(|i| center[i] + normal[i]);
            let back = std::array::from_fn(|i| center[i] - normal[i]);
            assert_eq!(crossing_point(center, normal, front, back), Some((0.5, center)));
            assert!(crossing_point(center, normal, back, front).is_none());
            assert!(crossing_point(center, normal, front, center).is_none());
        }
    }

    #[test]
    fn a_plane_intersection_inside_the_ring_cannot_teleport_a_player_now_outside_it() {
        assert!(crossing_point([0.; 3], [0., 0., 1.], [1.5, 0., 1.], [2.6, 0., -1.]).is_none());
    }

    #[test]
    fn exit_can_touch_the_floor_without_overlapping_its_collision_box() {
        let floor = [0., 0., 0., 1., 1., 1.];
        assert!(!overlaps([0.2, 1., 0.2, 0.8, 2.8, 0.8], floor));
        assert!(overlaps([0.2, 0.99, 0.2, 0.8, 2.79, 0.8], floor));
    }
}
