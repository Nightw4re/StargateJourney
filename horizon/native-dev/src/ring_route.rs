//! Bind the Java panel discovery and same-dimension route rules to loaded Horizon block entities.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{LazyLock, Mutex};

use mod_api::{Compound, HostTransaction, ItemStack, LevelRef, ServerHost, Tag, ITEM_ENERGY};

use crate::dhd_crystals_generated as crystals;
use crate::milky_way::{property, Pos};
use crate::transporter_rules::TransporterRules as Rules;

#[path = "ring_route_generated.rs"]
pub(super) mod source;
#[path = "ring_drawer.rs"]
pub(super) mod drawer;
pub(crate) use drawer::{load_structure_slots, migrate_slots, MIGRATED};
pub(crate) use source::CRYSTALS;
#[path = "ring_identity.rs"]
pub(crate) mod identity;
pub(crate) use identity::{id_at, by_id};
#[path = "ring_history.rs"]
pub(crate) mod history;
use history::{Destination, Failure};
#[path="ring_coordinates.rs"] pub(crate) mod coordinates;
#[path = "ring_remote_route.rs"]
pub(crate) mod remote_route;

#[derive(Clone, Copy)]
pub(crate) enum Origin { Panel(Pos), Platform(Pos,u128) }

impl Origin {
    fn translated(self,host:&mut dyn ServerHost,level:LevelRef,text:mod_api::Text){
        match self {
            Self::Panel(pos)=>crate::transporter::panel::announce_route(host,level,pos,text),
            Self::Platform(_,player)=>{
                if let Some(p)=host.player(player){let _=p.action_bar(host,text);}
            }
        }
    }
    pub(crate) fn failure(self,host:&mut dyn ServerHost,level:LevelRef,reason:&str){
        if reason==crate::transporter::panel::DELIVERED{return}
        match self {
            Self::Panel(pos)=>crate::transporter::panel::failure(host,level,pos,reason),
            Self::Platform(_,player)=>{
                if let Some(p)=host.player(player){let _=p.action_bar(host,mod_api::Text::literal(reason));}
            }
        }
    }
    fn endpoint(self, host: &dyn ServerHost, level: LevelRef) -> Option<Endpoint> {
        match self {
            Self::Panel(pos) => local_source(host,level,pos),
            Self::Platform(pos,_) => endpoint(host,level,pos),
        }
    }
}
#[path = "ring_chunk_loading.rs"]
pub(crate) mod loading;

#[derive(Default)]
struct Network {
    rings: BTreeSet<Pos>,
    ticking: BTreeSet<Pos>,
    links: BTreeMap<Pos, Pos>,
}

static NETWORKS: LazyLock<Mutex<BTreeMap<String, Network>>> = LazyLock::new(Mutex::default);

pub(crate) fn clear() {
    NETWORKS.lock().unwrap().clear();
    identity::clear();
    loading::clear();
    crate::transporter::panel::clear();
}

pub(crate) fn panel_removed(dimension: &str, panel: Pos) {
    if let Some(network) = NETWORKS.lock().unwrap().get_mut(dimension) {
        network.links.retain(|_, owner| *owner != panel);
    }
}

pub(crate) fn observe(level: LevelRef, pos: Pos) {
    let mut networks = NETWORKS.lock().unwrap();
    if let Some(network) = networks.get_mut(level.dimension_id()) {
        network.rings.insert(pos);
        network.ticking.insert(pos);
    } else {
        let network = networks.entry(level.dimension_id().to_owned()).or_default();
        network.rings.insert(pos);
        network.ticking.insert(pos);
    }
}

pub(crate) fn charge_platforms(host: &mut dyn ServerHost, level: LevelRef) {
    let positions = NETWORKS.lock().unwrap().get_mut(level.dimension_id())
        .map(|network| std::mem::take(&mut network.ticking)).unwrap_or_default();
    loading::tick(host,level);
    identity::reconcile(host,level);
    for pos in positions {
        identity::remember(host,level,pos);
        let Some(block) = state(host,level,pos) else { continue };
        let id = block.split('[').next().unwrap_or("");
        let Some(&(_,_,capacity)) = source::RINGS.iter().find(|r| r.0 == id) else { continue };
        load_structure_slots(host, level, pos, source::CELL_SLOT);
        if let Some(&(_,receive)) = source::RECEIVE.iter().find(|r| r.0 == id) {
            charge_cell_at(host,level,pos,capacity,receive,source::CELL_SLOT);
        }
    }
}

