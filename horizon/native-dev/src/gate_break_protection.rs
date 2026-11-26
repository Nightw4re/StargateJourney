//! StargateBlockState protects the physical gate during progressive mining.
use mod_api::{Flow, Host, HostSide, LevelRef, PlayerBreakSpeedEvent};

use crate::dhd::gate_policy;
use crate::milky_way::{families, property, Pos};

fn protected(host: &dyn Host, level: LevelRef, pos: Pos, allow: bool) -> bool {
    let state_at = |cell| host.block_state_string(level.block_state(host, cell)?);
    let Some(state) = state_at(pos) else { return false };
    let Some(owner) = families::mining_owner(&state, pos) else { return false };
    let base = if owner == pos { Some(state) } else { state_at(owner) };
    let Some(base) = base else { return false };
    if !families::mining_base(&base) || host.block_entity(level, owner).is_none() {
        return false;
    }
    gate_policy::unbreakable(allow, property(&base, "connected") == Some("true"))
}

pub(crate) fn speed(side: HostSide<'_>, event: &mut PlayerBreakSpeedEvent) -> Flow {
    let (host, client): (&dyn Host, bool) = match side {
        HostSide::Server(host) => (host, false),
        HostSide::Client(host) => (host, true),
    };
    let allow = gate_policy::allow_break(client);
    if !gate_policy::unbreakable(allow, true) && !gate_policy::unbreakable(allow, false) {
        return Flow::Continue;
    }
    let Some(level) = host.level(host.dimension()) else { return Flow::Continue };
    if protected(host, level, event.pos, allow) {
        // destroy_progress returns zero for a cancelled player_break_speed event.
        // Creative instant destruction never uses progressive mining.
        Flow::Cancel
    } else {
        Flow::Continue
    }
}

