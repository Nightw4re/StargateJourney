use std::collections::{BTreeMap, BTreeSet};
use std::sync::Mutex;

use mod_api::{
    self, BlockChangedEvent, BlockEntityClientTickEvent, BlockEntityClientTicksEvent,
    BlockEntityPart, BlockEntityRenderBoundingBoxEvent, BlockEntitySubmitEvent, BlockEntityTickEvent,
    BlockEntityTickReply, BlockEntityTicksEvent, BlockEntityUpdateTagEvent, BlockPart, BlockState,
    BlockUpdateFlags, ClientHost, Compound, Host, ItemPart, LevelHost, LevelRef, OnBlockPlacedByEvent,
    Registrar, ServerHost, StateForPlacementEvent,
};

use crate::dhd::Connections;
use crate::dial_animation;
use crate::gate_audio::GateAudio;
use crate::gate_registry::GateRegistry;
use crate::milky_way_generated::{BOUNDS, PARTS};

#[path = "gate_recovery.rs"]
pub(crate) mod recovery;
#[path="iris.rs"] pub(crate) mod iris;

pub(crate) const BASE: &str = "sgjourney:milky_way_stargate";
pub(crate) const RING: &str = "sgjourney:milky_way_ring";
pub(crate) type Pos = [i32; 3];

#[path = "gate_families.rs"]
pub(crate) mod families;
#[path = "gate_energy.rs"]
pub(crate) mod power;
#[path="tollan_portal.rs"]
pub(crate) mod family_portal;
#[path="classic_upgrade.rs"] pub(crate) mod upgrade;
#[path="gate_variants.rs"] pub(crate) mod variants;
#[path="manual_dial.rs"] pub(crate) mod manual;
#[path="portal_stability.rs"] pub(crate) mod stability;

#[path = "gate_frame.rs"]
mod frame;
pub(crate) use frame::Facing;

pub(crate) fn property<'a>(state: &'a str, name: &str) -> Option<&'a str> {
    state
        .split_once('[')?
        .1
        .strip_suffix(']')?
        .split(',')
        .filter_map(|entry| entry.split_once('='))
        .find_map(|(key, value)| (key == name).then_some(value))
}

fn facing(state: &str) -> Option<Facing> {
    Facing::from_state(state)
}

fn cells(base: Pos, direction: Facing) -> impl Iterator<Item = (&'static str, Pos)> {
    PARTS[1..]
        .iter()
        .map(move |&(name, x, y)| (name, direction.at(base, x, y)))
}

type PlacementKey = (String, Pos);
static PLACEMENTS: Mutex<BTreeMap<PlacementKey, Facing>> = Mutex::new(BTreeMap::new());

