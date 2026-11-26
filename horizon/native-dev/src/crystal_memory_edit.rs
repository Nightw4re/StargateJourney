//! Prepare one list replacement before committing it to the destination slot.
use super::packet::{MemoryAction, Request};
use crate::crystal_memory as memory;

pub(super) fn current(request: &Request, token: i32, revision: i32) -> bool {
    request.token == token && request.revision == revision
}

/// `resolved` contains an entry read from the authoritative source slot or world.
/// A rejected edit drops the private list and leaves both inventory slots intact.
pub(super) fn prepare<T>(
    request: &Request,
    mut entries: Vec<T>,
    capacity: usize,
    resolved: Option<T>,
    rename: impl FnOnce(&mut T, &str),
) -> Option<Vec<T>> {
    let changed = match &request.action {
        MemoryAction::Copy(_) | MemoryAction::StopCopy => return None,
        MemoryAction::Rename(index, name) => {
            rename(entries.get_mut(*index)?, name);
            true
        }
        MemoryAction::Delete(index) => memory::remove(&mut entries, *index),
        MemoryAction::Move(from, to) => from.abs_diff(*to) == 1 && memory::swap(&mut entries, *from, *to),
        MemoryAction::Paste { source_hand, source, target } => {
            if *source_hand == request.hand && *target == Some(*source) {
                return None;
            }
            let entry = resolved?;
            match target {
                Some(index) => memory::replace(&mut entries, *index, entry),
                None => memory::append(&mut entries, entry, capacity, memory::PASTE_NEW_OVERWRITE),
            }
        }
        MemoryAction::Coordinates(_) | MemoryAction::Transporter(_) => {
            memory::append(&mut entries, resolved?, capacity, false)
        }
    };
    changed.then_some(entries)
}

