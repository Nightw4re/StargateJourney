//! Pure flight parameters are generated from PlasmaProjectile.java.
//! The server advances bolts; the client interpolates the original billboard.

use mod_api::{
    BlockFace, BlockUpdateFlags, ClientHost, ClipBlock, ClipFluid, ClipHit, EntityRef, EntityUuid,
    ExplosionInteraction, ExplosionSettings, GameEventContext, GameRuleValue, IPayloadContext, Identifier,
    LevelRef, LightCoords, ModelInstance, ModelRef, Overlay, ParticleKey, ParticleOptions,
    PayloadId, PlayerRef, Registrar, ServerHost, StandaloneModelsEvent, SubmitCustomGeometryEvent,
    ToClient,
};
use std::sync::{Mutex, OnceLock, atomic::{AtomicU64, Ordering}};

use super::generated::*;

#[path = "plasma_store.rs"]
mod saved;

const DIRECTIONS: [[i32; 3]; 6] = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
static NEXT_TRACE_ID: AtomicU64 = AtomicU64::new(1);
static SPRITES: OnceLock<Flight> = OnceLock::new();
static CLIENT_SEGMENTS: Mutex<Vec<ReceivedSegment>> = Mutex::new(Vec::new());
static CLIENT_MODEL: Mutex<Option<ModelRef>> = Mutex::new(None);
const CLIENT_SEGMENT_LIMIT: usize = 256;

#[derive(Clone, Copy, mod_api::PayloadCodec)]
struct SegmentPoint {
    x: f64,
    y: f64,
    z: f64,
}

impl From<[f64; 3]> for SegmentPoint {
    fn from([x, y, z]: [f64; 3]) -> Self {
        Self { x, y, z }
    }
}

impl SegmentPoint {
    fn array(self) -> [f64; 3] {
        [self.x, self.y, self.z]
    }
}

#[derive(mod_api::PayloadCodec)]
struct PlasmaSegment {
    dimension: String,
    shot: i64,
    from: SegmentPoint,
    to: SegmentPoint,
}

struct ReceivedSegment {
    level: LevelRef,
    tick: i64,
    segment: PlasmaSegment,
}

#[derive(Clone)]
struct Shot {
    id: u64,
    owner: u128,
    has_been_shot: bool,
    left_owner: bool,
    explosion: f32,
    position: [f64; 3],
    velocity: [f64; 3],
}

pub(super) struct PreparedShot {
    level: LevelRef,
    shot: Shot,
}

impl PreparedShot {
    pub(super) fn publish(self, host: &mut dyn ServerHost) -> Result<(), ()> {
        if !self.level.in_place(host) { return Err(()); }
        let shot = &self.shot;
        trace(format_args!("shot {} from {:?}, velocity {:?}", shot.id, shot.position, shot.velocity));
        saved::put(host, self.shot).map_err(|_| ())
    }
}

fn next_trace_id() -> u64 { NEXT_TRACE_ID.fetch_add(1, Ordering::Relaxed) }

pub(super) fn register(registrar: &mut dyn Registrar) {
    let sprite = registrar.particle_key(PLASMA_TYPE);
    let bubble = registrar.particle_key("minecraft:bubble");
    let rendering = registrar.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:plasma_segment".into()), receive_segment,
    );
    let _ = SPRITES.set(Flight { sprite, bubble, rendering });
}

fn receive_segment(segment: PlasmaSegment, context: &mut dyn IPayloadContext) -> Result<(), String> {
    let player = context.player().map_err(|error| format!("{error:?}"))?;
    let host = context.client_host().map_err(|error| format!("{error:?}"))?;
    let Some(level) = player.entity().level(host) else { return Ok(()) };
    let Some(tick) = level.game_time(host) else { return Ok(()) };
    if level.dimension_id() != segment.dimension
        || !segment.from.array().into_iter().chain(segment.to.array()).all(f64::is_finite)
    {
        return Ok(());
    }
    let mut segments = CLIENT_SEGMENTS.lock().unwrap_or_else(|error| error.into_inner());
    segments.retain(|entry| entry.current(level, tick) && entry.segment.shot != segment.shot);
    if segments.len() >= CLIENT_SEGMENT_LIMIT {
        segments.remove(0);
    }
    segments.push(ReceivedSegment { level, tick, segment });
    Ok(())
}

impl ReceivedSegment {
    fn current(&self, level: LevelRef, tick: i64) -> bool {
        self.level == level && (0..=1).contains(&tick.saturating_sub(self.tick))
    }
}