/// Reads the actual block-state facts registered in this world. LevelHost at
/// the earlier orientation hook does not expose replaceability.
fn replaceable(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<BlockState> {
    use mod_api::HostBlockStates;
    if !level.is_loaded(host, pos) { return None }
    let state = level.block_state(host, pos)?;
    host.block_states().replaceable(state)?.then_some(state)
}

fn planned_parts(host: &dyn ServerHost, level: LevelRef, base: Pos, direction: Facing)
    -> Option<Vec<(Pos, BlockState, BlockState)>> {
    cells(base, direction).map(|(part, pos)| {
        let before=replaceable(host,level,pos)?;
        let wet=level.fluid_state(host,pos)?.fluid.id(host)==families::RING_FLUID;
        Some((pos,before,companion_state(host,direction,part,wet)?))
    }).collect()
}

pub(crate) fn preflight(host: &mut dyn ServerHost, event: &mut mod_api::EntityPlaceEvent) -> mod_api::Flow {
    let Some(name) = host.block_state_string(event.state) else { return mod_api::Flow::Continue };
    if name.split('[').next() != Some(BASE) { return mod_api::Flow::Continue }
    let pos = [event.pos.x, event.pos.y, event.pos.z];
    let level = match event.placer {
        Some(entity) => entity.level(host),
        None => host.level(host.dimension()), // non-entity placement runs on the level in place
    };
    let (Some(level), Some(direction)) = (level, facing(&name)) else {return mod_api::Flow::Cancel};
    if !level.in_place(host) || planned_parts(host, level, pos, direction).is_none() {
        eprintln!("[StargateJourney] Rejected gate footprint at {pos:?} in {} before placement", level.dimension_id());
        if let Some(uuid) = event.placer.and_then(|e| e.uuid(host)) && let Some(player) = host.player(uuid) {
            let _ = player.tell(host, mod_api::Text::translate(crate::milky_way_generated::GATE_NO_SPACE, vec![]));
        }
        return mod_api::Flow::Cancel;
    }
    // This hook precedes vanilla's final checks. A later cancellation is
    // harmless: the tick only repairs an actual unassembled base at this site.
    PLACEMENTS.lock().unwrap().insert((level.dimension_id().to_owned(),pos), direction);
    mod_api::Flow::Continue
}

fn finish_placements(host: &mut dyn ServerHost, level: LevelRef) {
    let queued: Vec<_> = PLACEMENTS.lock().unwrap().extract_if(.., |(dimension,_),_|
        dimension.as_str() == level.dimension_id()).collect();
    for ((_,pos), expected) in queued {
        let state = level.block_state(host, pos);
        let name = state.and_then(|value| host.block_state_string(value));
        let Some((state, name)) = state.zip(name).filter(|(_, name)| {
            name.split('[').next() == Some(BASE) && facing(name) == Some(expected)
        }) else {
            eprintln!("[StargateJourney] Gate at {pos:?} in {} passed preflight but no matching base remains", level.dimension_id());
            continue;
        };
        if property(&name, "assembled") == Some("false") && assemble(host, level, pos, state).is_none() {
            eprintln!("[StargateJourney] Gate placement at {pos:?} in {} left a recoverable base", level.dimension_id());
        }
    }
}

fn flags() -> BlockUpdateFlags {
    BlockUpdateFlags::CLIENTS | BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::SUPPRESS_DROPS
}

#[path="client_views.rs"] pub(crate) mod client_views;

pub(crate) fn register(registrar: &mut dyn Registrar, connections: Connections, audio: GateAudio, registry: GateRegistry) {
    families::register(registrar);
    variants::register(registrar);
    upgrade::register(registrar,connections.clone(),registry.clone());
    crate::dhd::gate_policy::register(registrar);
    client_views::register(registrar);
    manual::register(registrar);
    power::register(registrar);
    family_portal::register(registrar, connections.clone(), registry.clone(),audio.clone());
    let block = registrar.block_key(BASE);
    let water=registrar.fluid_key(families::BASE_FLUID);
    registrar.block_part(block, Base(water));
    let item = registrar.item_key(BASE);
    recovery::register(item);
    registrar.item_part(item, Placer);
    let kind = registrar.block_entity_type(BASE).blocks(&[BASE]).build();
    if let Err(error) = registrar.block_entity_part(&kind, Renderer { connections, audio, registry }) {
        eprintln!("[StargateJourney] Milky Way renderer registration failed: {error:?}");
    }
}

struct Base(mod_api::FluidKey);

#[mod_api::horizon_part]
impl BlockPart for Base {
    fn state_for_placement(
        &self,
        level: &dyn LevelHost,
        event: &mut StateForPlacementEvent<'_>,
    ) -> Option<Option<BlockState>> {
        let direction = Facing::placement(event.context.yaw, event.context.pitch);
        let wet=event.fluid.fluid==self.0;
        Some(level.state_with_property(event.state, "facing", direction.name())
            .and_then(|s|level.state_with_property(s,"orientation",direction.orientation()))
            .and_then(|s|level.state_with_property(s,"waterlogged",if wet{"true"}else{"false"})))
    }
}

struct Placer;

#[mod_api::horizon_part]
impl ItemPart for Placer {
    fn on_block_placed_by(&self, host: &mut dyn ServerHost, event: &mut OnBlockPlacedByEvent<'_>) {
        let level = match event.placer {
            Some(player) => player.level(host),
            None => host.level(host.dimension()),
        };
        let Some(level) = level.filter(|world| world.in_place(host)) else {return};
        let result = assemble(host, level, event.pos, event.state);
        if result.is_some() {
            PLACEMENTS.lock().unwrap().remove(&(level.dimension_id().to_owned(),event.pos));
        }
        if result.is_none() {
            if let Some(player) = event.placer {
                let _ = player.tell(
                    host,
                    mod_api::Text::translate(crate::milky_way_generated::GATE_NO_SPACE, vec![]),
                );
            }
        }
    }
}

fn base_flag(host:&dyn ServerHost, state:BlockState, key:&str, value:bool)->Option<BlockState>{
    let name=host.block_state_string(state)?;
    let previous=property(&name,key)?;
    let replacement=if value{"true"}else{"false"};
    if previous==replacement{return Some(state)}
    let (id,properties)=name.split_once('[')?;
    let mut fields=properties.strip_suffix(']')?.split(',').map(str::to_owned).collect::<Vec<_>>();
    let target=fields.iter_mut().find(|field|field.split_once('=').is_some_and(|(k,_)|k==key))?;
    *target=format!("{key}={replacement}");
    host.block_state_id(&format!("{id}[{}]",fields.join(",")))
}

fn assemble(host: &mut dyn ServerHost, level: LevelRef, base: Pos, state: BlockState) -> Option<()> {
    let direction = facing(&host.block_state_string(state)?)?;
    if level.block_state(host, base) != Some(state) {
        return None;
    }
    let assembled = base_flag(host,state,"assembled",true)?;
    let parts = planned_parts(host, level, base, direction)?;

    gate_assembly::apply(&mut PlacementWorld { host, level }, parts, (base, state, assembled))
}

fn companion_state(host: &dyn ServerHost, direction: Facing, part: &str, wet: bool) -> Option<BlockState> {
    host.block_state_id(&format!(
        "{RING}[facing={},orientation={},stargate_part={part},waterlogged={wet}]",
        direction.name(), direction.orientation()
    ))
}

fn matches_part(host:&dyn ServerHost,actual:BlockState,direction:Facing,part:&str)->bool{
    host.block_state_string(actual).is_some_and(|s|s.split('[').next()==Some(RING) && facing(&s)==Some(direction)
        && property(&s,"stargate_part").is_some_and(|name|iris::unshielded(name)==part))
}

pub(crate) fn rubbing_base(host: &dyn ServerHost, level: LevelRef, pos: Pos, state: &str) -> Option<Pos> {
    let direction = facing(state)?;
    let name = iris::unshielded(property(state, "stargate_part")?);
    let &(_, x, y) = PARTS[1..].iter().find(|&&(part, _, _)| part == name)?;
    let base = direction.at(pos, -x, -y);
    base_state(host, level, base).filter(|(_, actual, _)| *actual == direction).map(|_| base)
}

pub(crate) fn supports_portal(id: &str) -> bool { id == BASE || family_portal::profile(id).is_some() }

pub(crate) fn portal_center(host: &dyn ServerHost, level:LevelRef, pos:Pos, facing:Facing) -> Option<[f64;3]> {
    let name=host.block_state_string(level.block_state(host,pos)?)?;
    match name.split('[').next()? {
        BASE => Some(facing.center(pos)),
        id => family_portal::profile(id).map(|p| facing.center_with(pos,p.center)),
    }
}

fn base_state(host: &dyn ServerHost, level: LevelRef, base: Pos) -> Option<(BlockState, Facing, bool)> {
    let state = level.block_state(host, base)?;
    let name = host.block_state_string(state)?;
    if !supports_portal(name.split_once('[')?.0) || property(&name, "assembled") != Some("true") {
        return None;
    }
    Some((state, facing(&name)?, property(&name, "connected") == Some("true")))
}

#[path = "gate_obstruction_generated.rs"]
mod obstruction;

fn aperture_result(blocked: usize, unread: usize, limit: usize) -> Option<bool> {
    if blocked >= limit { Some(true) }
    else if blocked + unread < limit { Some(false) }
    else { None }
}

#[cfg(test)]
mod aperture_tests {
    use super::aperture_result;

    #[test]
    fn a_missing_edge_chunk_only_delays_the_result_when_it_could_change_it() {
        assert_eq!(aperture_result(11, 0, 12), Some(false));
        assert_eq!(aperture_result(10, 1, 12), Some(false));
        assert_eq!(aperture_result(11, 1, 12), None);
        assert_eq!(aperture_result(12, 1, 12), Some(true));
    }
}

/// An unreadable aperture does not prove that a destination is blocked.
pub(crate) fn is_gate_obstructed(host: &dyn ServerHost, level: LevelRef, base: Pos) -> Option<bool> {
    use mod_api::HostBlockStates;
    let (state, facing, _) = base_state(host, level, base)?;
    let name=host.block_state_string(state)?;
    let block = name.split('[').next()?;
    let native_default = family_portal::profile(block).map_or(obstruction::LIMIT, |p| p.limit);
    let limit = crate::dhd::gate_policy::obstruction_limit(block == obstruction::TOLLAN_BASE, native_default);
    let mut obstructing = 0;
    let mut missing = 0;
    for &(across, up) in obstruction::OFFSETS {
        let at = facing.at(base, across, up);
        let cell = || {
            if !level.is_loaded(host, at) { return None }
            let state = level.block_state(host, at)?;
            let text = host.block_state_string(state)?;
            let id = text.split('[').next()?;
            let replaceable = host.block_states().replaceable(state)?;
            let gate = obstruction::GATE_BLOCKS.contains(&id);
            let shield = obstruction::SHIELD_BLOCKS.contains(&id);
            let lava = level.fluid_state(host, at).is_some_and(|fluid| fluid.fluid.id(host) == "minecraft:lava");
            let flags = u8::from(replaceable) | (u8::from(gate) << 1) | (u8::from(shield) << 2) | (u8::from(lava) << 3);
            Some(obstruction::PREDICATE & (1u16 << flags) != 0)
        };
        match cell() {
            Some(true) => obstructing += 1,
            None => missing += 1,
            Some(false) => {}
        }
        if obstructing >= limit { return Some(true) }
    }
    aperture_result(obstructing, missing, limit)
}

pub(crate) fn complete(host: &dyn ServerHost, level: LevelRef, base: Pos) -> bool {
    integrity(host, level, base) == Some(true)
}

/// `None` means the host cannot presently see all the required blocks.
pub(crate) fn integrity(host: &dyn ServerHost, level: LevelRef, base: Pos) -> Option<bool> {
    let state = host.block_state_string(level.block_state(host, base)?)?;
    if let Some(id)=state.split('[').next() && family_portal::profile(id).is_some() {
        return families::integrity(host, level, base, id);
    }
    if state.split('[').next() != Some(BASE) || property(&state, "assembled") != Some("true") {
        return Some(false);
    }
    let direction = facing(&state)?;
    let mut loaded = true;
    for (part, pos) in cells(base, direction) {
        match level.block_state(host, pos) {
            None => loaded = false,
            Some(actual) if !matches_part(host,actual,direction,part) => return Some(false),
            Some(_) => {}
        }
    }
    loaded.then_some(true)
}

pub(crate) fn connected(host: &dyn ServerHost, level: LevelRef, base: Pos) -> bool {
    connected_facing(host, level, base).is_some()
}

pub(crate) fn connected_facing(host: &dyn ServerHost, level: LevelRef, base: Pos) -> Option<Facing> {
    let (_, facing, connected) = base_state(host, level, base)?;
    connected.then_some(facing)
}

pub(crate) fn set_connected(
    host: &mut dyn ServerHost,
    level: LevelRef,
    base: Pos,
    connected: bool,
) -> Option<()> {
    let (before, _, current) = base_state(host, level, base)?;
    if current != connected {
        let state=base_flag(host,before,"connected",connected)?;
        if !matches!(level.set_block(host, base, state, flags()), Ok(true)) {
            return None;
        }
    }
    Some(())
}

#[path = "gate_assembly.rs"]
mod gate_assembly;

struct PlacementWorld<'a> {
    host: &'a mut dyn ServerHost,
    level: LevelRef,
}

