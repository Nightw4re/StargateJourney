//! Recalculate the original cable connector properties when a neighbour changes.
use mod_api::{BlockPart, BlockPos, BlockState, BlockUpdateFlags, Direction, FluidKey, LevelDimension, LevelHost,
    LevelRef, LevelTicksHost, Registrar, ServerHost, StateForPlacementEvent, UpdateShapeEvent, ENERGY};
use std::collections::BTreeSet;
use std::sync::Mutex;

include!("cable_blocks_generated.rs");
#[path="cable_network.rs"] mod network;

static DIRTY: Mutex<BTreeSet<(&'static str,[i32;3])>> = Mutex::new(BTreeSet::new());

fn changed(dimension:LevelDimension,pos:BlockPos) {
    network::changed(dimension.key().id());
    DIRTY.lock().unwrap().insert((dimension.key().id(),[pos.x,pos.y,pos.z]));
}

struct Cable(FluidKey);

#[mod_api::horizon_part]
impl BlockPart for Cable {
    fn state_for_placement(&self,host:&dyn LevelHost,e:&mut StateForPlacementEvent<'_>) -> Option<Option<BlockState>> {
        changed(e.dimension,e.context.pos);
        Some(host.state_with_property(e.state,"waterlogged",if e.fluid.fluid == self.0 {"true"} else {"false"}))
    }
    fn update_shape(&self,host:&mut dyn LevelTicksHost,e:&mut UpdateShapeEvent) -> Option<BlockState> {
        if let Some(state)=host.state_string(e.neighbour) {
            network::track_rod(e.dimension.key().id(),[e.pos.x,e.pos.y,e.pos.z],
                [e.neighbour_pos.x,e.neighbour_pos.y,e.neighbour_pos.z],&state);
        }
        changed(e.dimension,e.pos);
        None
    }
}

pub(crate) use network::{debug_rows, java_debug_rows};
pub(super) fn clear() { DIRTY.lock().unwrap().clear(); network::clear(); }

pub(super) fn load_config(host: &dyn mod_api::Host) { network::load(host); }

pub(super) fn common_setting(key: &str) -> Option<i64> { network::setting(key) }

pub(super) fn register(r:&mut dyn Registrar) {
    network::register(r);
    let water = r.fluid_key("minecraft:water");
    for id in CABLES {
        let key = r.block_key(id);
        r.block_part(key,Cable(water));
    }
}

const SIDES: [(&str,Direction,[i32;3]);6] = [
    ("north",Direction::North,[0,0,-1]),("south",Direction::South,[0,0,1]),
    ("east",Direction::East,[1,0,0]),("west",Direction::West,[-1,0,0]),
    ("up",Direction::Up,[0,1,0]),("down",Direction::Down,[0,-1,0]),
];

pub(super) fn tick(host:&mut dyn ServerHost,level:LevelRef) {
    let work = {
        let mut dirty = DIRTY.lock().unwrap();
        let mut work = Vec::new();
        dirty.retain(|&(dim,pos)| {
            if dim == level.dimension_id() {work.push(pos);false} else {true}
        });
        work
    };
    network::flush_lightning(host,level);
    for pos in work {
        let Some(state) = level.block_state(host,pos).and_then(|s|host.block_state_string(s)) else {continue};
        let Some((id,properties)) = state.split_once('[') else {continue};
        if !CABLES.contains(&id) {continue}
        let mut values = properties.trim_end_matches(']').split(',').map(str::to_owned).collect::<Vec<_>>();
        for (name,direction,step) in SIDES {
            let target = std::array::from_fn(|i|pos[i]+step[i]);
            if !level.is_loaded(host,target) {continue}
            let Some(other) = level.block_state(host,target).and_then(|s|host.block_state_string(s)) else {continue};
            let block = other.split('[').next().unwrap_or(&other);
            let connector = if CABLES.contains(&block) {
                if block == id {CABLE} else {NONE}
            } else if level.capability(host,&ENERGY,target,Some(direction.opposite())).is_some()
                || (block.ends_with("lightning_rod") && block.starts_with("minecraft:")
                    && crate::milky_way::property(&other,"facing") == Some(name)) {BLOCK} else {NONE};
            if let Some(field) = values.iter_mut().find(|s|s.split_once('=').is_some_and(|(key,_)|key == name)) {
                *field = format!("{name}={connector}");
            }
        }
        let next = format!("{id}[{}]",values.join(","));
        if state != next && let Some(next) = host.block_state_id(&next) {
            let _ = level.set_block(host,pos,next,BlockUpdateFlags::CLIENTS);
        }
    }
}