pub(crate) fn standalone_models(event: &mut StandaloneModelsEvent<'_>) {
    event.models.push(PLASMA_MODEL.to_owned());
}

pub(crate) fn model_baking_completed(host: &dyn ClientHost) {
    let model = Identifier::parse(PLASMA_MODEL).ok().and_then(|id| {
        host.render_assets().model(&id).map_err(|error| {
            trace(format_args!("original plasma model unavailable: {error:?}"));
        }).ok()
    });
    *CLIENT_MODEL.lock().unwrap_or_else(|error| error.into_inner()) = model;
}

pub(crate) fn submit_custom_geometry(host: &dyn ClientHost, event: &mut SubmitCustomGeometryEvent<'_>) {
    let Some(model) = *CLIENT_MODEL.lock().unwrap_or_else(|error| error.into_inner()) else { return };
    let Some(player) = host.local_player() else { return };
    let Some(level) = player.entity().level(host) else { return };
    let Some(camera) = host.camera() else { return };
    // The public camera basis belongs to the main view. Auxiliary views expose
    // an origin alone, which is insufficient to orient the Java billboard.
    if camera.position != event.view.camera || camera.dimension != level.dimension_id() {
        return;
    }
    let light = LightCoords::new(PLASMA_LIGHT_BLOCK, PLASMA_LIGHT_SKY)
        .expect("generated plasma light is in vanilla range");
    // Camera.rotation uses YXZ(180° - yaw, -pitch, 0°), before the world
    // view's bob/spin. Compose the renderer's local Y rotation on the right.
    let (yaw_sin, yaw_cos) = (180.0 - camera.yaw).to_radians().sin_cos();
    let (pitch_sin, pitch_cos) = (-camera.pitch).to_radians().sin_cos();
    let right = [yaw_cos, 0.0, -yaw_sin];
    let up = [yaw_sin * pitch_sin, pitch_cos, yaw_cos * pitch_sin];
    let back = [yaw_sin * pitch_cos, -pitch_sin, yaw_cos * pitch_cos];
    let (sin, cos) = PLASMA_BILLBOARD_Y_ROTATION.to_radians().sin_cos();
    let transform = std::array::from_fn(|index| {
        let axis = index / 4;
        match index % 4 {
            0 => cos * right[axis] - sin * back[axis],
            1 => up[axis],
            2 => sin * right[axis] + cos * back[axis],
            _ => 0.0,
        }
    });
    let tick = event.view.game_time;
    let instances: Vec<_> = {
        let mut segments = CLIENT_SEGMENTS.lock().unwrap_or_else(|error| error.into_inner());
        segments.retain(|entry| entry.current(level, tick));
        segments.iter().map(|entry| {
            let age = tick.saturating_sub(entry.tick) as f64;
            let alpha = (age + f64::from(event.view.partial_tick)).clamp(0.0, 1.0);
            let from = entry.segment.from.array();
            let to = entry.segment.to.array();
            let origin = std::array::from_fn(|axis| from[axis] + (to[axis] - from[axis]) * alpha);
            ModelInstance::new(origin, transform, 0xffff_ffff, light, Overlay::NONE)
        }).collect()
    };
    if instances.is_empty() {
        return;
    }
    let before = event.draw.usage().instances_used;
    match event.draw.draw_model_instances(model, &instances) {
        Ok(()) => {
            let submitted = event.draw.usage().instances_used.saturating_sub(before);
            if submitted > 0 {
                trace(format_args!("submitted original plasma geometry ({submitted} instance(s))"));
            }
        }
        Err(error) => trace(format_args!("original plasma geometry was refused: {error:?}")),
    }
}

