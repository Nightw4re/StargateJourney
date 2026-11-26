//! World-save adapter for live native gate pairs. Ticket IDs belong to a server epoch.
use super::*;
use mod_api::{ConfigFileError,ConfigPath};
use std::collections::BTreeSet;

#[path="java_connection_import.rs"] mod java_import;
pub(super) use java_import::received_address;
#[path="forwarding_archive.rs"] mod forwarding_archive;

const FILE: &str = "active-stargates.tsv";
const HEADER: &str = "sgjourney-active-stargates-v3";
const V2: &str = "sgjourney-active-stargates-v2";
const V1: &str = "sgjourney-active-stargates-v1";

#[derive(Default)]
pub(super) struct Recovery {
    pending: Vec<Connection>,
    writable: bool,
    saved: Option<String>,
    imports:Vec<java_import::Imported>,
    done:BTreeSet<String>,
}

impl Recovery {
    pub(super) fn reserves(&self, dimension: &str, pos: Pos) -> bool {
        self.pending.iter().any(|link|link.endpoint(dimension,pos).is_some())
    }
}

fn pos_text(pos: Pos) -> String { format!("{},{},{}",pos[0],pos[1],pos[2]) }
fn parse_pos(s: &str) -> Option<Pos> {
    let mut coords = s.split(',');
    let pos = [coords.next()?.parse().ok()?,coords.next()?.parse().ok()?,coords.next()?.parse().ok()?];
    coords.next().is_none().then_some(pos)
}
fn opt<T:ToString>(value: Option<T>) -> String { value.map_or_else(String::new,|x|x.to_string()) }
fn parse_opt<T:std::str::FromStr>(s: &str) -> Option<Option<T>> {
    if s.is_empty() {Some(None)} else {Some(Some(s.parse().ok()?))}
}
fn nine(s:&str) -> Option<Address> { Address::parse(s).ok().filter(|a|a.kind()==AddressKind::NineChevron&&a.can_be_dialed()) }
fn digits(a:&Address) -> Vec<i32> { a.symbols().iter().copied().map(i32::from).collect() }

fn encode_row(link:&Connection) -> Option<String> {
    Some([
        link.endpoints[0].dimension.clone(),pos_text(link.endpoints[0].pos),Address::from_symbols(&link.symbols[1]).ok()?.to_string(),
        link.endpoints[1].dimension.clone(),pos_text(link.endpoints[1].pos),link.receiver_addresses[0].to_string(),
        Address::from_symbols(&link.symbols[0]).ok()?.to_string(),link.started_at.to_string(),link.ready_at.to_string(),
        opt(link.handheld),link.pending_receivers.contains(&1).to_string(),link.controller.map_or_else(String::new,pos_text),
        opt(link.originator),opt(link.last_traveler),link.price.save_text(),link.remote_draw.map_or_else(String::new,|r|r.save_text()),
    ].join("\t"))
}

fn decode_row(row:&str) -> Option<Connection> {
    let f: [&str;16] = row.split('\t').collect::<Vec<_>>().try_into().ok()?;
    let id=|s:&str| { mod_api::Identifier::parse(s).ok().map(|_|s.to_owned()) };
    let dimensions = [id(f[0])?,id(f[3])?];
    let ends = [parse_pos(f[1])?,parse_pos(f[4])?];
    let source=nine(f[2])?;
    let target_address=nine(f[5])?;
    let dialed=Address::parse(f[6]).ok().filter(|a|a.can_be_dialed())?;
    let started_at=f[7].parse::<i64>().ok()?;
    let ready_at=f[8].parse().ok()?;
    if ready_at < started_at || source == target_address ||
       (dimensions[0] == dimensions[1] && ends[0] == ends[1]) {return None}
    let endpoints = dimensions.into_iter().zip(ends).map(|(dimension, pos)| GateLocation { dimension, pos }).collect();
    Some(Connection{uuid:None, endpoints, java_preparing:None, java_received:BTreeMap::new(), symbols:[digits(&dialed),digits(&source)], receiver_addresses: vec![target_address],
        started_at, ready_at, handheld:parse_opt(f[9])?, pending_receivers:f[10].parse::<bool>().ok()?.then_some(1).into_iter().collect(),
        controller:if f[11].is_empty(){None}else{Some(parse_pos(f[11])?)},
        originator:parse_opt(f[12])?,last_traveler:parse_opt(f[13])?,
        price:power::Price::from_saved(f[14])?,
        remote_draw:if f[15].is_empty(){None}else{Some(power::RemoteDraw::from_saved(f[15])?)},
        held_by:None})
}

