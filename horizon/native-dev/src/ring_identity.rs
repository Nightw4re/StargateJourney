//! Save-scoped equivalent of BlockEntityList's transporter ID index.
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write;
use std::sync::Mutex;
use mod_api::{Compound, ConfigFileError, ConfigPath, Identifier, LevelRef, RandomSource, ServerHost, Tag};
use super::{Pos, Rules, source};
use crate::address_generation_rules::AddressGenerationRules;

pub(crate) type Id = [i32; Rules::FULL_ID_LENGTH as usize];
#[derive(Clone,PartialEq,Eq)]
pub(super) struct Record {
    pub id: Id,
    pub networks: BTreeSet<i32>,
    pub restricted: bool,
    pub interdimensional: bool,
    pub scale_bits: Option<u64>,
}

#[derive(Default)]
struct Index {
    records: BTreeMap<String,BTreeMap<Pos,Record>>,
    ids: BTreeMap<Id,(String,Pos)>,
    dirty: bool,
}

static INDEX: Mutex<Option<Index>> = Mutex::new(None);
const FILE: &str = "transport-rings.tsv";
const FORMAT: &str = "sgjourney-transporters-v2";
const PREVIOUS: &str = "sgjourney-transporters-v1";

pub(super) fn parse_id(symbols: &[i32]) -> Option<Id> {
    let id: Id = symbols.try_into().ok()?;
    id.iter().all(|s| Rules::accepts_symbol(*s)).then_some(id)
}

impl Index {
    fn get(&self, dimension: &str, pos: Pos) -> Option<&Record> {
        self.records.get(dimension)?.get(&pos)
    }

    fn insert(&mut self, dimension: &str, pos: Pos, record: Record) {
        if self.get(dimension,pos) == Some(&record) { return }
        self.remove(dimension,pos);
        self.ids.insert(record.id,(dimension.to_owned(),pos));
        self.records.entry(dimension.to_owned()).or_default().insert(pos,record);
        self.dirty = true;
    }

    fn remove(&mut self, dimension: &str, pos: Pos) {
        if let Some(r) = self.records.get_mut(dimension).and_then(|map| map.remove(&pos)) {
            self.ids.remove(&r.id);
            self.dirty = true;
        }
    }

    fn encode(&self) -> String {
        let mut data = format!("{FORMAT}\n");
        for (dim,map) in &self.records {
            for (&[x,y,z],r) in map {
                let id = r.id.map(|n| n.to_string()).join(",");
                let networks = r.networks.iter().map(i32::to_string).collect::<Vec<_>>().join(",");
                writeln!(data,"{dim}\t{x}\t{y}\t{z}\t{id}\t{}\t{networks}\t{}\t{}",r.restricted as u8,r.interdimensional as u8,r.scale_bits.map(|bits| bits.to_string()).unwrap_or_default()).unwrap();
            }
        }
        data
    }

    fn decode(text: &str) -> Option<Index> {
        let mut index = Index::default();
        let mut lines = text.lines();
        let format = lines.next()?;
        if format != FORMAT && format != PREVIOUS { return None }
        for line in lines {
            let parts: Vec<_> = line.split('\t').collect();
            let (interdimensional,scale_bits) = match (format,parts.as_slice()) {
                (PREVIOUS,[..]) if parts.len() == 7 => (false,None),
                (FORMAT,[_,_,_,_,_,_,_,flag,scale]) => {
                    let enabled = match *flag { "1" => true, "0" => false, _ => return None };
                    let bits = if scale.is_empty() {None} else {Some(scale.parse::<u64>().ok()?)};
                    if bits.is_some_and(|b| !f64::from_bits(b).is_finite() || f64::from_bits(b) <= 0.) {return None}
                    (enabled,bits)
                }
                _ => return None,
            };
            let &[dim,x,y,z,id,restricted,networks] = &parts[..7] else {return None};
            if Identifier::parse(dim).ok()?.to_string()!=dim { return None }
            let pos = [x.parse().ok()?,y.parse().ok()?,z.parse().ok()?];
            let values = id.split(',').map(str::parse).collect::<Result<Vec<_>,_>>().ok()?;
            let id = parse_id(&values)?;
            let networks = networks.split(',').map(str::parse).collect::<Result<BTreeSet<i32>,_>>().ok()?;
            let restricted = match restricted { "1" => true, "0" => false, _ => return None };
            if index.get(dim,pos).is_some() || index.ids.contains_key(&id) {return None}
            index.insert(dim,pos,Record{id,networks,restricted,interdimensional,scale_bits});
        }
        index.dirty=false;
        Some(index)
    }
}

pub(crate) fn clear() { *INDEX.lock().unwrap() = None; }

pub(crate) fn load(host:&dyn ServerHost) {
    let path=ConfigPath::new(FILE).unwrap();
    let index = match host.world_data_files().read(&path) {
        Err(ConfigFileError::NotFound) => Some(Index::default()),
        Ok(bytes) => std::str::from_utf8(&bytes).ok().and_then(Index::decode),
        Err(_) => None,
    };
    if index.is_none() { eprintln!("[StargateJourney] Cannot read the saved transport ring index; preserving it."); }
    *INDEX.lock().unwrap()=index;
}

