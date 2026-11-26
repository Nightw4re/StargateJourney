//! Server-owned ring panel page selection. The client receives display data
//! and sends only a slot number; the server resolves its current action again.
use std::{collections::HashMap, sync::{LazyLock, Mutex}};
use mod_api::{BlockEntityRef, ClientHost, Compound, Host, LevelRef, ServerHost, Text};
use super::{Pos, ui, words};
use crate::ring_route::identity::Id;

#[path = "ring_network_generated.rs"]
mod original;
#[path = "ring_memory_page.rs"]
mod memory;
#[path = "ring_control_page.rs"]
mod control;

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Page {
    Manual {slot: usize, second: bool, id:Id, length:usize},
    Material {slot:usize},
    Network { slot: usize, frequency: i32 },
    Memory { slot: usize, number: usize },
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Action {
    Travel(Id),
    ManualEnter(Page),
    Open(Page),
    Back(Page),
    Dial(Page, Id),
    Coordinates(Page, Pos),
}

impl Action {
    pub(super) fn closes(self) -> bool {
        matches!(self, Self::Dial(..) | Self::Travel(..) | Self::Coordinates(..) | Self::ManualEnter(..))
    }

    pub(super) fn run(self, host: &mut dyn ServerHost, level: LevelRef, panel: Pos, player: u128) -> Result<(), &'static str> {
        let destination = match self {
            Self::Open(page) => {
                PAGES.lock().unwrap().insert((level, panel), page);
                return Ok(());
            }
            Self::Back(_) => {
                PAGES.lock().unwrap().remove(&(level, panel));
                return Ok(());
            }
            Self::Coordinates(_, position) => {
                PAGES.lock().unwrap().remove(&(level, panel));
                return crate::ring_route::press(host,level,panel,position,player);
            }
            Self::Dial(_, pos) => {
                PAGES.lock().unwrap().remove(&(level, panel));
                pos
            }
            Self::ManualEnter(page) => {
                let Page::Manual {id,length,..} = page else {return Err("Invalid manual transport page")};
                PAGES.lock().unwrap().remove(&(level,panel));
                return crate::ring_route::press_id(host,level,panel,&id[..length],player);
            }
            Self::Travel(pos) => pos,
        };
        crate::ring_route::press_id(host, level, panel, &destination, player)
    }
}

type Pages = HashMap<(LevelRef, Pos), Page>;
static PAGES: LazyLock<Mutex<Pages>> = LazyLock::new(Mutex::default);

pub(super) fn clear() {
    PAGES.lock().unwrap().clear();
}

fn frequency(host: &dyn Host, entity: BlockEntityRef, slot: usize) -> Option<i32> {
    let nbt = entity.item_slot(host, slot as u32).ok()??.to_nbt(host)?;
    super::power::frequency(&nbt)
}

const DISABLED: i32 = 0;
pub(super) const DESTINATION: i32 = 1;
const OPEN: i32 = 2;
const RETURN: i32 = 3;
const NO_MATCH: i32 = -1;
const UNPROGRAMMED: i32 = -2;

