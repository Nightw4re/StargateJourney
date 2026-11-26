//! Apply the multiblock footprint as one placement, including its final base state.
pub(super) trait World {
    type State: Copy + Eq;
    fn read(&self, pos: [i32; 3]) -> Option<Self::State>;
    fn set(&mut self, pos: [i32; 3], state: Self::State) -> bool;
    fn restore_failed(&self, pos: [i32; 3]);
}

pub(super) fn apply<W: World>(world: &mut W, parts: Vec<([i32; 3], W::State, W::State)>,
                              base: ([i32; 3], W::State, W::State)) -> Option<()> {
    let mut written = Vec::with_capacity(parts.len() + 1);
    // A neighbour notification can replace an earlier cell. Verify the whole
    // footprint before committing the base and again after its notifications.
    let intact = |w: &W, cells: &[([i32; 3], W::State, W::State)]| {
        cells.iter().all(|&(pos, _, after)| w.read(pos) == Some(after))
    };
    let count = parts.len();
    for (i, (pos, before, after)) in parts.into_iter().chain([base]).enumerate() {
        if world.read(pos) != Some(before) || (i == count && !intact(world, &written)) { break }
        let accepted = world.set(pos, after);
        if world.read(pos) != Some(after) { break }
        written.push((pos, before, after));
        if !accepted { break }
        if i == count && intact(world, &written) { return Some(()) }
    }
    for (pos, before, after) in written.into_iter().rev() {
        if world.read(pos) == Some(after) {
            world.set(pos, before);
            if world.read(pos) != Some(before) { world.restore_failed(pos); }
        }
    }
    None
}