impl gate_assembly::World for PlacementWorld<'_> {
    type State = BlockState;
    fn read(&self, pos: Pos) -> Option<BlockState> {
        self.level.block_state(self.host, pos)
    }
    fn set(&mut self, pos: Pos, state: BlockState) -> bool {
        matches!(self.level.set_block(self.host, pos, state, flags()), Ok(true))
    }
    fn restore_failed(&self, pos: Pos) {
        eprintln!("[StargateJourney] Could not restore gate placement at {pos:?} in {}", self.level.dimension_id());
    }
}

#[derive(Default)]
pub(crate) struct Cleanup(Mutex<BTreeSet<(String, Pos, Facing)>>);

impl Cleanup {
    pub(crate) fn clear(&self) {
        PLACEMENTS.lock().unwrap().clear();
        manual::clear();
        recovery::clear();
        if let Ok(mut queue) = self.0.lock() {
            queue.clear();
        }
    }

    pub(crate) fn changed(&self, level: &dyn LevelHost, event: &BlockChangedEvent, registry: &GateRegistry) {
        let old_block = level.state_block(event.old);
        if event.old == event.new || !matches!(old_block, Some(BASE | RING)) {
            return;
        }
        let Some(state) = level.state_string(event.old) else { return };
        let Some(direction) = facing(&state) else { return };
        let pos = [event.pos.x, event.pos.y, event.pos.z];
        let base = if old_block == Some(BASE) {
            if property(&state, "assembled") != Some("true") {
                return;
            }
            if level.state_block(event.new) == Some(BASE)
                && level.state_string(event.new).is_some_and(|new| {
                    property(&new, "assembled") == Some("true") && facing(&new) == Some(direction)
                })
            {
                return;
            }
            pos
        } else {
            let Some(part) = property(&state, "stargate_part") else { return };
            let part=iris::unshielded(part);
            if level.state_block(event.new)==Some(RING) && level.state_string(event.new).is_some_and(|s|
                facing(&s)==Some(direction) && property(&s,"stargate_part").is_some_and(|name|iris::unshielded(name)==part)){return}
            let Some(&(_, x, y)) = PARTS[1..].iter().find(|&&(name, _, _)| name == part) else { return };
            direction.at(pos, -x, -y)
        };
        let dimension = event.dimension.key().id().to_string();
        manual::forget(&dimension,base);
        registry.forget(&dimension, base);
        if let Ok(mut queue) = self.0.lock() {
            queue.insert((dimension, base, direction));
        }
    }