pub(super) fn display(host: &dyn ServerHost, level: LevelRef, pos: Pos, data: &Compound, entity: BlockEntityRef)
    -> (Vec<i32>, [Option<Action>; ui::COUNT]) {
    let modes = super::crystal_modes(host, entity, data);
    let power = super::panel_energy(data);
    let selected = {
        let mut pages = PAGES.lock().unwrap();
        let current = match pages.get(&(level,pos)).copied() {
            Some(Page::Network { slot, .. }) if modes.get(slot) == Some(&original::NETWORK) => {
                Some(Page::Network { slot, frequency: frequency(host,entity,slot).unwrap_or(original::DEFAULT_FREQUENCY) })
            }
            Some(page @ Page::Manual {slot,..}) if modes.get(slot) == Some(&control::layout::MANUAL) => Some(page),
            Some(page @ Page::Material {slot}) if modes.get(slot) == Some(&control::layout::MATERIALIZATION) => Some(page),
            Some(page @ Page::Memory { slot, .. }) if modes.get(slot) == Some(&memory::layout::MEMORY) => Some(page),
            _ => None,
        };
        if let Some(page) = current { pages.insert((level,pos), page); }
        else { pages.remove(&(level,pos)); }
        current
    };
    let mut buttons = [None; ui::COUNT];
    let mut frames = modes;
    let mut codes = [DISABLED; ui::COUNT];
    let mut positions = [[0; 3]; ui::COUNT];
    if let Some(page @ (Page::Manual {..} | Page::Material {..})) = selected {
        control::show(host,level,pos,page,&mut buttons,&mut frames,&mut codes,&mut positions);
    } else if let Some(page @ Page::Memory {slot,number}) = selected {
        let entries = memory::read(host,entity,slot);
        memory::show(page,slot,number,&entries,&mut buttons,&mut frames,&mut codes,&mut positions);
    } else if let Some(page @ Page::Network {frequency,..}) = selected {
        frames.fill(original::NETWORK);
        let mut targets = crate::ring_route::network_targets(host,level,pos,frequency).into_iter();
        for &i in original::SLOTS {
            if let Some((target, id)) = targets.by_ref().find_map(|target| {
                    crate::ring_route::id_at(level.dimension_id(), target).map(|id| (target, id))
                }) {
                buttons[i] = Some(Action::Dial(page,id));
                positions[i] = target;
                codes[i] = DESTINATION;
            } else {
                positions[i][0] = frequency;
                codes[i] = NO_MATCH;
            }
        }
        frames[original::BACK_SLOT] = original::RETURN;
        buttons[original::BACK_SLOT] = Some(Action::Back(page));
        codes[original::BACK_SLOT] = RETURN;
    } else {
        let mut targets = crate::ring_route::targets(host,level,pos).into_iter();
        let specialized = modes.iter().any(|mode| *mode != ui::DEFAULT);
        let linked = !specialized || crate::ring_route::linked_platform(host,level,pos).is_some();
        for (i, mode) in modes.into_iter().enumerate() {
            if mode == ui::DEFAULT {
                if let Some((target, id)) = targets.by_ref().find_map(|target| {
                    crate::ring_route::id_at(level.dimension_id(), target).map(|id| (target, id))
                }) {
                    buttons[i] = Some(Action::Travel(id));
                    positions[i] = target;
                    codes[i] = DESTINATION;
                }
            } else if mode == memory::layout::MEMORY {
                let count = memory::read(host,entity,i).iter().filter(|entry| crate::crystal_memory::is_ring_target(entry)).count();
                positions[i][0] = count as i32;
                codes[i] = memory::EMPTY;
                if count != 0 && linked {
                    codes[i] = memory::OPEN;
                    buttons[i] = Some(Action::Open(Page::Memory {slot:i, number:0}));
                }
            } else if mode == control::layout::MANUAL && linked {
                buttons[i] = Some(Action::Open(control::manual(i)));
                codes[i] = control::OPEN_MANUAL;
            } else if mode == control::layout::MATERIALIZATION && linked {
                buttons[i] = Some(Action::Open(Page::Material {slot:i}));
                codes[i] = control::OPEN_MATERIAL;
            } else if mode == original::NETWORK {
                if let Some(frequency) = frequency(host,entity,i) {
                    if linked {
                        positions[i][0] = frequency;
                        buttons[i] = Some(Action::Open(Page::Network {slot:i, frequency}));
                        codes[i] = OPEN;
                    }
                } else {
                    codes[i] = UNPROGRAMMED;
                }
            }
        }
    }
    let mut sync = words(power.clamp(0, i64::from(i32::MAX)) as i32).to_vec();
    for i in 0..ui::COUNT {
        sync.extend([codes[i], frames[i]]);
        sync.extend(positions[i].into_iter().flat_map(words));
    }
    (sync, buttons)
}

pub(super) fn tooltip(host: &dyn ClientHost, data: &[i32], powered: bool) -> Option<String> {
    let frequency = super::number(&data[2..4]).to_string();
    let translate = |key, args| host.text_string(&Text::translate(key, args)).ok();
    match data[0] {
        UNPROGRAMMED => translate(original::UNPROGRAMMED, vec![]),
        OPEN if powered => Some(format!("{}: {frequency}", translate(original::FREQUENCY, vec![])?)),
        RETURN if powered => translate(original::BACK, vec![]),
        NO_MATCH => translate(original::NO_TARGET, vec![Text::literal(frequency)]),
        _ => control::tooltip(host,data).or_else(|| memory::tooltip(host,data,powered)),
    }
}


