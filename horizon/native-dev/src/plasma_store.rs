//! Persist the Rust flight state with the chunk that contains the projectile.
use mod_api::{AttachmentCodec, AttachmentError, AttachmentHolder, AttachmentQueries,
              AttachmentType, Compound, Holder, LevelRef, ServerHost, Tag};

use super::{Shot, next_trace_id};
use super::{PLASMA_SAVE_FIRED, PLASMA_SAVE_LEFT_OWNER, PLASMA_SAVE_MOTION, PLASMA_SAVE_OWNER,
            PLASMA_SAVE_POSITION, PLASMA_RESTORED_EXPLOSION, PLASMA_SAVE_MOTION_LIMIT,
            PLASMA_SAVE_HORIZONTAL_LIMIT, PLASMA_SAVE_VERTICAL_LIMIT};

static SHOTS: AttachmentType<Vec<Shot>> = AttachmentType {
    namespace: "sgjourney",
    name: "plasma_flight",
    default: Vec::new,
    copy_on_death: false,
    sync: false,
    codec: Some(AttachmentCodec { encode, decode }),
};

fn vector_tag(vector: [f64; 3]) -> Tag {
    Tag::List(vector.into_iter().map(|part| Tag::Double(part.to_bits())).collect())
}

fn vector(data: &Compound, key: &str) -> Option<[f64; 3]> {
    let Tag::List(parts) = data.get(&key.into())? else { return None };
    let [Tag::Double(x), Tag::Double(y), Tag::Double(z)] = parts.as_slice() else { return None };
    let values = [*x, *y, *z].map(f64::from_bits);
    values.iter().all(|part| part.is_finite()).then_some(values)
}

fn owner(data: &Compound) -> Option<u128> {
    let Tag::IntArray(parts) = data.get(&PLASMA_SAVE_OWNER.into())? else { return None };
    let parts: &[i32; 4] = parts.as_slice().try_into().ok()?;
    Some(parts.iter().fold(0, |id, &part| (id << 32) | u128::from(part as u32)))
}

fn encode(shots: &Vec<Shot>) -> Result<Compound, AttachmentError> {
    let entries = shots.iter().map(|shot| {
        let owner = [96, 64, 32, 0].map(|shift| (shot.owner >> shift) as i32).to_vec();
        let mut data = Compound::from([
            (PLASMA_SAVE_POSITION.into(), vector_tag(shot.position)),
            (PLASMA_SAVE_MOTION.into(), vector_tag(shot.velocity)),
            (PLASMA_SAVE_OWNER.into(), Tag::IntArray(owner)),
            (PLASMA_SAVE_FIRED.into(), Tag::Byte(i8::from(shot.has_been_shot))),
        ]);
        if shot.left_owner { data.insert(PLASMA_SAVE_LEFT_OWNER.into(), Tag::Byte(1)); }
        Tag::Compound(data)
    }).collect();
    // PlasmaProjectile does not serialize its explosionPower field.
    Ok(Compound::from([("shots".into(), Tag::List(entries))]))
}

fn decode(data: &Compound) -> Result<Vec<Shot>, AttachmentError> {
    let Some(Tag::List(entries)) = data.get(&"shots".into()) else { return Err(AttachmentError::Decode) };
    entries.iter().map(|entry| {
        let Tag::Compound(shot) = entry else { return Err(AttachmentError::Decode) };
        let flag = |key: &str| matches!(shot.get(&key.into()), Some(Tag::Byte(value)) if *value != 0);
        let mut position = vector(shot, PLASMA_SAVE_POSITION).ok_or(AttachmentError::Decode)?;
        for (part, cap) in position.iter_mut().zip([
            PLASMA_SAVE_HORIZONTAL_LIMIT, PLASMA_SAVE_VERTICAL_LIMIT, PLASMA_SAVE_HORIZONTAL_LIMIT,
        ]) {
            *part = part.clamp(-cap, cap);
        }
        let velocity = vector(shot, PLASMA_SAVE_MOTION).ok_or(AttachmentError::Decode)?
            .map(|part| if part.abs() > PLASMA_SAVE_MOTION_LIMIT { 0.0 } else { part });
        Ok(Shot {
            id: next_trace_id(),
            owner: owner(shot).ok_or(AttachmentError::Decode)?,
            has_been_shot: flag(PLASMA_SAVE_FIRED),
            left_owner: flag(PLASMA_SAVE_LEFT_OWNER),
            explosion: PLASMA_RESTORED_EXPLOSION,
            position,
            velocity,
        })
    }).collect()
}