    pub(crate) fn tick(&self, host: &mut dyn ServerHost, level: LevelRef) {
        if !level.in_place(host) {
            return;
        }
        finish_placements(host, level);
        let dimension = host.dimension().to_owned();
        let Ok(mut queue) = self.0.lock() else { return };
        let mut retry = std::mem::take(&mut *queue);
        drop(queue);
        retry.retain(|(target, base, direction)| {
            *target != dimension || !remove(host, level, *base, *direction)
        });
        if let Ok(mut queue) = self.0.lock() {
            queue.append(&mut retry);
        }
    }
}

fn remove(host: &mut dyn ServerHost, level: LevelRef, base: Pos, direction: Facing) -> bool {
    let Some(air) = host.block_state_id(families::DRY_REPLACEMENT) else { return false };
    if level.block_state(host, base).is_none() {
        return false;
    }
    let assembled = base_state(host, level, base).is_some_and(|(_, facing, _)| facing == direction);
    let mut remaining = Vec::new();
    let mut intact = assembled;
    for (part, pos) in cells(base, direction) {
        let Some(actual) = level.block_state(host, pos) else { return false };
        if matches_part(host,actual,direction,part) {
            let Some(state)=host.block_state_string(actual) else{return false};
            let next=if property(&state,"waterlogged")==Some("true"){
                let Some(water)=host.block_state_id(families::WET_REPLACEMENT) else{return false};
                water
            }else{air};
            remaining.push((pos, actual, next));
        } else {
            intact = false;
        }
    }
    if intact {
        return true;
    }
    let mut done = true;
    let key = (level.dimension_id().to_owned(), base);
    if assembled {
        let next = if recovery::keep_base(&key) {
            level.block_state(host,base).and_then(|s|base_flag(host,s,"connected",false))
                .and_then(|s|base_flag(host,s,"assembled",false))
        } else {
            Some(air)
        };
        let Some(next) = next else { return false };
        done &= matches!(level.set_block(host, base, next, flags()), Ok(true));
    }
    if done {
        recovery::finished(&key);
    }
    for (pos, state, replacement) in remaining {
        if level.block_state(host, pos) == Some(state) {
            done &= matches!(level.set_block(host, pos, replacement, flags()), Ok(true));
        }
    }
    done
}

