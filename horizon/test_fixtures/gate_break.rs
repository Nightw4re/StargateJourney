//! Read-only Horizon host used to exercise progressive mining's server and client callbacks.
use super::{BASE, Facing, Flow, Pos, RING};

#[derive(Clone, Copy)]
pub struct LevelRef;
pub struct PlayerBreakSpeedEvent { pub pos: Pos }
pub trait Host {
    fn dimension(&self) -> &'static str { "test:world" }
    fn level(&self, _: &str) -> Option<LevelRef> { Some(LevelRef) }
    fn state(&self, pos: Pos) -> Option<String>;
    fn block_state_string(&self, state: String) -> Option<String> { Some(state) }
    fn block_entity(&self, level: LevelRef, pos: Pos) -> Option<()>;
}
impl LevelRef {
    pub fn block_state(self, host: &dyn Host, pos: Pos) -> Option<String> { host.state(pos) }
}
pub enum HostSide<'a> { Server(&'a mut dyn Host), Client(&'a mut dyn Host) }

struct Grid {
    base: Pos,
    cell: Pos,
    base_state: String,
    ring_state: String,
    has_entity: bool,
}
impl Host for Grid {
    fn state(&self, pos: Pos) -> Option<String> {
        if pos == self.base { Some(self.base_state.clone()) }
        else if pos == self.cell { Some(self.ring_state.clone()) }
        else { None }
    }
    fn block_entity(&self, _: LevelRef, pos: Pos) -> Option<()> {
        (self.has_entity && pos == self.base).then_some(())
    }
}
pub fn check(base_id: &str, ring_id: &str) {
    let base = [-2, 71, 17];
    for (client, pitch) in [(false, 0.), (true, 90.)] {
        let f = Facing::placement(90., pitch);
        for &(part, shielded, x, y) in super::iris::CORNERS {
            // Tollan's smaller ring does not use the two upper full-size corners.
            if base_id != BASE && super::family::part_offset(base_id, part).is_none() {continue}
            let variants: &[&str] = if base_id=="sgjourney:tollan_stargate" { &[part] } else { &[part, shielded] };
            for part in variants {
                let cell = f.at(base, x, y);
                let mut grid=Grid {
                    base, cell, has_entity:true,
                    base_state:format!("{base_id}[facing={},orientation={},assembled=true,connected=true]", f.name(), f.orientation()),
                    ring_state:format!("{ring_id}[facing={},orientation={},stargate_part={part}]", f.name(),f.orientation()),
                };
                for pos in [base, cell] {
                    let check = |g: &mut Grid, allow:bool, protected:bool| {
                        super::dhd::gate_policy::configure(client,allow);
                        let side = if client {HostSide::Client(g)} else {HostSide::Server(g)};
                        let flow=super::gate_break_protection::speed(side, &mut PlayerBreakSpeedEvent {pos});
                        assert_eq!(matches!(flow, Flow::Cancel), protected, "{base_id} {part} {pos:?}");
                    };
                    check(&mut grid,false,true);
                    check(&mut grid,true,false);
                    grid.has_entity=false;
                    check(&mut grid,false,false);
                    grid.has_entity=true;
                    grid.base_state=grid.base_state.replace("connected=true","connected=false");
                    check(&mut grid,false,false);
                    grid.base_state=grid.base_state.replace("connected=false","connected=true");
                }
                // A removed base replaced by an unrelated connected block cannot protect the ring.
                grid.base_state="other:machine[connected=true]".to_owned();
                super::dhd::gate_policy::configure(client,false);
                let side=if client {HostSide::Client(&mut grid)} else {HostSide::Server(&mut grid)};
                assert!(matches!(super::gate_break_protection::speed(side,&mut PlayerBreakSpeedEvent{pos:cell}),Flow::Continue));
            }
        }
    }
}

