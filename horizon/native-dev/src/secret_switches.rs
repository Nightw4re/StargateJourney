//! Minecraft's RotatedPillarBlock placement and SecretSwitchBlock's weak signal.
use mod_api::{AffectNeighborsAfterRemovalEvent, BlockPart, BlockSignalEvent, BlockState,
    Direction, InteractionResult, IsSignalSourceEvent, LevelHost, NeighbourUpdate, Registrar,
    ServerHost, StateForPlacementEvent, UseWithoutItemEvent};
#[path="secret_switches_generated.rs"] mod original;

pub(crate) fn register(registrar: &mut dyn Registrar) {
    for &id in original::IDS {
        let key = registrar.block_key(id);
        registrar.block_part(key, Switch);
    }
}

struct Switch;

fn powered(host: &dyn LevelHost, state: BlockState) -> bool {
    host.state_with_property(state, original::FLAG, "true") == Some(state)
}

#[mod_api::horizon_part]
impl BlockPart for Switch {
    fn state_for_placement(&self, host: &dyn LevelHost, event: &mut StateForPlacementEvent<'_>) -> Option<Option<BlockState>> {
        let axis = match event.context.face {
            Direction::Up | Direction::Down => "y",
            Direction::North | Direction::South => "z",
            Direction::East | Direction::West => "x",
        };
        Some(host.state_with_property(event.state, "axis", axis))
    }
    fn use_without_item(&self, host: &mut dyn ServerHost, event: &mut UseWithoutItemEvent<'_>) -> Option<InteractionResult> {
        let level = host.level(host.dimension())?;
        let state = host.block_state_string(level.block_state(host,event.click.pos)?)?;
        let next = match crate::milky_way::property(&state, original::FLAG)? {"true" => "false", "false" => "true", _ => return None};
        host.set_block_property_with(event.click.pos, original::FLAG, next, original::UPDATE);
        Some(InteractionResult::Consume)
    }
    fn block_signal(&self, host: &dyn LevelHost, event: &mut BlockSignalEvent) {
        if !event.direct {event.signal = original::signal(powered(host,event.state));}
    }
    fn is_signal_source(&self, _: &dyn LevelHost, event: &mut IsSignalSourceEvent) {
        event.source = true;
    }
    fn affect_neighbors_after_removal(&self, host: &dyn LevelHost, event: &mut AffectNeighborsAfterRemovalEvent<'_>) {
        if !event.moved && powered(host,event.state) {event.updates.push(NeighbourUpdate::Neighbours);}
    }
}