struct Renderer {
    connections: Connections,
    audio: GateAudio,
    registry: GateRegistry,
}

#[mod_api::horizon_part]
impl BlockPart for Renderer {}

#[mod_api::horizon_part]
impl BlockEntityPart for Renderer {
    fn on_chunk_unloaded(&self,side:mod_api::HostSide<'_>,event:&mut mod_api::OnChunkUnloadedEvent<'_>){
        if let mod_api::HostSide::Server(host)=side{manual::forget(host.dimension(),event.pos);}
    }
    fn block_entity_client_ticks(&self, _: &dyn ClientHost, event: &mut BlockEntityClientTicksEvent<'_>) {
        event.ticks = true;
    }

    fn block_entity_client_tick(
        &self,
        host: &mut dyn ClientHost,
        event: &mut BlockEntityClientTickEvent<'_>,
    ) {
        let Some(state) = host.block_state_string(event.state) else {return};
        let Some(frame) = facing(&state) else {return};
        let connected = property(&state, "connected") == Some("true");
        stability::tick(host,event.block_entity,event.pos,connected,power::below_stable_energy(&event.entity.nbt));
        let film=family_portal::milky_body(&event.entity.nbt).map(|b|(b.film.events,b.film.rotation,crate::gate_audio::CLOSE_CUE_WINDOW,None));
        self.audio.tick(host, event.block_entity, event.pos, &event.entity.nbt, connected, frame.center(event.pos),film);
    }

