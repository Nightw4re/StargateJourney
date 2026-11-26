//! Consume the reciprocal links and primary flag emitted by structure conversion.

use mod_api::{Compound, LevelRef, ServerHost, Tag};

use crate::milky_way::{self, Pos};

const GATE: &str = "sgjourney:generated_gate";
const DHD: &str = "sgjourney:generated_dhd";
const FACINGS: [&str; 4] = ["north", "east", "south", "west"];

fn marker<'a>(data: &'a Compound, key: &str) -> Option<&'a Compound> {
    match data.get(&key.into())? {
        Tag::Compound(marker) => Some(marker),
        _ => None,
    }
}

pub(crate) fn is_protected_dhd(data: &Compound) -> bool {
    marker(data, DHD).is_some_and(|value| matches!(value.get(&"protected".into()), Some(Tag::Byte(1))))
}

pub(crate) fn is_generated_dhd(data: &Compound) -> bool {
    marker(data, DHD).is_some_and(|value| matches!(value.get(&"structure".into()), Some(Tag::String(_))))
}

pub(crate) fn is_primary(data: &Compound) -> bool {
    marker(data, GATE).is_some_and(|tag| matches!(tag.get(&"primary".into()), Some(Tag::Byte(1))))
}

/// The marker's offset is expressed at the facing it was generated with.
/// A structure template can subsequently be placed with a different rotation.
fn linked_position(data: &Compound, offset: &str, current_facing: &str, pos: Pos) -> Option<Pos> {
    let Tag::String(source) = data.get(&"source_facing".into())? else { return None };
    let Tag::IntArray(offset) = data.get(&offset.into())? else { return None };
    let &[x, y, z] = offset.as_slice() else { return None };
    let turns = FACINGS.iter().position(|facing| *facing == current_facing)? as i32
        - FACINGS.iter().position(|facing| *facing == source.to_string_lossy())? as i32;
    let (x, z) = match turns.rem_euclid(4) {
        0 => (x, z),
        1 => (z.checked_neg()?, x),
        2 => (x.checked_neg()?, z.checked_neg()?),
        _ => (z, x.checked_neg()?),
    };
    Some([pos[0].checked_add(x)?, pos[1].checked_add(y)?, pos[2].checked_add(z)?])
}

pub(crate) fn panel_for_gate(host: &dyn ServerHost, level: LevelRef, base: Pos, data: &Compound) -> Option<Pos> {
    let marker = marker(data, GATE)?;
    let state = host.block_state_string(level.block_state(host, base)?)?;
    linked_position(marker, "dhd_offset", milky_way::property(&state, "facing")?, base)
}

pub(crate) fn linked_gate(host: &dyn ServerHost, level: LevelRef, dhd: Pos) -> Option<Pos> {
    let dhd_nbt = host.block_entity(level, dhd)?.data(host)?;
    let dhd_state = host.block_state_string(level.block_state(host, dhd)?)?;
    let base = linked_position(
        marker(&dhd_nbt, DHD)?, "gate_offset", milky_way::property(&dhd_state, "facing")?, dhd,
    )?;
    if !milky_way::complete(host, level, base) {
        return None;
    }
    let base_nbt = host.block_entity(level, base)?.data(host)?;
    let base_state = host.block_state_string(level.block_state(host, base)?)?;
    let linked_dhd = linked_position(
        marker(&base_nbt, GATE)?, "dhd_offset", milky_way::property(&base_state, "facing")?, base,
    )?;
    (linked_dhd == dhd).then_some(base)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_rotated_template_keeps_its_reciprocal_gate_offsets() {
        let gate = Compound::from([
            ("source_facing".into(), Tag::String("north".into())),
            ("dhd_offset".into(), Tag::IntArray(vec![0, -1, -8])),
        ]);
        let dhd = Compound::from([
            ("source_facing".into(), Tag::String("north".into())),
            ("gate_offset".into(), Tag::IntArray(vec![0, 1, 8])),
        ]);
        let base = [20, 71, 30];
        let console = linked_position(&gate, "dhd_offset", "west", base).unwrap();
        assert_eq!(console, [12, 70, 30]);
        assert_eq!(linked_position(&dhd, "gate_offset", "west", console), Some(base));
    }
}