/// Extract through the stack's real Horizon energy capability. The original
/// ItemStackHandler envelope and every unrelated component survive the update.
pub(crate) fn charge_cell_at(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, capacity: i64, receive: u32, cell_slot: u32) {
    let Some(entity) = host.block_entity(level,pos) else { return };
    let Some(data) = entity.data(host) else { return };
    let stored = match data.get(&"energy".into()) { Some(Tag::Long(n)) => *n, _ => 0 };
    let room = capacity.saturating_sub(stored).clamp(0,i64::from(receive)) as u32;
    if room == 0 { return }
    if matches!(data.get(&MIGRATED.into()),Some(Tag::Byte(1))) {
        let Ok(Some(stack)) = entity.item_slot(host,cell_slot) else { return };
        let _: Result<(),()> = host.transaction(|host,tx| {
            let scratch = host.scratch_slots(tx,stack).map_err(|_| ())?.ok_or(())?;
            let moved = scratch.capability(host,&ITEM_ENERGY).ok_or(())?.extract(host,tx,room);
            if moved == 0 || moved > room { return Err(()) }
            let (changed,spill) = host.scratch_take_slots(tx,&scratch).ok_or(())?;
            if spill.is_some() || !matches!(entity.set_item_slot(host,tx,cell_slot,changed),Ok(true)) { return Err(()) }
            let update = Compound::from([("energy".into(),Tag::Long(stored+i64::from(moved)))]);
            if !matches!(entity.merge_data(host,update),Ok(true)) { return Err(()) }
            Ok(())
        });
        return
    }
    let Some(Tag::Compound(inventory)) = data.get(&"energy_inventory".into()) else { return };
    let Some(Tag::List(items)) = inventory.get(&"Items".into()) else { return };
    let [Tag::Compound(slot)] = items.as_slice() else { return };
    if !matches!(slot.get(&"Slot".into()),Some(Tag::Byte(0) | Tag::Int(0))) { return }
    let Some(stack) = ItemStack::from_nbt(host,slot) else { return };
    let _: Result<(),()> = host.transaction(|host,tx| {
        let scratch = host.scratch_slots(tx,stack).map_err(|_| ())?.ok_or(())?;
        let handler = scratch.capability(host,&ITEM_ENERGY).ok_or(())?;
        let moved = handler.extract(host,tx,room);
        if moved == 0 || moved > room { return Err(()) }
        let (changed,spill) = host.scratch_take_slots(tx,&scratch).ok_or(())?;
        if spill.is_some() { return Err(()) }
        let mut updated_inventory = inventory.clone();
        let entries = if let Some(stack) = changed {
            let mut item = stack.to_nbt(host).ok_or(())?;
            item.insert("Slot".into(),slot.get(&"Slot".into()).ok_or(())?.clone());
            vec![Tag::Compound(item)]
        } else { vec![] };
        updated_inventory.insert("Items".into(),Tag::List(entries));
        let update = Compound::from([
            ("energy_inventory".into(),Tag::Compound(updated_inventory)),
            ("energy".into(),Tag::Long(stored + i64::from(moved))),
        ]);
        if !matches!(entity.merge_data(host,update),Ok(true)) { return Err(()) }
        Ok(())
    });
}