fn attach_extras(links: &mut [Connection], extras: &mut [forwarding_archive::Row<'_>]) -> Option<()> {
    extras.sort_unstable_by(|a,b| (a.sender,a.started_at,a.index).cmp(&(b.sender,b.started_at,b.index)));
    for row in extras {
        let sender = nine(row.sender)?;
        let address = nine(row.address)?;
        if address == sender {
            return None;
        }
        mod_api::Identifier::parse(row.dimension).ok()?;
        let pos = parse_pos(row.pos)?;
        let link = links.iter_mut().find(|link| link.started_at == row.started_at
            && link.symbols[1].iter().copied().eq(sender.symbols().iter().copied().map(i32::from)))?;
        if row.index != link.endpoints.len() || link.receiver_addresses.contains(&address) {
            return None;
        }
        link.endpoints.push(GateLocation { dimension: row.dimension.into(), pos });
        link.receiver_addresses.push(address);
        if row.pending {
            link.pending_receivers.insert(row.index);
        }
    }
    Some(())
}

fn encode_extras(link: &Connection, rows: &mut Vec<String>) -> Option<()> {
    let sender = Address::from_symbols(&link.symbols[1]).ok()?.to_string();
    if link.receiver_addresses.is_empty() || link.endpoints.len() != link.receiver_addresses.len().checked_add(1)? {
        return None;
    }
    for index in 2..link.endpoints.len() {
        let endpoint = &link.endpoints[index];
        rows.push(forwarding_archive::Row {
            sender: &sender, started_at: link.started_at, index, dimension: &endpoint.dimension,
            pos: &pos_text(endpoint.pos), address: &link.receiver_addresses[index-1].to_string(),
            pending: link.pending_receivers.contains(&index),
        }.encode());
    }
    Some(())
}

fn encode_preparation(link: &Connection) -> Option<Option<String>> {
    let Some(preparation) = &link.java_preparing else { return Some(None); };
    let source = Address::from_symbols(&link.symbols[1]).ok()?.to_string();
    let marker = java_progress::Marker {
        source: &source, started: link.started_at, uuid: &preparation.uuid,
        phase: preparation.phase, connected_before: preparation.connected_before.clone(),
        opening: preparation.opening.clone(),
    };
    Some(Some(marker.encode()))
}

fn decode(text:&str)->Option<(Vec<Connection>,BTreeSet<String>)>{
    let mut rows=text.lines();
    let header = rows.next()?;
    let extended = match header {
        HEADER | V2 => true,
        V1 => false,
        _ => return None,
    };
    let mut extras = Vec::new();
    let mut preparations = BTreeMap::new();
    let mut links=Vec::new();
    let mut done=BTreeSet::new();
    let mut received=BTreeMap::new();
    let mut ids = BTreeMap::new();
    for row in rows{
        if header == HEADER && let Some(identity) = row.strip_prefix("connection-id\t") {
            let mut fields = identity.split('\t');
            let sender = nine(fields.next()?)?.to_string();
            let start = fields.next()?.parse::<i64>().ok()?;
            let id = connection_identity::normalize(fields.next()?)?;
            if fields.next().is_some() || ids.insert((sender, start), id).is_some() { return None; }
            continue;
        }
        if extended && row.starts_with("java-preparing\t") {
            let marker = java_progress::Marker::parse(row)?;
            let key = (nine(marker.source)?.to_string(), marker.started);
            let preparation = java_progress::Preparation {
                uuid: connection_identity::normalize(marker.uuid)?, phase: marker.phase,
                connected_before: marker.connected_before, opening: marker.opening,
            };
            if preparations.insert(key, preparation).is_some() { return None; }
            continue;
        }
        if extended && row.starts_with("receiver\t") {
            extras.push(forwarding_archive::Row::parse(row)?);
            continue;
        }
        if let Some(uuid)=row.strip_prefix("imported\t"){done.insert(connection_identity::normalize(uuid)?);continue}
        if let Some(extra)=row.strip_prefix("received\t"){
            let [sender,receiver,code]:[&str;3]=extra.split('\t').collect::<Vec<_>>().try_into().ok()?;
            let key=(nine(sender)?.to_string(),nine(receiver)?.to_string());
            let code=Address::parse(code).ok().filter(|code|code.can_be_dialed())?;
            if received.insert(key,digits(&code)).is_some(){return None}
            continue
        }
        let link=decode_row(row)?;
        links.push(link);
    }
    attach_extras(&mut links, &mut extras)?;
    let mut locations = BTreeSet::new();
    let mut addresses = BTreeSet::new();
    let mut prepared_uuids = BTreeSet::new();
    let mut active_ids = BTreeSet::new();
    for link in &mut links {
        if link.endpoints.iter().any(|end| !locations.insert((end.dimension.clone(),end.pos))) {
            return None;
        }
        if link.remote_draw.is_some_and(|draw| draw.receiver() >= link.endpoints.len()) {
            return None;
        }
        let sender=Address::from_symbols(&link.symbols[1]).ok()?;
        if !addresses.insert(sender.to_string()) || link.receiver_addresses.iter().any(|address|
            !addresses.insert(address.to_string())
        ) {
            return None;
        }
        let sender = sender.to_string();
        let anchor = (sender.clone(), link.started_at);
        link.uuid = ids.remove(&anchor);
        for (index, receiver) in link.receiver_addresses.iter().enumerate() {
            if let Some(code) = received.remove(&(sender.clone(), receiver.to_string())) {
                link.java_received.insert(index + 1, code);
            }
        }
        if let Some(preparing) = preparations.remove(&anchor) {
            if preparing.connected_before.len() != link.endpoints.len()
                || link.java_received.len() != link.receiver_addresses.len()
                || done.contains(&preparing.uuid) || !prepared_uuids.insert(preparing.uuid.clone())
                || link.uuid.as_ref().is_some_and(|id| *id != preparing.uuid)
            {
                return None;
            }
            link.uuid = Some(preparing.uuid.clone());
            link.java_preparing = Some(preparing);
        }
        if link.uuid.as_ref().is_some_and(|id| !active_ids.insert(id.clone())) { return None; }
        if link.started_at < 0 && link.java_received.is_empty() { return None; }
    }
    (received.is_empty() && preparations.is_empty() && ids.is_empty()).then_some((links,done))
}

impl Connections {
    pub(crate) fn load_active(&self,host:&dyn ServerHost,registry:&GateRegistry){
        let path=ConfigPath::new(FILE).expect("static filename");
        let loaded=match host.world_data_files().read(&path) {
            Ok(bytes)=>std::str::from_utf8(&bytes).ok().and_then(|t|Some((decode(t)?,Some(t.to_owned())))),
            Err(ConfigFileError::NotFound)=>Some(((Vec::new(),BTreeSet::new()),None)),
            Err(_)=>None,
        };
        let Ok(mut state)=self.0.lock()else{return};
        if let Some(((mut pending,done),saved))=loaded{
            pending.retain(|link| link.java_preparing.is_some() || indexed(registry,link)!=Some(false));
            state.recovery=Recovery{pending,saved,writable:true,imports:java_import::load(host),done};
        }
        else{eprintln!("[StargateJourney] Could not read {FILE}. Existing save preserved.");}
    }

    pub(crate) fn save_active(&self, host: &dyn ServerHost) {
        if let Ok(mut state) = self.0.lock() {
            let _ = persist_state(host, &mut state);
        }
    }
}

fn encode_state(state: &ConnectionState) -> Option<String> {
    let mut rows = Vec::new();
    for link in state.active.iter().chain(&state.recovery.pending) {
        encode_extras(link, &mut rows)?;
        rows.push(encode_row(link)?);
        if let Some(id) = &link.uuid {
            let source = Address::from_symbols(&link.symbols[1]).ok()?;
            rows.push(format!("connection-id\t{source}\t{}\t{id}", link.started_at));
        }
        if let Some(row) = encode_preparation(link)? {
            rows.push(row);
        }
        for (&index, received) in &link.java_received {
            let sender = Address::from_symbols(&link.symbols[1]).ok()?;
            let encoded = Address::from_symbols(received).ok()?;
            let receiver = index.checked_sub(1).and_then(|i| link.receiver_addresses.get(i))?;
            rows.push(format!("received\t{sender}\t{receiver}\t{encoded}"));
        }
    }
    rows.extend(state.recovery.done.iter().map(|id| format!("imported\t{id}")));
    rows.sort();
    rows.insert(0, HEADER.into());
    Some(rows.join("\n") + "\n")
}

fn persist_state(host: &dyn ServerHost, state: &mut ConnectionState) -> bool {
    if !state.recovery.writable { return false; }
    let Some(text) = encode_state(state) else { return false; };
    if state.recovery.saved.as_ref() == Some(&text) { return true; }
    let path = ConfigPath::new(FILE).expect("static filename");
    match host.world_data_files().write(&path, text.as_bytes()) {
        Ok(()) => {
            state.recovery.saved = Some(text);
            true
        }
        Err(error) => {
            eprintln!("[StargateJourney] Could not save {FILE}: {error:?}");
            false
        }
    }
}



enum Resume { Wait, Invalid, Ready }

fn token_matches(animation: Option<DialAnimation>, link: &Connection, index: usize) -> bool {
    animation.is_some_and(|a| a.started_at() == link.started_at && a.outgoing() == (index == 0)
        && a.symbols().iter().copied().map(i32::from)
            .eq(link.animation_symbols(index).iter().copied()))
}

fn indexed(registry:&GateRegistry,link:&Connection)->Option<bool> {
    let Ok(source)=Address::from_symbols(&link.symbols[1]) else{return Some(false)};
    for (i,address) in std::iter::once(&source).chain(&link.receiver_addresses).enumerate(){
        if let Some(gate)=registry.by_address(address){
            if gate.dimension!=link.endpoints[i].dimension || gate.pos!=link.endpoints[i].pos{return Some(false)}
        }else{
            // None from list indicates the actual index could not be read. Preserve the record.
            registry.list(&link.endpoints[i].dimension)?;
            return Some(false)
        }
    }
    Some(true)
}

fn verify(host:&dyn ServerHost, registry:&GateRegistry, link:&Connection,index:usize,level:LevelRef) -> Resume {
    let pos=link.endpoints[index].pos;
    let address=if index!=0{link.receiver_addresses[index-1].clone()}else{
        let Ok(value)=Address::from_symbols(&link.symbols[1])else{return Resume::Invalid};
        value
    };
    if !registry.by_address(&address).is_some_and(|r|r.dimension==level.dimension_id()&&r.pos==pos){
        return Resume::Invalid;
    }
    match milky_way::integrity(host,level,pos){
        Some(true)=>{},
        Some(false)=>return Resume::Invalid,
        None=>return Resume::Wait,
    }
    let Some(nbt)=host.block_entity(level,pos).and_then(|be|be.data(host))else{return Resume::Wait};
    if !gate_registry::has_address(host,level,pos,&address){return Resume::Invalid}
    let connected=milky_way::connected(host,level,pos);
    if index!=0 && link.pending_receivers.contains(&index) && !connected{return Resume::Ready}
    if connected && token_matches(DialAnimation::from_nbt(&nbt),link,index){Resume::Ready}else{Resume::Invalid}
}

fn resume(host:&mut dyn ServerHost,registry:&GateRegistry,level:LevelRef,link:&mut Connection)->Resume{
    match indexed(registry,link){Some(true)=>{},Some(false)=>return Resume::Invalid,None=>return Resume::Wait}
    if link.held_by.is_none(){
        if host.level(&link.endpoints[1].dimension).is_none() && !link.originator.is_some_and(|id|host.player(id).is_some()){
            return Resume::Wait
        }
        match gate_loading::hold_route(host,link.originator,level,link.endpoints[0].pos,&link.endpoints[1].dimension,link.endpoints[1].pos){
            Ok(lease)=>link.held_by=Some(lease),
            Err(_)=>return Resume::Wait,
        }
    }
    let Some(lease) = link.held_by else { return Resume::Wait };
    let mut pending = link.pending_receivers.clone();
    for (index, end) in link.endpoints.iter().enumerate() {
        let Some(world) = host.level(&end.dimension) else {
            if index != 0 {
                gate_loading::request_receiver_level(host, lease, level, &end.dimension, end.pos);
            }
            return Resume::Wait;
        };
        if index != 0 && !gate_loading::hold_ready_target(host, lease, world, end.pos) {
            return Resume::Wait;
        }
        match verify(host, registry, link, index, world) {
            Resume::Wait => return Resume::Wait,
            Resume::Invalid => return Resume::Invalid,
            Resume::Ready => {}
        }
        // A save can occur immediately after a receiver's local activation.
        if pending.contains(&index) && milky_way::connected(host, world, end.pos) {
            pending.remove(&index);
        }
    }
    link.pending_receivers = pending;
    Resume::Ready
}

impl Dialling {
    pub(super) fn revive(&self,host:&mut dyn ServerHost,level:LevelRef,now:i64){
        // Runtime leases are deliberately reacquired outside the connection mutex.
        java_import::advance(self, host, level);
        if now.rem_euclid(20)!=0{return}
        java_import::tick(self,host,level,now);
        let links={
            let Ok(state)=self.connections.0.lock()else{return};
            state.recovery.pending.iter().filter(|c|c.java_preparing.is_none() && c.endpoints[0].dimension==level.dimension_id()).cloned().collect::<Vec<_>>()
        };
        for mut link in links{
            let decision=resume(host,&self.registry,level,&mut link);
            let Ok(mut state)=self.connections.0.lock()else{return};
            let Some(i)=state.recovery.pending.iter().position(|c|c.same_ends(&link))else{
                drop(state);
                if let Some(id)=link.held_by{gate_loading::release(host,id)}
                continue
            };
            match decision{
                Resume::Wait=>state.recovery.pending[i]=link,
                Resume::Invalid=>{
                    state.recovery.pending.remove(i);
                    drop(state);
                    if let Some(id)=link.held_by{gate_loading::release(host,id)}
                    // The existing orphan check resets the surviving connected endpoint.
                    // Do not disconnect a replacement gate at either recorded coordinate.
                }
                Resume::Ready=>{
                    state.recovery.pending.remove(i);
                    let release=if !crate::milky_way_generated::FORCE_CONNECTED_CHUNKS && link.pending_receivers.is_empty(){
                        link.held_by.take()
                    }else{None};
                    state.active.push(link);
                    drop(state);
                    if let Some(id)=release{gate_loading::release(host,id)}
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const RECORD:&str="minecraft:overworld\t0,64,-12\t-8-7-6-5-4-3-2-1-0-\tminecraft:the_end\t1,10,20\t-1-2-3-4-5-6-7-8-0-\t-4-5-6-7-8-9-0-\t100\t130\tfalse\tfalse\t2,64,7\t42\t150\t125,5,6\t149,7,true";
    const EXTRA: &str = "receiver\t-8-7-6-5-4-3-2-1-0-\t100\t2\tsgjourney:abydos\t-4,64,0\t-2-3-4-5-6-7-8-9-0-\ttrue";
    const FOURTH: &str = "receiver\t-8-7-6-5-4-3-2-1-0-\t100\t3\tminecraft:overworld\t2,70,0\t-3-4-5-6-7-8-9-10-0-\tfalse";

    #[test]
    fn forwarding_archive_preserves_order_and_all_pending_receivers() {
        let link = decode(&format!("{HEADER}\n{RECORD}\n{FOURTH}\n{EXTRA}\n"))
            .unwrap().0.pop().unwrap();
        assert_eq!(link.endpoints[1].dimension, "minecraft:the_end");
        assert_eq!(link.endpoints[2].dimension, "sgjourney:abydos");
        assert_eq!(link.endpoints[3].pos, [2, 70, 0]);
        assert_eq!(link.pending_receivers, BTreeSet::from([2]));
        assert_eq!(link.animation_symbols(2), [4, 5, 6, 7, 8, 9, 0]);
        let mut rows = Vec::new();
        assert_eq!(encode_row(&link).as_deref(), Some(RECORD));
        assert_eq!(encode_extras(&link, &mut rows), Some(()));
        assert_eq!(rows, [EXTRA, FOURTH]);
    }

    #[test]
    fn forwarding_archive_restores_distinct_java_symbols_for_each_receiver() {
        let primary = "received\t-8-7-6-5-4-3-2-1-0-\t-1-2-3-4-5-6-7-8-0-\t-6-5-4-3-2-1-0-";
        let alternate = "received\t-8-7-6-5-4-3-2-1-0-\t-2-3-4-5-6-7-8-9-0-\t-1-2-3-4-5-6-0-";
        let link = decode(&format!("{HEADER}\n{alternate}\n{EXTRA}\n{primary}\n{RECORD}\n"))
            .unwrap().0.pop().unwrap();
        assert_eq!(link.encoded(1), [6, 5, 4, 3, 2, 1, 0]);
        assert_eq!(link.encoded(2), [1, 2, 3, 4, 5, 6, 0]);
        assert!(token_matches(Some(DialAnimation::new(100, &[1, 2, 3, 4, 5, 6, 0], false)), &link, 2));
        assert!(!token_matches(Some(DialAnimation::new(100, &[4, 5, 6, 7, 8, 9, 0], false)), &link, 2));
        assert!(decode(&format!("{HEADER}\n{alternate}\n{primary}\n{RECORD}\n")).is_none());
    }

    #[test]
    fn forwarding_archive_rejects_gaps_duplicate_receivers_and_stale_parent() {
        let same = EXTRA.replace("sgjourney:abydos\t-4,64,0", "minecraft:the_end\t1,10,20");
        let stale = EXTRA.replace("\t100\t2", "\t101\t2");
        let repeated_address = FOURTH.replace("-3-4-5-6-7-8-9-10-0-", "-2-3-4-5-6-7-8-9-0-");
        for extra_rows in [FOURTH.to_owned(), same, stale, format!("{EXTRA}\n{EXTRA}"), format!("{EXTRA}\n{repeated_address}")] {
            assert!(decode(&format!("{HEADER}\n{RECORD}\n{extra_rows}\n")).is_none(), "{extra_rows}");
        }
    }

    const PLAN: &str = "java-preparing\t-8-7-6-5-4-3-2-1-0-\t100\t12345678-1234-1234-1234-1234567890ab\tapply\t010";
    const FIRST_CODE: &str = "received\t-8-7-6-5-4-3-2-1-0-\t-1-2-3-4-5-6-7-8-0-\t-6-5-4-3-2-1-0-";
    const NEXT_CODE: &str = "received\t-8-7-6-5-4-3-2-1-0-\t-2-3-4-5-6-7-8-9-0-\t-1-2-3-4-5-6-0-";

    #[test]
    fn cross_dimension_plan_reloads_phase_and_block_flags_with_the_exact_group() {
        let snapshot = format!("{V2}\n{EXTRA}\n{FIRST_CODE}\n{PLAN}\n{RECORD}\n{NEXT_CODE}\n");
        let (links, imported) = decode(&snapshot).unwrap();
        assert!(imported.is_empty());
        let prepared = links[0].java_preparing.as_ref().unwrap();
        assert_eq!(prepared.phase, java_progress::Phase::Applying);
        assert_eq!(prepared.connected_before, [false, true, false]);
        assert_eq!(encode_preparation(&links[0]).unwrap().as_deref(), Some(PLAN));
        assert_eq!(links[0].uuid.as_deref(), Some(prepared.uuid.as_str()));
    }

    #[test]
    fn cross_dimension_plan_rejects_missing_receiver_metadata_and_double_commit() {
        let make = |marker: &str, code: &str| format!("{HEADER}\n{RECORD}\n{EXTRA}\n{FIRST_CODE}\n{code}\n{marker}\n");
        assert!(decode(&format!("{HEADER}\n{RECORD}\n{EXTRA}\n{FIRST_CODE}\n{PLAN}\n")).is_none());
        assert!(decode(&make(&PLAN.replace("010", "01"), NEXT_CODE)).is_none());
        let consumed = "imported\t12345678-1234-1234-1234-1234567890ab";
        assert!(decode(&make(&format!("{PLAN}\n{consumed}"), NEXT_CODE)).is_none());
    }

    #[test]
    fn original_pair_archive_is_still_byte_identical() {
        let pair = format!("{V1}\n{RECORD}\n");
        let (links, imported) = decode(&pair).unwrap();
        assert!(imported.is_empty());
        assert!(links[0].uuid.is_none());
        assert_eq!(encode_row(&links[0]).as_deref(), Some(RECORD));
    }

    #[test]
    fn uuid_roundtrips_and_must_match_its_original_connection() {
        let id = "12345678-1234-1234-1234-1234567890ab";
        let marker = format!("connection-id\t-8-7-6-5-4-3-2-1-0-\t100\t{id}");
        let (links, _) = decode(&format!("{HEADER}\n{marker}\n{RECORD}\n")).unwrap();
        assert_eq!(links[0].uuid.as_deref(), Some(id));
        let state = ConnectionState { active: links, ..ConnectionState::default() };
        assert!(encode_state(&state).unwrap().lines().any(|row| row == marker));
        assert!(decode(&format!("{HEADER}\n{marker}\n")).is_none());
        assert!(decode(&format!("{HEADER}\n{RECORD}\n{marker}\n{marker}\n")).is_none());
        let wrong_id = marker.replace(id, "12345678-1234-1234-1234-1234567890cd");
        assert!(decode(&format!("{HEADER}\n{RECORD}\n{EXTRA}\n{FIRST_CODE}\n{NEXT_CODE}\n{PLAN}\n{wrong_id}\n")).is_none());
    }

    #[test]
    fn saved_connection_recovers_direction_addresses_timing_and_paid_receiver_draw(){
        let link=decode_row(RECORD).unwrap();
        assert_eq!(encode_row(&link).as_deref(),Some(RECORD));
        assert_eq!(link.held_by,None);
        assert_eq!(link.remote_draw.unwrap().resolve(150),Ok(true));
        assert_eq!(link.symbols[0],[4,5,6,7,8,9,0]);
        assert_eq!(link.symbols[1],[8,7,6,5,4,3,2,1,0]);
    }
    #[test]
    fn invalid_or_duplicate_endpoints_do_not_take_over_a_saved_connection(){
        assert!(decode(&format!("{HEADER}\n{RECORD}\n{RECORD}\n")).is_none());
        for bad in [RECORD.replace("100\t130","101\t100"),RECORD.replace("149,7,true","bad"),RECORD.replace("-8-7-6-5-4-3-2-1-0-","-1-2-3-4-5-6-7-8-0-")]{
            assert!(decode_row(&bad).is_none());
        }
    }
    #[test]
    fn saved_endpoints_block_competing_dials_until_activated_or_invalidated() {
        let connections = Connections::default();
        let link = decode_row(RECORD).unwrap();
        connections.0.lock().unwrap().recovery.pending.push(link.clone());
        for i in 0..2 {assert!(connections.contains(&link.endpoints[i].dimension,link.endpoints[i].pos));}
        assert!(connections.at(&link.endpoints[0].dimension,link.endpoints[0].pos).is_none());
        connections.0.lock().unwrap().recovery.pending.clear();
        assert!(!connections.contains(&link.endpoints[0].dimension,link.endpoints[0].pos));
    }
    #[test]
    fn saved_handheld_and_buffered_sender_keep_the_same_identity_after_an_nbt_round_trip() {
        let link = decode_row(RECORD).unwrap();
        for handheld in [None,Some(true),Some(false)] {
            let animation = DialAnimation::new(100,&[4,5,6,7,8,9,0],true).with_locked_sender(true).with_handheld(handheld);
            assert!(token_matches(DialAnimation::from_nbt(&animation.to_nbt()),&link,0));
        }
        assert!(!token_matches(DialAnimation::from_nbt(&dial_animation::disconnect_tag(Some(200),true)),&link,0));
    }
    #[test]
    fn source_and_receiver_must_match_the_saved_animation_not_only_their_coordinates(){
        let link=decode_row(RECORD).unwrap();
        let symbols=[4,5,6,7,8,9,0];
        assert!(token_matches(Some(DialAnimation::new(100,&symbols,true)),&link,0));
        assert!(!token_matches(Some(DialAnimation::new(100,&symbols,true)),&link,1));
        assert!(!token_matches(Some(DialAnimation::new(101,&symbols,true)),&link,0));
        assert!(!token_matches(Some(DialAnimation::new(100,&[1,2,3,4,5,6,0],true)),&link,0));
    }
}