    fn block_entity_update_tag(&self, event: &mut BlockEntityUpdateTagEvent<'_>) -> Option<Compound> {
        let mut tag=dial_animation::update_tag(&event.entity.nbt).unwrap_or_default();
        variants::sync(&event.entity.nbt,&mut tag);
        manual::update_tag(&event.entity.nbt,&mut tag);
        power::sync_stability(&event.entity.nbt,&mut tag);
        for key in [iris::source::IRIS_PROGRESS,iris::source::OLD_IRIS_PROGRESS,iris::source::IRIS_INVENTORY] {
            if let Some(v)=event.entity.nbt.get(&key.into()){tag.insert(key.into(),v.clone());}
        }
        (!tag.is_empty()).then_some(tag)
    }

    fn block_entity_ticks(&self, _: &dyn Host, event: &mut BlockEntityTicksEvent<'_>) {
        event.ticks = event.block == BASE;
    }

    fn block_entity_tick(&self, host: &mut dyn ServerHost, event: &mut BlockEntityTickEvent<'_>) {
        *event.reply = BlockEntityTickReply::Unchanged;
        let Some(level) = host.level(host.dimension()) else { return };
        if connected(host, level, event.pos) && !self.connections.contains(host.dimension(), event.pos) {
            let _ = set_connected(host, level, event.pos, false);
            return;
        }
        let manual_changed=manual::tick(level.dimension_id(),event.pos,BASE,&mut event.entity.nbt,connected(host,level,event.pos));
        let iris_changed=iris::tick(host,level,event.pos,&mut event.entity.nbt);
        if self.registry.remember(host, level, event.pos, &mut event.entity.nbt) || iris_changed || manual_changed {
            *event.reply = BlockEntityTickReply::Changed;
        }
    }

