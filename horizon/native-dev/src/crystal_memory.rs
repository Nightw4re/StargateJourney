//! Native item component adapter for the upstream memory crystal format.
use mod_api::{Compound, HostTransaction, LevelRef, ServerHost, Tag};

include!("crystal_memory_generated.rs");

pub fn entry_tags(value: Option<&Tag>) -> Option<&[Tag]> {
    let Some(value) = value else { return Some(&[]) };
    let Tag::Compound(data) = value else { return None };
    match data.get(&LIST.into()) {
        None => Some(&[]),
        Some(Tag::List(list)) => Some(list.as_slice()),
        _ => None,
    }
}

pub fn entries(value: Option<&Tag>) -> Option<Vec<Compound>> {
    entry_tags(value)?.iter().map(|tag| match tag {
        Tag::Compound(entry) => Some(entry.clone()),
        _ => None,
    }).collect()
}

pub fn count(value: Option<&Tag>) -> usize {
    entry_tags(value).map_or(0, <[Tag]>::len)
}

pub fn set_entries(old: Option<&Tag>, entries: Vec<Compound>) -> Option<Tag> {
    let mut data = match old {
        None => Compound::new(),
        Some(Tag::Compound(data)) => data.clone(),
        _ => return None,
    };
    data.insert(LIST.into(), Tag::List(entries.into_iter().map(Tag::Compound).collect()));
    Some(Tag::Compound(data))
}

pub fn rename(entry: &mut Compound, name: &str) {
    if name.is_empty() { entry.remove(&NAME.into()); }
    else { entry.insert(NAME.into(), Tag::String(name.into())); }
}

fn new_entry(name: &str, time: i64, kind: i32) -> Compound {
    let mut entry = Compound::from([(TIME.into(), Tag::Long(time)), (KIND.into(), Tag::Int(kind))]);
    rename(&mut entry, name);
    entry
}

pub fn record_history(
    host: &mut dyn ServerHost, level: LevelRef, pos: [i32;3], slots: std::ops::Range<u32>, mut entry: Compound,
) -> Result<(),()> {
    let entity = host.block_entity(level,pos).ok_or(())?;
    host.transaction(|host,tx| {
        for slot in slots {
            let Some(mut stack) = entity.item_slot(host,slot).map_err(|_|())? else {continue};
            let Some(cap) = crate::crystal_settings::memory_capacity(&stack.item().id(host), false) else {continue};
            let mut patch = stack.components().map(|p|p.as_nbt().clone()).unwrap_or_default();
            let previous = patch.get(&COMPONENT.into());
            let mut list = entries(previous).ok_or(())?;
            let displaced = push_with_overflow(&mut list,entry,cap);
            let value = set_entries(previous,list).ok_or(())?;
            patch.insert(COMPONENT.into(),value);
            stack.set_components(patch).map_err(|_|())?;
            if !matches!(entity.set_item_slot(host,tx,slot,Some(stack)),Ok(true)) {return Err(())}
            let Some(next) = displaced else {break};
            entry = next;
        }
        Ok(())
    })
}

pub fn transporter_result(time:i64, coords:bool, key:&str, data:Compound) -> Compound {
    let ty = if coords {TYPE_TRANSPORTER_COORDS_CONNECTION_RESULT} else {TYPE_TRANSPORTER_ID_CONNECTION_RESULT};
    let mut entry = new_entry("",time,ty);
    entry.insert(key.into(),Tag::Compound(data));
    entry
}

pub fn gate_result(time: i64, key: &str, feedback_key: &str, symbols: &[i32], ordinal: i32) -> Compound {
    let mut entry = new_entry("",time,TYPE_STARGATE_CONNECTION_RESULT);
    let result = Compound::from([(ADDRESS_KEY.into(),Tag::IntArray(symbols.to_vec())), (feedback_key.into(),Tag::Int(ordinal))]);
    entry.insert(key.into(),Tag::Compound(result));
    entry
}

pub fn coordinate(name: &str, time: i64, pos: [i32; 3]) -> Compound {
    let mut entry = new_entry(name, time, TYPE_COORDINATES);
    entry.insert(COORDS.into(), Tag::IntArray(pos.to_vec()));
    entry
}

pub fn transporter(name: &str, time: i64, id: &[i32]) -> Compound {
    let mut entry = new_entry(name, time, TYPE_TRANSPORTER_ID);
    entry.insert(TRANS_ID.into(), Tag::IntArray(id.to_vec()));
    entry
}

fn string(entry: &Compound, key: &str) -> String {
    match entry.get(&key.into()) {
        Some(Tag::String(s)) => s.to_string_lossy().to_string(),
        _ => String::new(),
    }
}

pub fn name(entry: &Compound) -> String { string(entry, NAME) }

pub fn timestamp(entry: &Compound) -> i64 {
    match entry.get(&TIME.into()) {
        Some(Tag::Long(t)) => *t,
        _ => 0,
    }
}

pub fn is_ring_target(entry: &Compound) -> bool {
    matches!(kind(entry), TYPE_TRANSPORTER_ID | TYPE_COORDINATES)
}

pub enum RingTarget<'a> {
    Id(&'a [i32]),
    Coordinates([i32; 3]),
    InvalidId,
    InvalidCoordinates,
    Other,
}

pub fn ring_target(entry: &Compound) -> RingTarget<'_> {
    match kind(entry) {
        TYPE_TRANSPORTER_ID => match entry.get(&TRANS_ID.into()) {
            Some(Tag::IntArray(id)) => RingTarget::Id(id),
            _ => RingTarget::InvalidId,
        },
        TYPE_COORDINATES => match entry.get(&COORDS.into()) {
            Some(Tag::IntArray(values)) => values.as_slice().try_into().map(RingTarget::Coordinates)
                .unwrap_or(RingTarget::InvalidCoordinates),
            _ => RingTarget::InvalidCoordinates,
        },
        _ => RingTarget::Other,
    }
}

fn kind(entry: &Compound) -> i32 {
    match entry.get(&KIND.into()) {
        Some(Tag::Int(i)) if usize::try_from(*i).ok().is_some_and(|index| index < LABELS.len()) => *i,
        _ => TYPE_UNKNOWN,
    }
}

pub fn kind_key(entry: &Compound) -> &'static str { LABELS[kind(entry) as usize] }

pub fn named_display(entry:&Compound)->String {
    let name=name(entry);
    let body=display(entry);
    if name.is_empty(){body}else{format!("[{name}] {body}")}
}

pub fn display(entry: &Compound) -> String {
    let kind = kind(entry);
    match kind {
        TYPE_TEXT => string(entry, TEXT_KEY),
        TYPE_COORDINATES => {
            let Some(Tag::IntArray(values)) = entry.get(&COORDS.into()) else { return String::new() };
            let [x,y,z] = values.as_slice() else { return String::new() };
            let [a,b,c,d] = COORD_FORMAT;
            format!("{a}{x}{b}{y}{c}{z}{d}")
        }
        TYPE_ADDRESS | TYPE_TRANSPORTER_ID => {
            let (key, sep) = if kind == TYPE_ADDRESS { (ADDRESS_KEY,ADDRESS_DIVIDER) } else { (TRANS_ID,TRANS_DIVIDER) };
            let mut result = sep.to_owned();
            if let Some(Tag::IntArray(values)) = entry.get(&key.into()) {
                for symbol in values { result.push_str(&symbol.to_string()); result.push_str(sep); }
            }
            result
        }
        TYPE_UNKNOWN => "UNKNOWN".to_string(),
        _ => result_class(kind).unwrap_or("").to_owned(),
    }
}