fn state(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<String> {
    host.block_state_string(level.block_state(host, pos)?)
}

fn distance_squared(a: Pos, b: Pos) -> f64 {
    a.into_iter().zip(b).map(|(x,y)| (f64::from(x) - f64::from(y)).powi(2)).sum()
}

struct Endpoint {
    pos: Pos,
    energy: i64,
    capacity: i64,
    efficiency: i32,
    restricted: bool,
    interdimensional: bool,
    networks: BTreeSet<i32>,
}

pub(crate) fn pda(h:&dyn ServerHost,l:LevelRef,pos:Pos)->Option<(Option<Pos>,BTreeSet<i32>,bool)>{
    let endpoint=endpoint(h,l,pos)?;
    let controller=NETWORKS.lock().ok()?.get(l.dimension_id()).and_then(|n|n.links.get(&pos)).copied();
    Some((controller.filter(|&p|is_panel(h,l,p)),endpoint.networks,endpoint.restricted))
}
fn endpoint(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> Option<Endpoint> {
    let panel = NETWORKS.lock().unwrap().get(level.dimension_id()).and_then(|net| net.links.get(&pos)).copied();
    read_endpoint(host,level,pos,panel)
}

fn read_endpoint(host: &dyn ServerHost, level: LevelRef, pos: Pos, panel: Option<Pos>) -> Option<Endpoint> {
    let block = state(host, level, pos)?;
    let id = block.split('[').next()?;
    let (_, default_network, capacity) = source::RINGS.iter().find(|r| r.0 == id)?;
    let data = host.block_entity(level, pos)?.data(host)?;
    let mut energy = match data.get(&"energy".into()) {
        Some(Tag::Long(value)) => *value,
        Some(Tag::Int(value)) => i64::from(*value),
        _ => 0,
    };
    let mut total_capacity = *capacity;
    let efficiency = match data.get(&"transfer_efficiency".into()) {
        Some(Tag::Int(value)) if *value > 0 => *value,
        _ => source::DEFAULT_EFFICIENCY,
    };
    let mut networks = match data.get(&"networks".into()) {
        Some(Tag::IntArray(entries)) => entries.iter().copied().collect(),
        _ => BTreeSet::new(),
    };
    let native_items;
    let java_items = if matches!(data.get(&MIGRATED.into()), Some(Tag::Byte(1))) {
        let entity = host.block_entity(level,pos)?;
        native_items = (0..source::CELL_SLOT).filter_map(|slot| {
            let stack = entity.item_slot(host,slot).ok()??;
            let mut item = stack.to_nbt(host)?;
            item.insert("Slot".into(),Tag::Int(slot as i32));
            Some(Tag::Compound(item))
        }).collect::<Vec<_>>();
        Some(native_items.as_slice())
    } else if let Some(Tag::Compound(inv)) = data.get(&"crystal_inventory".into())
        && let Some(Tag::List(items)) = inv.get(&"Items".into()) {
        Some(items.as_slice())
    } else { None };
    let mut restricted = matches!(data.get(&"restrict_network".into()), Some(Tag::Byte(1)));
    let mut interdimensional = false;
    if let Some(items) = java_items {
        for item in items {
            let Tag::Compound(item) = item else { continue };
            let slot = match item.get(&"Slot".into()) {
                Some(Tag::Byte(v)) => i32::from(*v), Some(Tag::Int(v)) => *v, _ => continue,
            };
            let Some(Tag::String(id)) = item.get(&"id".into()) else { continue };
            let id = id.to_string_lossy();
            if slot == source::MATERIALIZATION_SLOT {
                interdimensional = source::CENTER_ITEMS.contains(&id.as_ref());
                continue;
            }
            if !(1..source::CELL_SLOT as i32).contains(&slot) { continue }
            if let Some((capacity, _)) = crate::ring_energy::crystal(id.as_ref()) {
                total_capacity = total_capacity.wrapping_add(capacity);
                if let Some(Tag::Compound(components)) = item.get(&"components".into()) {
                    energy = energy.wrapping_add(crate::ring_energy::crystal_energy(components));
                }
            }
            restricted |= crystals::control_tier(id.as_ref()).is_some();
            if crystals::communication_tier(id.as_ref()).is_some()
                && let Some(Tag::Compound(components)) = item.get(&"components".into())
                && let Some(Tag::Int(frequency)) = components.get(&crystals::FREQUENCY_COMPONENT.into())
            {
                networks.insert(*frequency);
            }
        }
    }
    if let Some(panel) = panel.filter(|p| is_panel(host,level,*p)) {
        networks.extend(crate::transporter::panel::frequencies(host,level,panel));
    }
    if networks.is_empty() { networks.insert(*default_network); }
    Some(Endpoint { pos, energy, capacity: total_capacity, efficiency, networks, restricted, interdimensional })
}

fn is_panel(host: &dyn ServerHost, level: LevelRef, pos: Pos) -> bool {
    state(host, level, pos).is_some_and(|block| {
        crate::transport_rings_generated::CONTROLLERS.iter().any(|&(id, _)| block.split('[').next() == Some(id))
    })
}

fn saved_platform(host: &dyn ServerHost, level: LevelRef, panel: Pos) -> Option<Pos> {
    let data = host.block_entity(level, panel)?.data(host)?;
    let Tag::IntArray(offset) = data.get(&"transporter_pos".into())? else { return None };
    let &[mut x,y,mut z] = offset.as_slice() else { return None };
    let block = state(host,level,panel)?;
    let facing = property(&block,"facing")?;
    let turns = ["south","west","north","east"].iter().position(|&name| name == facing)?;
    for _ in 0..turns { (x,z) = (z.checked_neg()?,x); }
    Some([panel[0].checked_add(x)?,panel[1].checked_add(y)?,panel[2].checked_add(z)?])
}

fn local_source(host: &dyn ServerHost, level: LevelRef, panel: Pos) -> Option<Endpoint> {
    if !is_panel(host,level,panel) { return None }
    let mut networks = NETWORKS.lock().unwrap();
    let network = networks.get_mut(level.dimension_id())?;
    network.links.retain(|&ring, owner| is_panel(host,level,*owner) && state(host,level,ring).is_some_and(|s| source::RINGS.iter().any(|r| Some(r.0) == s.split('[').next())));
    let saved = saved_platform(host,level,panel);
    let range = f64::from(source::LINK_RANGE).powi(2);
    let source = network.rings.iter().copied()
        .filter(|pos| distance_squared(*pos,panel) <= range &&
            network.links.get(pos).is_none_or(|owner| *owner == panel))
        .filter_map(|pos| read_endpoint(host,level,pos,Some(panel)))
        .min_by(|a,b| {
            let rank = |p| (Some(p) != saved, network.links.get(&p) != Some(&panel));
            rank(a.pos).cmp(&rank(b.pos)).then_with(|| distance_squared(a.pos,panel).total_cmp(&distance_squared(b.pos,panel)))
        })?;
    network.links.retain(|&r, owner| *owner != panel || r == source.pos);
    network.links.insert(source.pos,panel);
    Some(source)
}

/// Live values from the same local endpoint used when selecting a route.
pub(crate) struct PanelRouteInfo {
    pub range: i64,
    pub reach: i64,
    pub stored: i64,
    pub restricted: bool,
    pub interdimensional: bool,
    pub networks: BTreeSet<i32>,
}

pub(crate) fn panel_route_info(host: &dyn ServerHost, level: LevelRef, panel: Pos) -> Option<PanelRouteInfo> {
    let from = local_source(host, level, panel)?;
    let distance = |energy| Rules::estimate_max_range(energy, source::BASE_COST, source::DISTANCE_COST, from.efficiency).round() as i64;
    Some(PanelRouteInfo { range: distance(from.capacity), reach: distance(from.energy),
        stored: from.energy, restricted: from.restricted, interdimensional: from.interdimensional, networks: from.networks })
}

pub(crate) fn linked_platform(host: &dyn ServerHost, level: LevelRef, panel: Pos) -> Option<(Pos,i64,u32)> {
    let from = local_source(host,level,panel)?;
    let block = state(host,level,from.pos)?;
    let (_,limit) = source::RECEIVE.iter().find(|r| r.0 == block.split('[').next().unwrap_or(""))?;
    Some((from.pos,from.capacity,*limit))
}

fn in_range(from: &Endpoint, pos: Pos) -> bool {
    let range = Rules::estimate_max_range(from.capacity,source::BASE_COST,source::DISTANCE_COST,from.efficiency);
    pos != from.pos && Rules::within_discovery_range(distance_squared(from.pos,pos),range*range)
}

fn discover(host: &dyn ServerHost, level: LevelRef, panel: Pos, frequency: Option<i32>) -> Vec<Pos> {
    let Some(from) = local_source(host,level,panel) else { return Vec::new() };
    discover_from(host, level, from, frequency)
}

fn discover_from(host: &dyn ServerHost, level: LevelRef, from: Endpoint, frequency: Option<i32>) -> Vec<Pos> {
    let mut positions: Vec<_> = identity::records(level.dimension_id()).into_iter().filter_map(|(pos,r)| {
        if !in_range(&from,pos) { return None }
        // For loaded rings use the live crystal settings even between index refreshes.
        let (networks,restricted) = if level.is_loaded(host,pos) {
            let endpoint = endpoint(host,level,pos)?;
            (endpoint.networks, endpoint.restricted)
        } else {
            (r.networks,r.restricted)
        };
        let eligible = match frequency {
            Some(f) => networks.contains(&f),
            None => !Rules::network_restricted(from.restricted || restricted,from.networks.is_disjoint(&networks)),
        };
        eligible.then_some(pos)
    }).collect();
    positions.sort_by(|a,b|distance_squared(from.pos,*a).total_cmp(&distance_squared(from.pos,*b)));
    positions
}

pub(crate) fn targets(host: &dyn ServerHost, level: LevelRef, panel: Pos) -> Vec<Pos> {
    discover(host,level,panel,None)
}

#[path = "ring_region_selection.rs"]
mod region_selection;

pub(crate) fn materialization_targets(host: &dyn ServerHost, level: LevelRef, panel: Pos) -> Vec<(Pos,identity::Id)> {
    let Some(from) = local_source(host,level,panel) else {return vec![]};
    let Some(region) = crate::universe::route_dimension(level.dimension_id()) else {return vec![]};
    let Some(kind) = level.dimension_type(host) else {return vec![]};
    let range = Rules::estimate_max_range(from.capacity,source::BASE_COST,source::DISTANCE_COST,from.efficiency);
    // Java measures this page from the panel, including the scale of each target world.
    let [ax,ay,az] = panel.map(|n| f64::from(n)+0.5);
    let mut candidates = Vec::new();
    for (dim,pos,record) in identity::region_records(&region.id,level.dimension_id()) {
        let world = host.level(&dim);
        let loaded = world.filter(|world| world.is_loaded(host,pos));
        let (enabled,restricted,networks) = if let Some(world) = loaded {
            let Some(target) = endpoint(host,world,pos) else {continue};
            (target.interdimensional,target.restricted,target.networks)
        } else {(record.interdimensional,record.restricted,record.networks)};
        if !enabled || Rules::network_restricted(restricted,from.networks.is_disjoint(&networks)) {continue}
        let Some(scale) = world.and_then(|world|world.dimension_type(host)).map(|ty|ty.coordinate_scale)
            .or_else(|| record.scale_bits.map(f64::from_bits)) else {continue};
        let [bx,by,bz] = pos.map(|n|f64::from(n)+0.5);
        let distance = crate::wormhole_rules::WormholeRules::distance_across_dimensions_sqr(kind.coordinate_scale,scale,ax,ay,az,bx,by,bz);
        if Rules::within_discovery_range(distance,range*range) {candidates.push((distance,dim,(pos,record.id)));}
    }
    region_selection::nearest(candidates)
}

pub(crate) fn network_targets(host: &dyn ServerHost, level: LevelRef, panel: Pos, frequency: i32) -> Vec<Pos> {
    discover(host,level,panel,Some(frequency))
}

pub(crate) fn press(host: &mut dyn ServerHost, level: LevelRef, panel: Pos, target: Pos, player: u128) -> Result<(), &'static str> {
    dial_from(host,level,Origin::Panel(panel),Destination::Coordinates(target),player)
}

pub(crate) fn press_id(host: &mut dyn ServerHost, level: LevelRef, panel: Pos, id: &[i32], player: u128) -> Result<(), &'static str> {
    let Ok(complete) = id.try_into() else {
        let source = local_source(host,level,panel).ok_or("No linked transport rings")?;
        let blocked=crate::ring_travel::source_obstructed(host,level,source.pos);
        let code=if blocked{history::SOURCE_BLOCKED}else{history::NO_ID};
        history::record_attempt(host,level,source.pos,false,id.to_vec(),code);
        if let Some(text) = Failure::feedback("Invalid transporter ID",code).translated() {
            crate::transporter::panel::announce_route(host,level,panel,text);
            return Err(crate::transporter::panel::DELIVERED)
        }
        return Err("Invalid transporter ID")
    };
    dial_from(host,level,Origin::Panel(panel),Destination::Id(complete),player)
}

