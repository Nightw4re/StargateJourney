use crate::crystal_memory as memory;

#[derive(Clone, Debug, PartialEq)]
pub(crate) enum MemoryAction {
    Rename(usize, String), Delete(usize), Move(usize, usize),
    Paste { source_hand: bool, source: usize, target: Option<usize> },
    Coordinates(String), Transporter(String), Copy(usize), StopCopy,
}

pub(super) fn encode(token: i32, revision: i32, in_hand: bool, action: MemoryAction) -> Option<Vec<u8>> {
    let mut b = token.to_be_bytes().to_vec();
    b.extend([2, u8::from(in_hand)]);
    b.extend(revision.to_be_bytes());
    let index = |b: &mut Vec<u8>, n: usize| { b.extend(u32::try_from(n).ok()?.to_be_bytes()); Some(()) };
    match action {
        MemoryAction::Rename(i, value) => {
            b.push(0); if index(&mut b, i).is_none() { return None; } b.extend(value.as_bytes());
        }
        MemoryAction::Delete(i) => { b.push(1); if index(&mut b, i).is_none() { return None; } }
        MemoryAction::Move(i, j) => { b.push(2); if index(&mut b, i).and_then(|_|index(&mut b,j)).is_none() { return None; } }
        MemoryAction::Paste { source_hand, source, target } => {
            b.extend([3, u8::from(source_hand)]); if index(&mut b, source).is_none() { return None; }
            if let Some(i) = target { if index(&mut b, i).is_none() { return None; } }
        }
        MemoryAction::Copy(i) => { b.push(6); index(&mut b, i)?; }
        MemoryAction::StopCopy => b.push(7),
        MemoryAction::Coordinates(value) => { b.push(4); b.extend(value.as_bytes()); }
        MemoryAction::Transporter(value) => { b.push(5); b.extend(value.as_bytes()); }
    }
    Some(b)
}

#[derive(Debug)]
pub(crate) struct Request { pub(super) token: i32, pub(super) hand: bool, pub(super) revision: i32, pub(super) action: MemoryAction }

pub(crate) fn decode(bytes: &[u8]) -> Option<Request> {
    let flag = |x| match x { 0 => Some(false), 1 => Some(true), _ => None };
    let name = |b: &[u8], limit: usize| {
        if b.len() > limit * 4 { return None; }
        let s = std::str::from_utf8(b).ok()?;
        (s.encode_utf16().count() <= limit).then(|| s.to_owned())
    };
    let idx = |b: &[u8]| Some(u32::from_be_bytes(b.try_into().ok()?) as usize);
    let token = i32::from_be_bytes(bytes.get(..4)?.try_into().ok()?);
    if bytes.get(4) != Some(&2) { return None; }
    let hand = flag(*bytes.get(5)?)?;
    let revision = i32::from_be_bytes(bytes.get(6..10)?.try_into().ok()?);
    let (opcode, args) = bytes.get(10..)?.split_first()?;
    let action = match opcode {
        0 => MemoryAction::Rename(idx(args.get(..4)?)?, name(args.get(4..)?, memory::EDIT_NAME_LIMIT)?),
        1 => MemoryAction::Delete(idx(args)?),
        2 => MemoryAction::Move(idx(args.get(..4)?)?, idx(args.get(4..)?)?),
        3 if args.len() == 5 || args.len() == 9 => MemoryAction::Paste {
            source_hand: flag(args[0])?, source: idx(&args[1..5])?,
            target: if args.len() == 9 { Some(idx(&args[5..])?) } else { None },
        },
        4 => MemoryAction::Coordinates(name(args, memory::SAVE_NAME_LIMIT)?),
        5 => MemoryAction::Transporter(name(args, memory::SAVE_NAME_LIMIT)?),
        6 => MemoryAction::Copy(idx(args)?),
        7 if args.is_empty() => MemoryAction::StopCopy,
        _ => return None,
    };
    Some(Request {token,hand,revision,action})
}

