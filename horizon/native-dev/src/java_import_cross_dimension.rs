use super::*;
use java_progress::{Next, Observation, Phase, Preparation};

pub(super) fn prepare(record: &Imported, owner: &Dialling, host: &mut dyn ServerHost, source: LevelRef, now: i64) {
    let Some(endpoints) = record.registry_endpoints(|address| owner.registry.by_address(address)) else { return };
    if endpoints[0].dimension != source.dimension_id() {
        return;
    }
    let mut connected_before = Vec::new();
    let mut raw_addresses = Vec::new();
    for (index, (endpoint, identity)) in endpoints.iter()
        .zip(std::iter::once(&record.source).chain(&record.receivers)).enumerate()
    {
        let Some(level) = host.level(&endpoint.dimension) else { return };
        if owner.connections.contains(&endpoint.dimension, endpoint.pos)
            || milky_way::integrity(host, level, endpoint.pos) != Some(true)
            || !gate_registry::has_address(host, level, endpoint.pos, identity)
        {
            return;
        }
        let Some(address) = host.block_entity(level, endpoint.pos).and_then(|entity| entity.data(host))
            .and_then(|data| record.original_symbols(&data, index).map(ToOwned::to_owned))
        else { return };
        raw_addresses.push(address);
        connected_before.push(milky_way::connected(host, level, endpoint.pos));
    }
    let controller = owner.registry.linked_panel(host, source, endpoints[0].pos);
    let (addresses, first, opening) = if record.open == 0 {
        let Some(plan) = opening::plan(record, host, &endpoints, &raw_addresses, now) else { return };
        let Some(first) = plan.animations.into_iter().next() else { return };
        (plan.addresses, first, Some(plan.opening))
    } else {
        let Some((addresses,marker))=opening::settled(record,host,&endpoints,&raw_addresses) else {return};
        let Some(first) = record.animations(now, &addresses).and_then(|animations| animations.into_iter().next())
        else { return };
        (addresses, first, marker)
    };
    let mut link = record.registered_link(endpoints, &addresses, now, controller, &first);
    link.java_preparing = Some(Preparation {
        uuid: record.uuid.clone(), phase: Phase::Applying, connected_before, opening,
    });
    let Ok(mut state) = owner.connections.0.lock() else { return };
    if state.recovery.done.contains(&record.uuid) || state.recovery.pending.iter().any(|other|
        other.java_preparing.as_ref().is_some_and(|plan| plan.uuid == record.uuid)
    ) {
        return;
    }
    state.recovery.pending.push(link);
    if !persist_state(host, &mut state) {
        state.recovery.pending.pop();
    }
}

fn animation(link: &Connection, index: usize) -> Option<DialAnimation> {
    let code = if index == 0 { &link.symbols[0] } else { link.java_received.get(&index)? };
    let address = Address::from_symbols(code).ok()?;
    let animation = DialAnimation::new(link.started_at, address.symbols(), index == 0).with_handheld(link.handheld);
    if let Some(java_progress::Opening::Drawing{kawoosh_started,delays}) = &link.java_preparing.as_ref()?.opening {
        Some(animation.with_locked_sender(index == 0)
            .with_receiver_delay(Some(*delays.get(index)?))
            .with_imported_opening(link.ready_at, *kawoosh_started))
    } else {
        let settled=animation.already_open(link.ready_at);
        if let Some(java_progress::Opening::SettledPrefixes(lengths))=&link.java_preparing.as_ref()?.opening {
            let count=*lengths.get(index)?;
            if count<address.symbols().len(){return settled.with_settled_prefix(count)}
        }
        Some(settled)
    }
}

fn observe(
    owner: &Dialling, host: &dyn ServerHost, link: &Connection, plan: &Preparation, index: usize,
) -> Observation {
    let endpoint = &link.endpoints[index];
    let registered = if index == 0 {
        Address::from_symbols(&link.symbols[1]).ok()
    } else {
        link.receiver_addresses.get(index - 1).cloned()
    };
    let Some(identity) = registered else { return Observation::Replaced };
    if owner.registry.by_address(&identity).as_ref() != Some(endpoint) {
        return Observation::Replaced;
    }
    let Some(level) = host.level(&endpoint.dimension) else { return Observation::Unavailable };
    match milky_way::integrity(host, level, endpoint.pos) {
        None => return Observation::Unavailable,
        Some(false) => return Observation::Replaced,
        Some(true) => {}
    }
    let Some(data) = host.block_entity(level, endpoint.pos).and_then(|entity| entity.data(host))
    else { return Observation::Unavailable };
    let Some(actual) = java_symbols(&plan.uuid, &data, index) else { return Observation::Replaced };
    let Some(expected) = animation(link, index) else { return Observation::Replaced };
    let eventual: Vec<_> = expected.symbols().iter().copied().map(i32::from).collect();
    let valid = match &plan.opening {
        Some(java_progress::Opening::Drawing{..}) if index!=0=>matches_incoming_prefix(actual,&eventual),
        Some(java_progress::Opening::SettledPrefixes(lengths))=>
            lengths.get(index).and_then(|&length|eventual.get(..length))==Some(actual),
        _=>actual==eventual,
    };
    if !valid || !gate_registry::has_address(host, level, endpoint.pos, &identity) {
        return Observation::Replaced;
    }
    if !dial_animation::has_native_record(&data) {
        return Observation::Original;
    }
    if dial_animation::update_tag(&data).as_ref() != Some(&expected.to_nbt()) {
        return Observation::Replaced;
    }
    if milky_way::connected(host, level, endpoint.pos) {
        Observation::Imported
    } else {
        Observation::OwnedInactive
    }
}