pub(crate) fn dial_from(host: &mut dyn ServerHost, level: LevelRef, origin: Origin, dial: Destination, player: u128) -> Result<(), &'static str> {
    let from = origin.endpoint(host,level).ok_or("No linked transport rings")?;
    if crate::ring_travel::source_obstructed(host,level,from.pos){
        let blocked=Failure::feedback("The transport rings are obstructed.",history::SOURCE_BLOCKED);
        history::record(host,level,from.pos,dial,history::SOURCE_BLOCKED);
        if let Some(text)=blocked.translated(){
            origin.translated(host,level,text);
            return Err(crate::transporter::panel::DELIVERED);
        }
        return Err(blocked.message);
    }
    if coordinates::reserved(level.dimension_id(),from.pos){return Err("Transport rings are busy")}
    let id=match dial{
        Destination::Coordinates(target)=>return coordinates::begin(host,level,origin,from.pos,target,player),
        Destination::Id(id)=>id,
    };
    let Some((dimension,target))=by_id(&id)else{
        let feedback=history::NO_ID;
        history::record(host,level,from.pos,dial,feedback);
        if let Some(text) = Failure::feedback("Unknown transport rings",feedback).translated() {
            origin.translated(host,level,text);
            return Err(crate::transporter::panel::DELIVERED)
        }
        return Err("Unknown transport rings");
    };
    loading::begin(host,level,origin,from.pos,&dimension,target,id,dial,player)
}