pub(super) fn prepare(host: &mut dyn ServerHost, player: PlayerRef, explosion: f32) -> Option<PreparedShot> {
    SPRITES.get()?;
    let shooter = player.entity();
    let level = shooter.level(host)?;
    let mut at = shooter.eye_position(host)?;
    at[1] -= PLASMA_EYE_Y_SUBTRACTION;
    if !level.in_place(host) || !chunk_loaded(host, level, at) {
        return None;
    }
    let mut aim = shooter.view_vector(host)?;
    if PLASMA_LAUNCH_OFFSET != 0.0 {
        let [_, pitch] = shooter.rotation(host)?;
        aim[1] = -f64::from((pitch + PLASMA_LAUNCH_OFFSET).to_radians().sin());
    }
    let length = aim.iter().map(|component| component * component).sum::<f64>().sqrt();
    let known_speed = shooter.velocity(host)?;
    let on_ground = shooter.on_ground(host)?;
    let spread = level.with_random(host, |rng| {
        use mod_api::RandomSource as _;
        std::array::from_fn::<_, 3, _>(|_| rng.next_double() - rng.next_double())
    })?;
    // Projectile.shootFromRotation uses a triangular deviation on each axis
    // before multiplying by its launch power and inheriting the owner's motion.
    let motion: [f64; 3] = std::array::from_fn(|axis| {
        let inherited = if axis == 1 && on_ground { 0.0 } else { known_speed[axis] };
        let deviation = 0.0172275 * f64::from(PLASMA_LAUNCH_INACCURACY) * spread[axis];
        (aim[axis] / length + deviation) * f64::from(PLASMA_LAUNCH_POWER) + inherited
    });
    if !motion.iter().all(|component| component.is_finite()) {
        return None;
    }
    Some(PreparedShot {
        level,
        shot: Shot {
            id: next_trace_id(),
            owner: player.uuid(), has_been_shot: false, left_owner: false,
            explosion, position: at, velocity: motion,
        },
    })
}

fn trace(message: std::fmt::Arguments<'_>) {
    static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    if *ENABLED.get_or_init(|| std::env::var_os("SGJ_TRACE_MATOK").is_some()) {
        eprintln!("[StargateJourney:Ma'Tok] {message}");
    }
}

pub(crate) fn tick(host: &mut dyn ServerHost, level: LevelRef) {
    let Some(flight) = SPRITES.get() else { return };
    let Some((bottom, _)) = level.height(host) else { return };
    for (chunk, id, position) in saved::resident(host, level) {
        if level.entity_ticking(host, entity_tick_probe(position, bottom)) != Some(true) { continue; }
        // Remove the old record before applying damage. A hit must not leave a resumable copy;
        // a surviving shot is written to its current chunk, including after a border crossing.
        let Ok(Some(mut shot)) = saved::take(host, chunk, id) else { continue };
        if flight.advance(host, level, &mut shot).is_some() && saved::put(host, shot).is_err() {
            trace(format_args!("shot {id} could not be saved in its destination chunk"));
        }
    }
}

pub(crate) fn clear() {
    CLIENT_SEGMENTS.lock().unwrap_or_else(|error| error.into_inner()).clear();
}

struct Flight {
    sprite: ParticleKey,
    bubble: ParticleKey,
    rendering: ToClient<PlasmaSegment>,
}

impl Flight {
    fn advance(&self, host: &mut dyn ServerHost, level: LevelRef, shot: &mut Shot) -> Option<()> {
        let from = shot.position;
        let (bottom, _) = level.height(host)?;
        if from[1] < f64::from(bottom) - 64.0 {
            return None;
        }
        let owner = host.entity_by_uuid(EntityUuid(shot.owner));
        if !std::mem::replace(&mut shot.has_been_shot, true) {
            let context = GameEventContext { source_entity: owner, affected_state: None };
            level.game_event(host, PLASMA_SHOOT_EVENT, from, context);
        }
        let mut velocity = shot.velocity;
        let to = std::array::from_fn(|axis| from[axis] + velocity[axis]);
        if !shot.left_owner && left_owner(host, level, from, to, owner)? {
            shot.left_owner = true;
        }
        let clip = level.clip(host, from, to, ClipBlock::Collider, ClipFluid::None)?;
        let end = if clip.miss { to } else { clip.location };
        let search = swept_bounds(from, to, PLASMA_HIT_SEARCH_PADDING);
        let target = level.ray_trace_entities(host, from, end, f64::from(PLASMA_HIT_MARGIN), None)?
            .into_iter().find(|hit| {
                let entity = hit.entity;
                !entity.spectator(host).unwrap_or(false)
                    && entity.kind(host).is_some_and(|kind| kind.id(host) != PLASMA_TYPE)
                    && entity.bounding_box(host).is_none_or(|bounds| intersects(search, bounds))
                    && (shot.left_owner || owner.is_none_or(|owner| {
                        !owner.is_passenger_of_same_vehicle(host, entity).unwrap_or(true)
                    }))
            });
        if let Some(target) = target {
            if let Some(reflected) = crate::personal_shield::reflect_synthetic(host, target.entity, velocity) {
                velocity = reflected;
                shot.velocity = reflected;
            } else {
                self.draw_segment(host, level, shot.id, from, target.location);
                let damage = if owner.is_some() { "minecraft:player_explosion" } else { "minecraft:explosion" };
                let hurt = target.entity.hurt(host, damage, PLASMA_DAMAGE, Some(target.entity), owner);
                trace(format_args!("shot {} hit {} at {:?}, hurt {hurt:?}", shot.id, target.entity.id(), target.location));
                impact(host, level, from, shot.explosion, owner);
                return None;
            }
        } else if !clip.miss {
            self.draw_segment(host, level, shot.id, from, end);
            if !clip.world_border {
                set_impact_fire(host, level, clip);
            }
            trace(format_args!("shot {} hit block {:?} from {from:?}", shot.id, clip.block));
            impact(host, level, from, shot.explosion, owner);
            return None;
        }
        // Java re-reads the motion after the impact hook, which may have reflected it.
        // Drag and gravity affect the next movement, not this tick's displacement.
        let to = std::array::from_fn(|axis| from[axis] + velocity[axis]);
        let water = in_water(host, level, from);
        let drag = f64::from(if water { PLASMA_DRAG_WATER } else { PLASMA_DRAG_AIR });
        let mut next_velocity = velocity.map(|component| component * drag);
        next_velocity[1] -= PLASMA_GRAVITY;
        if !chunk_loaded(host, level, to) {
            return Some(());
        }
        shot.position = to;
        shot.velocity = next_velocity;
        trace(format_args!("shot {} moved from {from:?} to {to:?}", shot.id));
        self.draw_segment(host, level, shot.id, from, to);
        if water {
            let bubble = std::array::from_fn(|axis| to[axis] - velocity[axis] * PLASMA_BUBBLE_OFFSET);
            for _ in 0..PLASMA_BUBBLE_COUNT {
                let _ = level.send_particles(host, &ParticleOptions::simple(self.bubble), None, bubble, velocity, 1.0, 0);
            }
        }
        Some(())
    }