fn apply_local(
    host: &mut dyn ServerHost, level: LevelRef, link: &Connection, indices: &[usize], connected_before: &[bool],
) {
    let states: Vec<_> = indices.iter().map(|&i|
        milky_way::connected(host, level, link.endpoints[i].pos)
    ).collect();
    let result: Result<(), ()> = host.transaction(|host, _| {
        for &index in indices {
            let pos = link.endpoints[index].pos;
            let entity = host.block_entity(level, pos).ok_or(())?;
            let expected = animation(link, index).ok_or(())?.to_nbt();
            let current = entity.data(host).ok_or(())?;
            let matches = dial_animation::update_tag(&current).as_ref() == Some(&expected);
            let needs_write = java_progress::needs_native_write(dial_animation::has_native_record(&current), matches)
                .ok_or(())?;
            if needs_write && !matches!(entity.merge_data(host, expected), Ok(true)) {
                return Err(());
            }
        }
        flags::activate(&states, |step, connected| {
            milky_way::set_connected(host, level, link.endpoints[indices[step]].pos, connected).is_some()
        }).map_err(|_| ())
    });
    if result.is_err() {
        for &index in indices {
            let _ = milky_way::set_connected(host, level, link.endpoints[index].pos, connected_before[index]);
        }
    }
}

fn restore_local(host: &mut dyn ServerHost, level: LevelRef, link: &Connection, plan: &Preparation, index: usize) {
    let pos = link.endpoints[index].pos;
    let Some(entity) = host.block_entity(level, pos) else { return };
    let Some(mut data) = entity.data(host) else { return };
    let Some(expected) = animation(link, index) else { return };
    let keys = expected.to_nbt();
    if dial_animation::update_tag(&data).as_ref() != Some(&keys)
        || java_symbols(&plan.uuid, &data, index).is_none()
    {
        return;
    }
    dial_animation::clear_native_record(&mut data);
    let _ = milky_way::set_connected(host, level, pos, plan.connected_before[index])
        .and_then(|()| entity.replace_data(host, data).ok().filter(|&written| written));
}

fn retain_completed_endpoints(host: &mut dyn ServerHost, link: &Connection) -> Result<Option<gate_loading::LeaseId>, ()> {
    if !crate::milky_way_generated::FORCE_CONNECTED_CHUNKS {
        return Ok(None);
    }
    let sender = &link.endpoints[0];
    let receiver = &link.endpoints[1];
    let source = host.level(&sender.dimension).ok_or(())?;
    let lease = gate_loading::hold_route(host, None, source, sender.pos, &receiver.dimension, receiver.pos)
        .map_err(|_| ())?;
    for endpoint in link.endpoints.iter().skip(1) {
        if !host.level(&endpoint.dimension).is_some_and(|world|
            gate_loading::hold_ready_target(host, lease, world, endpoint.pos))
        {
            gate_loading::release(host, lease);
            return Err(());
        }
    }
    Ok(Some(lease))
}

fn persist_next(owner: &Dialling, host: &mut dyn ServerHost, link: &Connection, plan: &Preparation, step: Next) {
    let lease = if step == Next::PersistFinished {
        let Ok(lease) = retain_completed_endpoints(host, link) else { return };
        lease
    } else { None };
    let Ok(mut state) = owner.connections.0.lock() else {
        if let Some(lease) = lease { gate_loading::release(host, lease); }
        return;
    };
    let Some(index) = state.recovery.pending.iter().position(|current|
        current.same_ends(link) && current.java_preparing.as_ref() == Some(plan)
    ) else {
        drop(state);
        if let Some(lease) = lease { gate_loading::release(host, lease); }
        return;
    };
    match step {
        Next::PersistRestoring => {
            state.recovery.pending[index].java_preparing.as_mut().unwrap().phase = Phase::Restoring;
            if !persist_state(host, &mut state) {
                state.recovery.pending[index].java_preparing.as_mut().unwrap().phase = Phase::Applying;
            }
        }
        Next::PersistFinished => {
            let mut finished = state.recovery.pending.remove(index);
            finished.java_preparing = None;
            finished.held_by = lease;
            state.active.push(finished);
            state.recovery.done.insert(plan.uuid.clone());
            if !persist_state(host, &mut state) {
                let mut pending = state.active.pop().unwrap();
                pending.java_preparing = Some(plan.clone());
                pending.held_by = None;
                state.recovery.pending.insert(index, pending);
                state.recovery.done.remove(&plan.uuid);
                drop(state);
                if let Some(lease) = lease { gate_loading::release(host, lease); }
            }
        }
        Next::PersistAbandoned => {
            let removed = state.recovery.pending.remove(index);
            if !persist_state(host, &mut state) {
                state.recovery.pending.insert(index, removed);
            }
        }
        _ => {}
    }
}

pub(super) fn advance(owner: &Dialling, host: &mut dyn ServerHost, level: LevelRef) {
    let Ok(state) = owner.connections.0.lock() else { return };
    let links: Vec<_> = state.recovery.pending.iter().filter(|link|
        link.java_preparing.is_some() && link.endpoints.iter().any(|end| end.dimension == level.dimension_id())
    ).cloned().collect();
    drop(state);
    for link in links {
        let Some(plan) = &link.java_preparing else { continue };
        let observed: Vec<_> = (0..link.endpoints.len()).map(|index| observe(owner, host, &link, plan, index)).collect();
        match java_progress::next(plan.phase, &observed, |index| link.endpoints[index].dimension == level.dimension_id()) {
            Next::Apply(indices) => apply_local(host, level, &link, &indices, &plan.connected_before),
            Next::Restore(indices) => {
                for index in indices { restore_local(host, level, &link, plan, index); }
            }
            Next::Wait => {}
            step => persist_next(owner, host, &link, plan, step),
        }
    }
}
