//! The remote addresses the source platform directly, without pairing it to a controller.
use super::{distance_squared, state, source, Pos};
use mod_api::{LevelRef, ServerHost};
use crate::ring_remote::original;

pub(crate) fn nearest_source(host: &dyn ServerHost, level: LevelRef, center: Pos) -> Option<Pos> {
    let (bottom,height)=level.height(host)?;
    let top=bottom.checked_add(height)?;
    let mut nearest = None;
    let mut best = f64::INFINITY;
    for x in original::source_chunks(center[0]) {
        for z in original::source_chunks(center[2]) {
            // LocatorHelper checks whole chunks, including every Y, and ranks in three dimensions.
            let min = [x*16, bottom, z*16];
            let max = [x*16+16, top, z*16+16];
            for at in level.block_entities(host, min, max).unwrap_or_default() {
                let distance = distance_squared(center, at.pos);
                if distance < best && state(host, level, at.pos).is_some_and(|s|
                    source::RINGS.iter().any(|r| s.split('[').next() == Some(r.0))) {
                    best = distance;
                    nearest = Some(at.pos);
                }
            }
        }
    }
    nearest
}

pub(crate) fn busy(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> bool {
    state(host,level,pos).and_then(|s| super::property(&s,"activated").map(|v| v == "true")).unwrap_or(false)
}

pub(crate) fn nearest_target(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<super::identity::Id> {
    let from = super::endpoint(host, level, pos)?;
    super::discover_from(host, level, from, None).into_iter().find_map(|pos| super::id_at(level.dimension_id(),pos))
}