pub(crate) fn save(host:&dyn ServerHost) {
    let mut state=INDEX.lock().unwrap();
    let Some(index)=state.as_mut().filter(|i| i.dirty) else{return};
    let path=ConfigPath::new(FILE).unwrap();
    match host.world_data_files().write(&path,index.encode().as_bytes()) {
        Ok(()) => index.dirty=false,
        Err(e) => eprintln!("[StargateJourney] Cannot save the transport ring index: {e:?}"),
    }
}

pub(super) fn remember(host:&mut dyn ServerHost,level:LevelRef,pos:Pos) {
    let Some(entity)=host.block_entity(level,pos) else{return};
    let Some(data)=entity.data(host) else{return};
    let saved=match data.get(&source::ID_TAG.into()) {
        Some(Tag::IntArray(v))=>parse_id(v), _=>None,
    };
    let dim=level.dimension_id();
    let mut state=INDEX.lock().unwrap();
    let Some(index)=state.as_mut() else{return};
    let own = index.get(dim,pos).map(|r| r.id);
    // Unchanged devices need no extra slot/NBT reads between the periodic network refreshes.
    if saved.is_some() && saved == own && !level.game_time(host).is_some_and(|tick| tick.rem_euclid(20)==0) {return}
    let Some(endpoint)=super::endpoint(host,level,pos) else{return};
    let id = saved.filter(|id| Some(*id)==own || !index.ids.contains_key(id)).or_else(||{
        level.with_random(host,|random|{
            loop {
                let sampled=AddressGenerationRules::sample(0, Rules::FULL_ID_LENGTH.into(), i32::from(Rules::MAX_SYMBOL)+1, random.next_long(),false).ok()?;
                let id=parse_id(&sampled.borrow())?;
                if !index.ids.contains_key(&id) {return Some(id)}
            }
        }).flatten()
    });
    let Some(id)=id else{return};
    if Some(id)!=saved {
        let update=Compound::from([(source::ID_TAG.into(),Tag::IntArray(id.to_vec()))]);
        if !matches!(entity.merge_data(host,update),Ok(true)) {return}
    }
    index.insert(dim,pos,Record{id,networks:endpoint.networks,restricted:endpoint.restricted,interdimensional:endpoint.interdimensional,
        scale_bits:level.dimension_type(host).map(|ty| ty.coordinate_scale.to_bits())});
}

pub(super) fn reconcile(host:&dyn ServerHost,level:LevelRef) {
    if !level.game_time(host).is_some_and(|tick|tick.rem_euclid(20)==0) {return}
    let mut state=INDEX.lock().unwrap();
    let Some(index)=state.as_mut() else{return};
    let dim=level.dimension_id();
    let Some(rows)=index.records.get(dim) else{return};
    let removed:Vec<_>=rows.keys().copied().filter(|&pos| {
        level.is_loaded(host,pos) && super::state(host,level,pos)
            .is_some_and(|s| !source::RINGS.iter().any(|r|Some(r.0)==s.split('[').next()))
    }).collect();
    for pos in removed {index.remove(dim,pos)}
}

pub(crate) fn id_at(dimension:&str,pos:Pos)->Option<Id> {
    INDEX.lock().ok()?.as_ref()?.get(dimension,pos).map(|r|r.id)
}

pub(crate) fn by_id(id:&[i32])->Option<(String,Pos)> {
    INDEX.lock().ok()?.as_ref()?.ids.get(&parse_id(id)?).cloned()
}

pub(crate) fn debug_devices() -> Option<Vec<(String,Pos,Id)>> {
    let index = INDEX.lock().ok()?;
    Some(index.as_ref()?.records.iter().flat_map(|(dimension,rows)| rows.iter().map(move |(&pos,row)|
        (dimension.clone(),pos,row.id))).collect())
}

pub(crate) fn devices_in(dimension: &str) -> Vec<(Pos, Id)> {
    let state = INDEX.lock().unwrap();
    state.as_ref().and_then(|index| index.records.get(dimension))
        .into_iter().flatten().map(|(&pos, record)| (pos, record.id)).collect()
}

pub(super) fn records(dimension:&str)->BTreeMap<Pos,Record> {
    INDEX.lock().unwrap().as_ref().and_then(|s|s.records.get(dimension)).cloned().unwrap_or_default()
}



pub(super) fn region_records(region: &str, excluded: &str) -> Vec<(String,Pos,Record)> {
    let locked = INDEX.lock().unwrap();
    let Some(index) = locked.as_ref() else {return Vec::new()};
    index.records.iter().filter(|(dimension,_)| dimension.as_str() != excluded &&
        crate::universe::route_dimension(dimension).is_some_and(|r| r.id == region))
        .flat_map(|(dimension,rows)| rows.iter().map(move |(&pos,row)| (dimension.clone(),pos,row.clone()))).collect()
}