    fn block_entity_render_bounding_box(
        &self,
        host: &dyn ClientHost,
        event: &mut BlockEntityRenderBoundingBoxEvent<'_>,
    ) {
        let Some(state) = host.block_state_string(event.state) else { return };
        let Some(frame) = facing(&state) else { return };
        let center = frame.center([0;3]).map(|v| v as f32);
        let radius = (BOUNDS[4] - BOUNDS[1]) * 0.5 + 1.;
        let reach = if property(&state, "connected") == Some("true") {
            radius.max(dial_animation::kawoosh_reach().ceil() + 1.)
        } else { radius };
        *event.bounds = std::array::from_fn(|i| center[i%3] + if i<3 {-reach} else {reach});

    }

    fn block_entity_submit(&self, host: &dyn ClientHost, event: &mut BlockEntitySubmitEvent<'_>) {
        let Some(state) = host.block_state_string(event.state) else { return };
        let rear=client_views::rear_milky(host,&event.entity.nbt);
        let selectable=variants::uses_defaults(&event.entity.nbt,BASE);
        if property(&state, "assembled") != Some("true") {
            let Some(direction) = facing(&state) else { return };
            let draw = &mut *event.draw;
            draw.push();
            draw.translate(direction.center([0;3]).map(|v| v as f32));
            draw.rotate_about([0., 1., 0.], direction.model_rotation(), [0.; 3]);
        draw.rotate_about([1., 0., 0.], direction.tilt(), [0.; 3]);
            let body=family_portal::milky_body(&event.entity.nbt);
            for &(sprite, corners, tint) in body.map_or(if rear{crate::milky_way_generated::REAR_RECOVERY_BASE_FACES}else{crate::milky_way_generated::RECOVERY_BASE_FACES},|b|b.recovery) {
                let _ = draw.quad(sprite, corners, [0., 0., 16., 16.], tint);
            }
            draw.pop();
            if !selectable { draw.keep(); }
            return;
        }
        let Some(direction) = facing(&state) else { return };
        let draw = &mut *event.draw;
        draw.push();
        draw.translate(direction.center([0;3]).map(|v| v as f32));
        draw.rotate_about([0., 1., 0.], direction.model_rotation(), [0.; 3]);
        draw.rotate_about([1., 0., 0.], direction.tilt(), [0.; 3]);
        let connected = property(&state, "connected") == Some("true");
        let animating = dial_animation::draw_gate(host,draw, &event.entity.nbt, connected, stability::active(host,event.pos),client_views::alternate(host),rear);
        let partial=draw.partial();
        let iris_moving=iris::draw(draw,&event.entity.nbt,partial);
        draw.pop();
        if !selectable && !variants::reload::has_listener_entry(&variants::selected(&event.entity.nbt)) && !family_portal::switchable_milky_symbols(&event.entity.nbt) && !family_portal::movie_selectable(host,&event.entity.nbt,rear) && !animating && !iris_moving {
            draw.keep();
        }
    }
}
