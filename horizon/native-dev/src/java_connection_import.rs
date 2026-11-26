//! Consume migrated Java SavedData only after its original block entities can authenticate every endpoint.
use super::*;
include!("java_connection_fields.rs");

#[path = "java_import_flags.rs"]
mod flags;
#[path = "java_import_cross_dimension.rs"]
mod cross_dimension;
#[path = "java_opening_import.rs"]
mod opening;
pub(in crate::dhd) use opening::received_address;

#[derive(Clone)]
pub(super) struct Imported {
    uuid:String, price:power::Price, source:Address, receivers:Vec<Address>, used:bool,
    connection:i64, open:i64, idle:i64, kawoosh:bool,
    opening_delays: BTreeMap<String, i64>,
}

impl Imported {
    fn parse(row:&str)->Option<Self>{
        let [key,kind,source,receivers,used,connection,open,idle,kawoosh]:[&str;9]=row.split('\t').collect::<Vec<_>>().try_into().ok()?;
        let &(_,code)=PRICE_TYPES.iter().find(|&&(saved,_)|saved==kind)?;
        let targets=receivers.split(';').map(nine).collect::<Option<Vec<_>>>()?;
        let record=Self{uuid:connection_identity::normalize(key)?,price:power::Price::for_connection(code),source:nine(source)?,receivers:targets,
            used:used.parse().ok()?,connection:connection.parse::<i32>().ok()?.into(),
            open:open.parse::<i32>().ok()?.into(),idle:idle.parse::<i32>().ok()?.into(),kawoosh:kawoosh.parse().ok()?,
            opening_delays:BTreeMap::new()};
        let mut seen=BTreeSet::from([record.source.to_string()]);
        (!record.receivers.is_empty() && record.receivers.iter().all(|gate|seen.insert(gate.to_string())) && record.open>=0 && record.connection>=record.open && record.idle>=0).then_some(record)
    }

    fn original_symbols<'a>(&self, nbt: &'a Compound, index: usize) -> Option<&'a [i32]> {
        if dial_animation::has_native_record(nbt) { return None; }
        java_symbols(&self.uuid, nbt, index)
    }

    fn registry_endpoints(&self, mut find: impl FnMut(&Address) -> Option<GateLocation>) -> Option<Vec<GateLocation>> {
        let mut seen = BTreeSet::new();
        std::iter::once(&self.source).chain(&self.receivers).map(|address| {
            let gate = find(address)?;
            seen.insert((gate.dimension.clone(), gate.pos)).then_some(gate)
        }).collect()
    }

    fn registered_link(
        &self, endpoints: Vec<GateLocation>, addresses: &[Address], now: i64, controller: Option<Pos>,
        animation: &DialAnimation,
    ) -> Connection {
        Connection {
            uuid: Some(self.uuid.clone()),
            endpoints, symbols: [digits(&addresses[0]), digits(&self.source)],
            java_received: addresses.iter().enumerate().skip(1)
                .map(|(i, address)| (i, digits(address))).collect(),
            java_preparing: None, receiver_addresses: self.receivers.clone(),
            started_at: animation.started_at(), ready_at: animation.ready_at(),
            handheld: (!self.kawoosh).then_some(false),
            pending_receivers: Default::default(), held_by: None, controller, originator: None,
            last_traveler: self.used.then_some(now.saturating_sub(self.idle)), price: self.price,
            remote_draw: None,
        }
    }
}

fn java_symbols<'a>(uuid: &str, nbt: &'a Compound, i: usize) -> Option<&'a [i32]> {
    if !matches!(nbt.get(&CONNECTION_ID.into()), Some(Tag::String(id)) if id.to_string_lossy().eq_ignore_ascii_case(uuid)) {
        return None;
    }
    let required = if i == 0 { OUTGOING } else { INCOMING };
    if !matches!(nbt.get(&CONNECTION_STATE.into()), Some(Tag::Byte(state)) if *state == required) {
        return None;
    }
    match nbt.get(&ADDRESS.into()) {
        Some(Tag::IntArray(raw)) => Some(raw.as_slice()),
        _ => None,
    }
}