    fn draw_segment(&self, host: &mut dyn ServerHost, level: LevelRef, shot: u64, from: [f64; 3], to: [f64; 3]) {
        let segment = PlasmaSegment {
            dimension: level.dimension_id().to_owned(), shot: shot as i64,
            from: from.into(), to: to.into(),
        };
        let range = f64::from(PLASMA_TRACKING_RANGE) * 16.0;
        let mut accepted = false;
        for player in host.players().server_players() {
            let entity = player.entity();
            if entity.level(host) != Some(level) {
                continue;
            }
            if entity.position(host).is_some_and(|position| {
                [0, 2].into_iter().all(|axis| (position[axis] - from[axis]).abs() <= range)
            }) {
                accepted |= self.rendering.send(host, player, &segment).is_ok();
            }
        }
        if accepted {
            return;
        }
        let velocity = std::array::from_fn(|axis| to[axis] - from[axis]);
        let mut sprite = from;
        sprite[1] += PLASMA_BILLBOARD_Y_OFFSET;
        let _ = level.send_particles(host, &ParticleOptions::simple(self.sprite), None, sprite, velocity, 1.0, 0);
    }
}

fn entity_tick_probe([x, _, z]: [f64; 3], bottom: i32) -> [i32; 3] {
    // Java's entity-ticking admission applies to the whole chunk column.
    // Horizon's block-position query also checks the height of the probe.
    [x.floor() as i32, bottom, z.floor() as i32]
}

fn chunk_loaded(host: &dyn ServerHost, level: LevelRef, [x, _, z]: [f64; 3]) -> bool {
    let pos = saved::column([x, 0.0, z]);
    level.chunk_ref(host, pos).is_some_and(|chunk| chunk.loaded(host))
}

#[cfg(test)]
mod tests {
    use super::{entity_tick_probe, intersects, swept_bounds};

    #[test]
    fn chunk_ticking_probe_is_in_height_and_preserves_negative_chunk_coordinates() {
        assert_eq!(entity_tick_probe([-0.2, 600.0, -16.1], -64), [-1, -64, -17]);
        assert_eq!(entity_tick_probe([0.8, -90.0, 16.1], -64), [0, -64, 16]);
    }

    #[test]
    fn swept_search_keeps_projectile_size_and_rejects_face_only_contact() {
        let bounds = swept_bounds([3.0, 4.0, 5.0], [1.0, 4.0, 6.0], 1.0);
        assert_eq!(bounds, [[-0.125, 3.0, 3.875], [4.125, 5.25, 7.125]]);
        assert!(!intersects(bounds, [[-1.0, 3.0, 4.0], [-0.125, 5.0, 6.0]]));
        assert!(intersects(bounds, [[-1.0, 3.0, 4.0], [0.0, 5.0, 6.0]]));
    }
}

