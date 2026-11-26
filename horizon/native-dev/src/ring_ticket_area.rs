//! Hold every chunk intersecting the upstream entity capture box until arrival.
use std::collections::BTreeSet;

pub(super) fn chunks([x,_,z]: [i32;3], bounds: [i32;6]) -> BTreeSet<[i32;2]> {
    let span = |base: i32, lo, hi| {
        base.saturating_add(lo).div_euclid(16)..=base.saturating_add(hi).div_euclid(16)
    };
    span(x,bounds[0],bounds[3]).flat_map(|cx|
        span(z,bounds[2],bounds[5]).map(move |cz| [cx,cz])
    ).collect()
}