impl Imported {
    fn animations(&self,now:i64,addresses:&[Address])->Option<Vec<DialAnimation>>{
        if addresses.len() != self.receivers.len() + 1 {
            return None;
        }
        let started=now.checked_sub(self.connection)?;
        let ready=now.checked_sub(java_visible_open_time(self.kawoosh, self.open, self.connection))?;
        // Use the actual persisted interval between opening and elapsed connection, not a new opening attempt.
        Some(addresses.iter().enumerate().map(|(index,address)| {
            DialAnimation::new(started,address.symbols(),index==0)
                .with_handheld((!self.kawoosh).then_some(false)).already_open(ready)
        }).collect())
    }


}

pub(super) fn load(host:&dyn ServerHost)->Vec<Imported>{
    let path=ConfigPath::new("java-connections.tsv").unwrap();
    let Ok(data)=host.world_data_files().read(&path)else{return Vec::new()};
    let Ok(text)=std::str::from_utf8(&data)else{return Vec::new()};
    let mut lines=text.lines();
    if lines.next()!=Some(IMPORT_FORMAT){return Vec::new()}
    let mut rows = BTreeMap::new();
    let mut timing = BTreeMap::new();
    let mut repeated = BTreeSet::new();
    let mut deferred = 0;
    for line in lines {
        if let Some(timing_row) = line.strip_prefix("opening-delay\t") {
            let Some((gate, ticks)) = timing_row.split_once('\t') else { return Vec::new() };
            let Some(ticks) = ticks.parse::<i64>().ok().filter(|delay| *delay > 0 && *delay <= i64::from(i32::MAX)) else { return Vec::new() };
            if mod_api::Identifier::parse(gate).is_err() || timing.insert(gate.to_owned(), ticks).is_some() {
                eprintln!("[StargateJourney] Invalid original opening timing in java-connections.tsv.");
                return Vec::new();
            }
            continue;
        }
        let Some(row) = Imported::parse(line) else { deferred += 1; continue };
        let key = row.uuid.clone();
        if rows.insert(key.clone(),row).is_some() { repeated.insert(key); }
    }
    for duplicate in repeated { rows.remove(&duplicate); deferred += 1; }
    if deferred>0 {
        eprintln!("[StargateJourney] {deferred} Java connection records have unsupported topology, phase, or data in java-connections.tsv.");
    }
    rows.into_values().map(|mut row| { row.opening_delays = timing.clone(); row }).collect()
}

pub(super) fn advance(owner: &Dialling, host: &mut dyn ServerHost, level: LevelRef) {
    cross_dimension::advance(owner, host, level);
}

