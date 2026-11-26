//! A block removal and its loot callback run synchronously. Harvest checks may
//! suppress that callback, so discard unclaimed snapshots at the end of the tick.
use std::collections::HashMap;

pub(super) struct Pending<T>(HashMap<(String, [i32; 3], u128), T>);

impl<T> Default for Pending<T> {
    fn default() -> Self { Self(HashMap::new()) }
}

impl<T> Pending<T> {
    pub(super) fn take(&mut self, dimension: &str, pos: [i32; 3], player: u128) -> Option<T> {
        self.0.remove(&(dimension.to_owned(), pos, player))
    }

    pub(super) fn store(&mut self, dimension: &str, pos: [i32; 3], player: u128, snapshot: T) {
        self.0.insert((dimension.to_owned(), pos, player), snapshot);
    }

    pub(super) fn expire(&mut self, dimension: &str) {
        self.0.retain(|(world, _, _), _| world != dimension);
    }
}