pub(super) fn column([x, _, z]: [f64; 3]) -> [i32; 2] {
    [(x.floor() as i32).div_euclid(16), (z.floor() as i32).div_euclid(16)]
}

pub(super) fn put(host: &mut dyn ServerHost, shot: Shot) -> Result<(), AttachmentError> {
    let holder = Holder::Chunk(column(shot.position));
    let mut shots = SHOTS.get_existing(host.attachments(), holder)?.unwrap_or_default();
    shots.push(shot);
    SHOTS.set(host.attachments(), holder, shots)
}

pub(super) fn take(host: &mut dyn ServerHost, chunk: [i32; 2], id: u64) -> Result<Option<Shot>, AttachmentError> {
    let holder = Holder::Chunk(chunk);
    let Some(mut shots) = SHOTS.get_existing(host.attachments(), holder)? else { return Ok(None) };
    let Some(index) = shots.iter().position(|shot| shot.id == id) else { return Ok(None) };
    let shot = shots.remove(index);
    if shots.is_empty() {
        SHOTS.remove(host.attachments(), holder)?;
    } else {
        SHOTS.set(host.attachments(), holder, shots)?;
    }
    Ok(Some(shot))
}

pub(super) fn resident(host: &mut dyn ServerHost, level: LevelRef) -> Vec<([i32; 2], u64, [f64; 3])> {
    let Ok(snapshot) = host.query(&SHOTS) else { return Vec::new() };
    let chunks: Vec<_> = snapshot.iter().flatten().filter_map(|row| {
        let AttachmentHolder::Chunk(chunk) = row.holder else { return None };
        (chunk.level() == level).then(|| chunk.pos())
    }).collect();
    let mut shots = Vec::new();
    for chunk in chunks {
        // Queries decode unloaded save values into a read cache separate from the
        // canonical attachment. Take IDs from the same store that removes them.
        let Ok(Some(saved)) = SHOTS.get_existing(host.attachments(), Holder::Chunk(chunk)) else { continue };
        shots.extend(saved.into_iter().filter(|shot| column(shot.position) == chunk)
            .map(|shot| (chunk, shot.id, shot.position)));
    }
    shots.sort_unstable_by_key(|&(_, id, _)| id);
    shots
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn persisted_projectile_keeps_java_nbt_and_restores_the_constructor_explosion() {
        let original = Shot { id: 0, owner: 0xf234_abcd_deab_c123_fedb_cdef_3210_5678, has_been_shot: true,
            left_owner: false, explosion: 1.0, position: [-16.25, 32.0, -0.125],
            velocity: [1.0, -0.2, PLASMA_SAVE_MOTION_LIMIT + 1.0] };
        let nbt = encode(&vec![original.clone()]).unwrap();
        let [restored] = decode(&nbt).unwrap().try_into().ok().unwrap();
        assert_ne!(restored.id, original.id);
        assert_eq!(restored.owner, original.owner);
        assert_eq!(restored.position, original.position);
        assert_eq!(restored.velocity, [1.0, -0.2, 0.0]);
        assert!(restored.has_been_shot);
        assert!(!restored.left_owner);
        assert_eq!(restored.explosion, PLASMA_RESTORED_EXPLOSION);
        assert_eq!(column(restored.position), [-2, -1]);
    }
}