pub(super) fn tick(owner:&Dialling,host:&mut dyn ServerHost,level:LevelRef,now:i64){
    let rows={
        let Ok(state)=owner.connections.0.lock()else{return};
        if !state.recovery.writable{return}
        state.recovery.imports.iter().filter(|r|!state.recovery.done.contains(&r.uuid)).cloned().collect::<Vec<_>>()
    };
    for row in rows {
        cross_dimension::prepare(&row, owner, host, level, now);
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    const ID:&str="12345678-1234-1234-1234-1234567890ab";
    const ROW:&str="12345678-1234-1234-1234-1234567890ab\tSYSTEM_WIDE\t-1-2-3-4-5-6-7-8-0-\t-8-7-6-5-4-3-2-1-0-\ttrue\t180\t40\t20\ttrue";
    #[test]
    fn java_live_pair_requires_original_uuid_direction_and_encoded_symbols(){
        let record=Imported::parse(ROW).unwrap();
        let mut nbt=Compound::from([(CONNECTION_STATE.into(),Tag::Byte(INCOMING)),(CONNECTION_ID.into(),Tag::String(ID.into())),
            (ADDRESS.into(),Tag::IntArray(vec![1,2,3,4,5,6,0]))]);
        assert!(record.original_symbols(&nbt,0).is_none());
        assert!(record.original_symbols(&nbt,1).is_some());
        let mut closed=nbt.clone();closed.extend(dial_animation::disconnect_tag(None,false));
        assert!(record.original_symbols(&closed,1).is_none());
        nbt.insert(CONNECTION_ID.into(),Tag::String("other".into()));
        assert!(record.original_symbols(&nbt,1).is_none());
        assert!(Imported::parse(&ROW.replace("\ttrue\t180","\ttrue\t0")).is_none());
        let forwarded=Imported::parse(&ROW.replace("-8-7-6-5-4-3-2-1-0-","-8-7-6-5-4-3-2-1-0-;-2-1-3-4-5-6-7-8-0-")).unwrap();
        assert_eq!(forwarded.receivers.iter().map(ToString::to_string).collect::<Vec<_>>(),
                   ["-8-7-6-5-4-3-2-1-0-","-2-1-3-4-5-6-7-8-0-"]);
    }
    #[test]
    fn consumed_uuid_is_saved_even_after_the_last_connection_has_closed(){
        let (_,done)=super::super::decode(&format!("{HEADER}\nimported\t{ID}\n")).unwrap();
        assert!(done.contains(ID));
        assert!(super::super::decode(&format!("{V1}\n")).is_some());
        assert!(super::super::decode(&format!("{HEADER}\nimported\tbroken\n")).is_none());
    }

    #[test]
    fn original_receiver_order_selects_their_individual_locations_and_animations() {
        let group = Imported::parse(&ROW.replace(
            "-8-7-6-5-4-3-2-1-0-",
            "-8-7-6-5-4-3-2-1-0-;-2-1-3-4-5-6-7-8-0-",
        )).unwrap();
        let registered = |address: &Address| {
            let x = if address == &group.source { 9 } else if address == &group.receivers[0] { 6 } else { 1 };
            Some(GateLocation { dimension: "minecraft:overworld".into(), pos: [x, 64, 0] })
        };
        let endpoints = group.registry_endpoints(registered).unwrap();
        assert_eq!(endpoints.iter().map(|gate| gate.pos[0]).collect::<Vec<_>>(), [9, 6, 1]);
        assert!(group.registry_endpoints(|_| registered(&group.source)).is_none());
        assert!(group.registry_endpoints(|address| if address == &group.receivers[0] { None } else { registered(address) }).is_none());

        let addresses = [group.source.clone(), group.receivers[1].clone(), group.receivers[0].clone()];
        let animations = group.animations(1000, &addresses).unwrap();
        assert_eq!(animations.len(), 3);
        assert!(animations[0].outgoing());
        for (animation, address) in animations[1..].iter().zip(&addresses[1..]) {
            assert!(!animation.outgoing());
            assert_eq!(animation.symbols(), address.symbols());
            assert_eq!(animation.ready_at(), 960);
        }
    }

    #[test]
    fn auxiliary_received_record_round_trips_without_altering_original_pair_fields(){
        let native="minecraft:overworld\t4,64,0\t-1-2-3-4-5-6-7-8-0-\tminecraft:overworld\t8,64,0\t-8-7-6-5-4-3-2-1-0-\t-6-5-4-3-2-1-0-\t15\t75\t\tfalse\t\t\t\t1,2,3\t";
        let auxiliary="received\t-1-2-3-4-5-6-7-8-0-\t-8-7-6-5-4-3-2-1-0-\t-1-2-3-4-5-6-0-";
        let (rows,_)=super::super::decode(&format!("{HEADER}\n{auxiliary}\n{native}\n")).unwrap();
        assert_eq!(super::super::encode_row(&rows[0]).as_deref(),Some(native));
        assert_eq!(rows[0].encoded(1),[1,2,3,4,5,6,0]);
        assert!(super::super::decode(&format!("{HEADER}\n{auxiliary}\n")).is_none());
    }

    #[test]
    fn java_open_pair_preserves_distinct_ages_and_never_restarts_its_opening(){
        let record=Imported::parse(ROW).unwrap();
        let pair=[record.receivers[0].clone(),record.source.clone()];
        let animations=record.animations(1000,&pair).unwrap();
        assert_eq!(animations[0].started_at(),820);assert_eq!(animations[0].ready_at(),960);
        assert!(animations[0].outgoing());assert!(!animations[1].outgoing());
        assert_eq!(animations[1].symbols(),record.source.symbols());
        let mut quiet=record;
        quiet.kawoosh=false;
        let saved=quiet.animations(200,&pair).unwrap().into_iter().map(|a|a.to_nbt()).collect::<Vec<_>>();
        let a=DialAnimation::from_nbt(&saved[0]).unwrap();
        assert!(!a.shows_kawoosh());assert_eq!(a.ready_at(),20);
        assert_eq!(a.audio_frame(200).spin,None);
    }
}

