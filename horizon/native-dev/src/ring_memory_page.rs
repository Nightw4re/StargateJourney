//! Read the same nested crystal component edited by the pocket computer.
use mod_api::{BlockEntityRef, ClientHost, Compound, Host, Text};
use super::{Action, Page, Pos, original, ui};
use crate::crystal_memory as memory;
use crate::ring_route;

#[path = "ring_memory_generated.rs"]
pub(super) mod layout;

pub(super) const OPEN: i32 = 4;
pub(super) const NEXT: i32 = 5;
pub(super) const PREVIOUS: i32 = 6;
pub(super) const EMPTY: i32 = -3;
const NO_ENTRY: i32 = -4;
const BAD_ID: i32 = -5;
const BAD_POS: i32 = -6;
const LAST: i32 = -7;
// The code also identifies the crystal slot and entry for its client-local name.
pub(super) const ENTRY: i32 = 16;

pub(super) fn read(host: &dyn Host, entity: BlockEntityRef, slot: usize) -> Vec<Compound> {
    let Some(stack) = entity.item_slot(host,slot as u32).ok().flatten() else { return vec![] };
    let component = stack.components().and_then(|c| c.as_nbt().get(&memory::COMPONENT.into()));
    memory::entries(component).unwrap_or_default()
}

pub(super) fn show(
    page: Page, slot: usize, number: usize, list: &[Compound],
    actions: &mut [Option<Action>;ui::COUNT], frames: &mut [i32;ui::COUNT],
    codes: &mut [i32;ui::COUNT], positions: &mut [Pos;ui::COUNT],
) {
    frames.fill(layout::MEMORY);
    codes.fill(NO_ENTRY);
    for (button, cell) in layout::cells(list.len(),number).into_iter().enumerate() {
        let index = match cell {
            layout::Cell::Back => {
                frames[button] = original::RETURN;
                codes[button] = super::RETURN;
                actions[button] = Some(Action::Back(page));
                continue;
            }
            layout::Cell::Previous(previous) => {
                frames[button] = layout::PAGE_BACK;
                codes[button] = PREVIOUS;
                positions[button][0] = previous as i32;
                actions[button] = Some(Action::Open(Page::Memory {slot,number:previous}));
                continue;
            }
            layout::Cell::Next(next,enabled) => {
                frames[button] = layout::PAGE_FORWARD;
                codes[button] = if enabled {NEXT} else {LAST};
                positions[button][0] = next as i32;
                if enabled { actions[button] = Some(Action::Open(Page::Memory {slot,number:next})); }
                continue;
            }
            layout::Cell::Entry(index) => index,
        };
        let Some(entry) = list.get(index) else {continue};
        match memory::ring_target(entry) {
            memory::RingTarget::Id(raw) => {
                let Some((_, position)) = ring_route::by_id(raw) else {codes[button] = BAD_ID; continue};
                let Ok(id) = raw.try_into() else {codes[button] = BAD_ID; continue};
                actions[button] = Some(Action::Dial(page,id));
                positions[button] = position;
            }
            memory::RingTarget::Coordinates(position) => {
                actions[button] = Some(Action::Coordinates(page,position));
                positions[button] = position;
            }
            memory::RingTarget::InvalidId => { codes[button] = BAD_ID; continue; }
            memory::RingTarget::InvalidCoordinates => { codes[button] = BAD_POS; continue; }
            memory::RingTarget::Other => continue,
        }
        codes[button] = ENTRY + (index*ui::COUNT + slot) as i32;
    }

}

pub(super) fn tooltip(host: &dyn ClientHost, data: &[i32], powered: bool) -> Option<String> {
    let code = data[0];
    let n = super::super::number(&data[2..4]);
    let translated = |key| host.text_string(&Text::translate(key,vec![])).ok();
    match code {
        OPEN | EMPTY => Some(format!("{}: {n}",translated(layout::MEMORY_ENTRIES)?)),
        NEXT | LAST => Some(format!("{} ({n})",translated(layout::NEXT_LABEL)?)),
        PREVIOUS => Some(format!("{} ({n})",translated(layout::PREVIOUS_LABEL)?)),
        BAD_ID => translated(layout::INVALID_ID),
        BAD_POS => translated(layout::INVALID_LOCATION),
        NO_ENTRY => translated(layout::NO_ENTRY),
        code if code >= ENTRY && powered => {
            let encoded = (code - ENTRY) as usize;
            let stack = host.local_player()?.container_menu(host)?.slot(host, encoded % ui::COUNT)??;
            let tag = stack.components().and_then(|c| c.as_nbt().get(&memory::COMPONENT.into()));
            let entries = memory::entries(tag)?;
            let name = memory::name(entries.get(encoded / ui::COUNT)?);
            let pos = format!("[{} {} {}]", n,super::super::number(&data[4..6]),super::super::number(&data[6..8]));
            Some(if name.is_empty() {pos} else {format!("{name} {pos}")})
        }
        _ => None,
    }
}