fn start_loaded(host: &mut dyn ServerHost, level: LevelRef, origin: Origin, source_pos: Pos, destination: LevelRef, target: Pos, id: &identity::Id, dial: Destination) -> Result<(), &'static str> {
    let result = activate_loaded(host,level,origin,source_pos,destination,target,id);
    let report = result.as_ref().err().and_then(Failure::translated);
    let result = history::completed(host,level,source_pos,dial,result);
    if let Some(text) = report {
        origin.translated(host,level,text);
        return Err(crate::transporter::panel::DELIVERED)
    }
    result
}

fn activate_loaded(host: &mut dyn ServerHost, level: LevelRef, origin: Origin, source_pos: Pos, destination: LevelRef, target: Pos, id: &identity::Id) -> Result<i32, Failure> {
    if by_id(id) != Some((destination.dimension_id().to_owned(),target)) {return Err("Target transport rings have changed".into())}
    let from = origin.endpoint(host,level).filter(|e| e.pos == source_pos).ok_or("Linked transport rings have changed")?;
    let entity = host.block_entity(destination,target).ok_or("Target transport rings are not loaded")?;
    let data = entity.data(host).ok_or("Cannot read target transport rings")?;
    if !matches!(data.get(&source::ID_TAG.into()),Some(Tag::IntArray(current)) if current.as_slice()==id) {
        return Err("Target transport rings have changed".into())
    }
    let to = endpoint(host,destination,target).ok_or("Target transport rings unavailable")?;
    if Rules::network_restricted(from.restricted || to.restricted,from.networks.is_disjoint(&to.networks)) {
        return Err(Failure::feedback("Transport ring network is restricted", if from.restricted {history::SOURCE_RESTRICTED} else {history::TARGET_RESTRICTED}))
    }
    let pair = crate::ring_travel::prepare(host,level,from.pos,destination,to.pos)?;
    let route = history::route_type(level == destination, || {
        crate::universe::route_dimension(level.dimension_id()).zip(crate::universe::route_dimension(destination.dimension_id()))
    });
    let (distance, surcharge, feedback) = if route == Rules::DIMENSIONAL {
        (distance_squared(from.pos,to.pos).sqrt(), 0, history::SUCCESS)
    } else {
        if route != Rules::SYSTEM_WIDE {
            return Err(Failure::feedback("No interstellar ring route",history::NO_INTERSTELLAR));
        }
        if !from.interdimensional { return Err(Failure::feedback("Sending rings cannot transport between dimensions",history::SOURCE_NO_INTERDIMENSIONAL)); }
        if !to.interdimensional { return Err(Failure::feedback("Receiving rings cannot transport between dimensions",history::TARGET_NO_INTERDIMENSIONAL)); }
        let scale_a = level.dimension_type(host).ok_or("Unknown sending dimension scale")?.coordinate_scale;
        let scale_b = destination.dimension_type(host).ok_or("Unknown receiving dimension scale")?.coordinate_scale;
        let [ax,ay,az] = from.pos.map(|n| f64::from(n)+0.5);
        let [bx,by,bz] = to.pos.map(|n| f64::from(n)+0.5);
        let distance = crate::wormhole_rules::WormholeRules::distance_across_dimensions_sqr(scale_a,scale_b,ax,ay,az,bx,by,bz).sqrt();
        (distance, source::DIMENSION_COST, history::SYSTEM_SUCCESS)
    };
    host.transaction(|host,_| {
        if source::REQUIRE_ENERGY {
            for (world,endpoint,reason,feedback) in [(level,&from,"Not enough power",history::SOURCE_POWER),(destination,&to,"Not enough power in target transport rings",history::TARGET_POWER)] {
                let movement = Rules::distance_energy_cost(distance,source::DISTANCE_COST,endpoint.efficiency);
                let cost = Rules::total_energy_cost(source::BASE_COST,movement,surcharge);
                if endpoint.energy < cost { return Err(Failure::feedback(reason,feedback).with_cost(cost)) }
                if cost == 0 { continue; }
                let rings = crate::ring_energy::at(host, world, endpoint.pos).ok_or("Transport rings unavailable")?;
                rings.charge_exact(host, cost).map_err(|_| "Cannot debit transport rings")?;
            }
        }
        pair.start(host)
    }).map(|()|feedback)
}

