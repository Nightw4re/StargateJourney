//! Connection IDs use independent random values, without advancing a world's gameplay RNG.
use std::hash::{BuildHasher, RandomState};

pub(super) fn new_id() -> String {
    let random = RandomState::new();
    let bits = (u128::from(random.hash_one(0u8)) << 64) | u128::from(random.hash_one(1u8));
    let mut bytes = bits.to_be_bytes();
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    let hex = format!("{:032x}", u128::from_be_bytes(bytes));
    format!("{}-{}-{}-{}-{}", &hex[..8], &hex[8..12], &hex[12..16], &hex[16..20], &hex[20..])
}

pub(super) fn normalize(id: &str) -> Option<String> {
    let valid = id.len() == 36 && id.bytes().enumerate().all(|(i, byte)| {
        if matches!(i, 8 | 13 | 18 | 23) { byte == b'-' } else { byte.is_ascii_hexdigit() }
    });
    valid.then(|| id.to_ascii_lowercase())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn native_and_java_ids_use_the_same_canonical_spelling() {
        let id = new_id();
        assert_eq!(normalize(&id.to_uppercase()).as_deref(), Some(id.as_str()));
        assert_eq!(id.as_bytes()[14], b'4');
        assert!(b"89ab".contains(&id.as_bytes()[19]));
        assert_ne!(id, new_id());
        assert_eq!(normalize("12345678-1234-1234-1234-1234567890AB").as_deref(),
                   Some("12345678-1234-1234-1234-1234567890ab"));
        assert!(normalize("12345678-1234-1234-1234_1234567890AB").is_none());
    }
}
