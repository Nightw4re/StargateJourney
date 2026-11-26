//! Each click consumes the server revision the player actually saw.
use std::sync::atomic::{AtomicI32, Ordering};

static NEXT: AtomicI32 = AtomicI32::new(1);

pub(super) fn revision() -> i32 { NEXT.fetch_add(1,Ordering::Relaxed) }

pub(super) fn encode(revision: i32, index: u8) -> Vec<u8> {
    let mut packet = revision.to_be_bytes().to_vec();
    packet.push(index);
    packet
}

pub(super) fn decode(packet: &[u8]) -> Option<(i32,usize)> {
    let [a,b,c,d,index] = *packet else {return None};
    Some((i32::from_be_bytes([a,b,c,d]),usize::from(index)))
}

pub(super) fn consume<T: Copy>(current: &mut i32, packet: &[u8], buttons: &[Option<T>]) -> Option<(usize,T)> {
    let (revision_seen,index) = decode(packet)?;
    if revision_seen != *current {return None;}
    let action = (*buttons.get(index)?)?;
    *current = revision();
    Some((index,action))
}
