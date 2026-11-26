use super::*;

pub(in crate::dhd) fn received_address(sender: &GateLocation, primary: &GateLocation, dialed: &Address, unique: &Address) -> Option<Address> {
    let region = universe::route_dimension(&sender.dimension);
    let request = transferred_address(dialed.symbols().len(), region.is_some());
    let received = match (request, region) {
        (TransferredAddress::Extragalactic, Some(region)) => {
            Address::from_symbols(&region.address(None)?.into_iter().map(i32::from).collect::<Vec<_>>()).ok()?
        }
        (TransferredAddress::CommonGalaxy, Some(region)) => {
            let Some(destination) = universe::route_dimension(&primary.dimension) else { return Some(unique.clone()) };
            let mut shared = region.galaxies.iter().filter(|galaxy| destination.galaxies.contains(galaxy));
            let Some(first) = shared.next() else { return Some(unique.clone()) };
            let resolve = |galaxy: &str| region.address(Some(galaxy)).and_then(|digits|
                Address::from_symbols(&digits.into_iter().map(i32::from).collect::<Vec<_>>()).ok()
            ).unwrap_or_else(|| unique.clone());
            let result = resolve(first);
            if region.first_galaxy().is_none() && !shared.all(|galaxy| resolve(galaxy) == result) {
                return None;
            }
            result
        }
        _ => unique.clone(),
    }.with_point_of_origin();
    received.can_be_dialed().then_some(received)
}

pub(super) struct OpeningPlan {
    pub(super) addresses: Vec<Address>,
    pub(super) animations: Vec<DialAnimation>,
    pub(super) opening: java_progress::Opening,
}

pub(super) fn plan(
    record: &Imported, host: &dyn ServerHost, endpoints: &[GateLocation], originals: &[Vec<i32>], now: i64,
) -> Option<OpeningPlan> {
    if record.open != 0 || endpoints.len() != originals.len() || endpoints.len() < 2 {
        return None;
    }
    let dialed = Address::from_symbols(&originals[0]).ok().filter(Address::can_be_dialed)?;
    let incoming = received_address(&endpoints[0], &endpoints[1], &dialed, &record.source)?;
    let encoded = digits(&incoming);
    if !originals[1..].iter().all(|saved| matches_incoming_prefix(saved, &encoded)) {
        return None;
    }
    let receiver = &endpoints[1];
    let world = host.level(&receiver.dimension)?;
    let primary_block = block_at(host, world, receiver.pos)?;
    let wait = if record.kawoosh { delay(record, &primary_block) }
        else { crate::auto_dialer::FAST_RECEIVER_DELAY };
    let clock = recover_opening(now, record.connection, wait, record.kawoosh)?;
    let addresses: Vec<_> = std::iter::once(dialed).chain(
        std::iter::repeat_n(incoming, endpoints.len() - 1)
    ).collect();
    let mut animations = Vec::with_capacity(addresses.len());
    let mut delays = Vec::with_capacity(addresses.len());
    for (index, address) in addresses.iter().enumerate() {
        let endpoint = &endpoints[index];
        let world = host.level(&endpoint.dimension)?;
        let block = block_at(host, world, endpoint.pos)?;
        let endpoint_wait = if record.kawoosh && index != 0 {
            delay(record, &block)
        } else { wait };
        delays.push(endpoint_wait);
        animations.push(DialAnimation::new(clock.started, address.symbols(), index == 0)
            .with_handheld((!record.kawoosh).then_some(false))
            .with_locked_sender(index == 0)
            .with_receiver_delay(Some(endpoint_wait))
            .with_imported_opening(clock.travel_after, clock.kawoosh_started));
    }
    Some(OpeningPlan { addresses, animations,
        opening: java_progress::Opening::Drawing { kawoosh_started: clock.kawoosh_started, delays },
    })
}

/// A forwarded receiver can stop encoding at the primary receiver's cutoff.
pub(super) fn settled(
    record: &Imported, host: &dyn ServerHost, endpoints: &[GateLocation], originals: &[Vec<i32>],
) -> Option<(Vec<Address>, Option<java_progress::Opening>)> {
    if endpoints.len() < 2 || endpoints.len() != originals.len() {return None}
    let complete=|symbols:&[i32]|Address::from_symbols(symbols).ok().filter(Address::can_be_dialed);
    let mut addresses=vec![complete(&originals[0])?,complete(&originals[1])?];
    let mut has_partial=false;
    for (index, raw) in originals.iter().enumerate().skip(2) {
        if let Some(address)=complete(raw) {
            addresses.push(address);
            continue;
        }
        if !record.kawoosh {return None}
        // Java increaseTicks writes openTime = connectionTime - maxKawooshTicks.
        let cutoff=record.connection.checked_sub(record.open)?.checked_sub(JAVA_KAWOOSH_DURATION)?;
        let end=&endpoints[index];
        let world=host.level(&end.dimension)?;
        let local_delay=delay(record,&block_at(host,world,end.pos)?);
        // The primary's authenticated physical address is the actual common incoming sequence.
        let full=digits(&addresses[1]);
        if !valid_completed_prefix(raw,&full,cutoff,local_delay) {return None}
        has_partial=true;
        addresses.push(addresses[1].clone());
    }
    let marker=has_partial.then(||java_progress::Opening::SettledPrefixes(
        originals.iter().map(Vec::len).collect()
    ));
    Some((addresses,marker))
}

fn delay(record: &Imported, block: &str) -> i64 {
    record.opening_delays.get(block).copied().unwrap_or_else(|| milky_way::family_portal::delay(block))
}
