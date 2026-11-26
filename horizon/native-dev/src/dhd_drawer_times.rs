//! Server menu data for the two timers in DHDCrystalScreen's advanced protocols tooltip.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Mutex;
use mod_api::{LevelRef, ServerHost};
use crate::dhd::{Connections, gate_policy};
use crate::gate_registry::GateRegistry;
use crate::milky_way::{Pos, iris::screen::words};

#[derive(Default)]
pub(crate) struct Viewers(Mutex<BTreeMap<u128, (LevelRef, Pos, i32)>>);

impl Viewers {
    pub(super) fn opened(&self, player:u128, level:LevelRef, pos:Pos, window:i32) {
        self.0.lock().unwrap().insert(player,(level,pos,window));
    }

    pub(crate) fn closed(&self, player:u128, window:i32) {
        let mut viewers=self.0.lock().unwrap();
        if viewers.get(&player).is_some_and(|v|v.2==window) { viewers.remove(&player); }
    }

    pub(crate) fn clear(&self) { self.0.lock().unwrap().clear(); }

    pub(crate) fn sync(&self, host:&mut dyn ServerHost, level:LevelRef, registry:&GateRegistry, links:&Connections) {
        let positions={
            let mut viewers=self.0.lock().unwrap();
            viewers.retain(|id,(world,_,window)| *world!=level || host.player(*id).is_some_and(|p|
                p.level(host)==Some(level) && p.container_menu(host).and_then(|m|m.container_id(host))==Some(*window)));
            viewers.values().filter(|v|v.0==level).map(|v|v.1).collect::<BTreeSet<_>>()
        };
        for pos in positions { update(host,level,pos,registry,links); }
    }
}

pub(super) fn update(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,registry:&GateRegistry,links:&Connections) {
    let Some(state)=level.block_state(host,pos).and_then(|s|host.block_state_string(s)) else{return};
    if !super::layout::DRAWERS.iter().any(|row|Some(row.0)==state.split('[').next()) {return}
    let Some(drawer)=host.block_entity(level,pos) else{return};
    let [open,last]=registry.pda_gate(host,level,pos).zip(level.game_time(host))
        .map_or([0,0],|(base,now)|links.interface_times(level.dimension_id(),base,now));
    let values=[i64::from(open),i64::from(last),gate_policy::max_open_ticks()]
        .into_iter().flat_map(words).collect::<Vec<_>>();
    if drawer.data_slots(host).as_ref()!=Some(&values) { let _=drawer.set_data_slots(host,values); }
}

