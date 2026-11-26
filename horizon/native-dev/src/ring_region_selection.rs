use std::collections::BTreeSet;

/// LocatorHelper sorts the eligible stream before its per-dimension selection.
pub(super) fn nearest<T>(mut candidates: Vec<(f64,String,T)>) -> Vec<T> {
    candidates.sort_by(|left,right|left.0.total_cmp(&right.0));
    let mut dimensions = BTreeSet::new();
    candidates.into_iter().filter_map(|(_,dimension,target)|dimensions.insert(dimension).then_some(target)).collect()
}
