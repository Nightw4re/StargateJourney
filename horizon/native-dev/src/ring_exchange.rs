use std::collections::HashSet;
use std::hash::Hash;

/// Offer each root entity exactly one move from its pre-transport position.
/// A vehicle carries its passengers as a unit through the engine teleport call.
pub(super) fn visit<T: Copy + Eq + Hash, D: Copy>(
    first: Vec<(T,[f64;3])>, second: Vec<(T,[f64;3])>, forward: D, backward: D,
    mut teleport: impl FnMut(T,[f64;3],D) -> bool,
) -> usize {
    let mut attempted = HashSet::new();
    let mut refused = 0;
    for (group,target) in [(first,forward),(second,backward)] {
        for (entity,relative) in group {
            if attempted.insert(entity) && !teleport(entity,relative,target) { refused += 1; }
        }
    }
    refused
}