fn swept_bounds(from: [f64; 3], to: [f64; 3], padding: f64) -> [[f64; 3]; 2] {
    let [x, y, z] = from;
    let width = PLASMA_WIDTH * 0.5;
    let bounds = [[x - width, y, z - width], [x + width, y + PLASMA_HEIGHT, z + width]];
    [std::array::from_fn(|axis| bounds[0][axis] + (to[axis] - from[axis]).min(0.0) - padding),
     std::array::from_fn(|axis| bounds[1][axis] + (to[axis] - from[axis]).max(0.0) + padding)]
}

fn intersects(a: [[f64; 3]; 2], b: [[f64; 3]; 2]) -> bool {
    (0..3).all(|axis| a[0][axis] < b[1][axis] && b[0][axis] < a[1][axis])
}

fn left_owner(
    host: &dyn ServerHost, level: LevelRef, from: [f64; 3], to: [f64; 3], owner: Option<EntityRef>,
) -> Option<bool> {
    let Some(owner) = owner else { return Some(true) };
    let [minimum, maximum] = swept_bounds(from, to, PLASMA_OWNER_SEARCH_PADDING);
    Some(!level.entities_in(host, minimum, maximum)?.into_iter()
        .any(|entity| !entity.spectator(host).unwrap_or(false)
            && owner.is_passenger_of_same_vehicle(host, entity).unwrap_or(true)))
}

fn in_water(host: &dyn ServerHost, level: LevelRef, [x, y, z]: [f64; 3]) -> bool {
    let width = PLASMA_WIDTH * 0.5 - 0.001;
    for bx in (x - width).floor() as i32..=(x + width).floor() as i32 {
        for by in (y + 0.001).floor() as i32..=(y + PLASMA_HEIGHT - 0.001).floor() as i32 {
            for bz in (z - width).floor() as i32..=(z + width).floor() as i32 {
                let pos = [bx, by, bz];
                if level.fluid_state(host, pos).is_some_and(|state|
                    matches!(state.fluid.id(host).as_str(), "minecraft:water" | "minecraft:flowing_water"))
                    && level.fluid_height(host, pos).is_some_and(|height| f64::from(by) + f64::from(height) >= y + 0.001)
                {
                    return true;
                }
            }
        }
    }
    false
}

fn impact(host: &mut dyn ServerHost, level: LevelRef, at: [f64; 3], power: f32, owner: Option<EntityRef>) {
    let grief = matches!(level.game_rule(host, "minecraft:mob_griefing"), Ok(Some(GameRuleValue::Bool(true))));
    let interaction = if grief { ExplosionInteraction::Tnt } else { ExplosionInteraction::None };
    let _ = level.explode(host, owner, at, power, grief, interaction, ExplosionSettings::default());
}

fn set_impact_fire(host: &mut dyn ServerHost, level: LevelRef, hit: ClipHit) {
    let face = match hit.face {
        BlockFace::East => [1, 0, 0],
        BlockFace::West => [-1, 0, 0],
        BlockFace::Up => [0, 1, 0],
        BlockFace::Down => [0, -1, 0],
        BlockFace::South => [0, 0, 1],
        BlockFace::North => [0, 0, -1],
        _ => return,
    };
    let at = std::array::from_fn(|axis| hit.block[axis] + face[axis]);
    let Some(block) = level.block(host, at) else { return };
    if !matches!(block.id(host).as_str(), "minecraft:air" | "minecraft:cave_air" | "minecraft:void_air") {
        return;
    }
    if !DIRECTIONS.iter().any(|offset| {
        let near = std::array::from_fn(|axis| at[axis] + offset[axis]);
        level.block(host, near).is_some_and(|block| host.block_in_tag(block, PLASMA_FLAMMABLE_TAG) == Some(true))
    }) {
        return;
    }
    let below = [at[0], at[1] - 1, at[2]];
    let soul = level.block(host, below)
        .is_some_and(|block| host.block_in_tag(block, "minecraft:soul_fire_base_blocks") == Some(true));
    let fire = if soul { "minecraft:soul_fire" } else { "minecraft:fire" };
    if let Some(state) = host.block_state_id(fire) {
        let _ = level.set_block(host, at, state, BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS);
    }
}
