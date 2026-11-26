use std::collections::{BTreeMap, HashMap};
use std::fmt::Write as _;
use std::sync::{Arc, Mutex};

use mod_api::{Compound, ConfigFileError, ConfigPath, Identifier, LevelRef, RandomSource, ServerHost, Tag, HostTransaction};

use crate::address::{Address, AddressKind};
use crate::milky_way::{self, Pos};
use crate::milky_way_generated::{GATE_ADDRESS_LENGTH, GATE_ADDRESS_LIMIT, GATE_ADDRESS_TAG};
use crate::{generated_gate_links, universe};

const FILE: &str = "stargates.tsv";
#[path = "gate_priority.rs"]
mod priority;
#[path="gate_dhd_energy_link.rs"] mod dhd_link;
pub(crate) use priority::Preference;

const FORMAT: &str = "sgjourney-stargates-v4";
const V3: &str = "sgjourney-stargates-v3";
const V2: &str = "sgjourney-stargates-v2";
const LEGACY_FORMAT: &str = "sgjourney-stargates-v1";
const VALIDATE_INTERVAL: i64 = 20;

#[derive(Clone, Eq, PartialEq)]
pub(crate) struct GateLocation {
    pub(crate) dimension: String,
    pub(crate) pos: Pos,
}

#[derive(Default)]
struct Index {
    by_location: BTreeMap<String, BTreeMap<Pos, Address>>,
    by_address: HashMap<Address, GateLocation>,
    primary_by_region: BTreeMap<String, Address>,
    preferences: HashMap<Address, Preference>,
    observed_generated_primaries: std::collections::HashSet<Address>,
    dirty: bool,
}

impl Index {
    fn address(&self, dimension: &str, pos: Pos) -> Option<&Address> {
        self.by_location.get(dimension)?.get(&pos)
    }

    fn insert(&mut self, dimension: &str, pos: Pos, address: Address) {
        let location = GateLocation { dimension: dimension.to_owned(), pos };
        let gates = self.by_location.entry(dimension.to_owned()).or_default();
        if let Some(previous) = gates.insert(pos, address.clone()) {
            self.by_address.remove(&previous);
            self.preferences.remove(&previous);
            self.observed_generated_primaries.remove(&previous);
        }
        self.by_address.insert(address, location);
        self.dirty = true;
    }

    fn remove(&mut self, dimension: &str, pos: Pos) {
        if let Some(address) = self.by_location.get_mut(dimension).and_then(|gates| gates.remove(&pos)) {
            self.by_address.remove(&address);
            self.preferences.remove(&address);
            self.observed_generated_primaries.remove(&address);
            self.dirty = true;
        }
    }

    fn set_preference(&mut self, address: &Address, preference: Preference) {
        if self.preferences.get(address) != Some(&preference) {
            self.preferences.insert(address.clone(), preference);
            self.dirty = true;
        }
    }

    fn remember_primary(&mut self, region: &str, address: &Address) {
        let std::collections::btree_map::Entry::Vacant(entry) = self.primary_by_region.entry(region.to_owned()) else {
            return;
        };
        entry.insert(address.clone());
        self.dirty = true;
    }

    fn encode(&self) -> String {
        let mut data = format!("{FORMAT}\n");
        for (dimension, gates) in &self.by_location {
            for (&[x, y, z], address) in gates {
                let preference = self.preferences.get(address).cloned().unwrap_or_default();
                let networks = preference.networks.iter().map(i32::to_string).collect::<Vec<_>>().join(",");
                let _ = writeln!(data, "{dimension}\t{x}\t{y}\t{z}\t{address}\t{}\t{}\t{}\t{networks}\t{}",
                    preference.panel, preference.opened, preference.restricted, preference.family);
            }
        }
        for (region, address) in &self.primary_by_region {
            let _ = writeln!(data, "primary\t{region}\t{address}");
        }
        data
    }

    fn decode(bytes: &[u8]) -> Result<Self, String> {
        let text = std::str::from_utf8(bytes).map_err(|error| format!("invalid UTF-8: {error}"))?;
        let mut lines = text.lines();
        let (has_primaries, has_preferences, has_family) = match lines.next() {
            Some(FORMAT) => (true, true, true),
            Some(V3) => (true, true, false),
            Some(V2) => (true, false, false),
            Some(LEGACY_FORMAT) => (false, false, false),
            _ => return Err("unsupported registry format".into()),
        };
        let mut index = Self::default();
        for (line_number, line) in lines.enumerate() {
            let error = || format!("invalid or duplicate gate on line {}", line_number + 2);
            let mut fields = line.split('\t');
            let dimension = fields.next().ok_or_else(error)?;
            if has_primaries && dimension == "primary" {
                let region = fields.next().ok_or_else(error)?;
                let address = fields.next().and_then(|value| Address::parse(value).ok())
                    .filter(|a| a.kind() == AddressKind::NineChevron).ok_or_else(error)?;
                if !Identifier::parse(region).is_ok_and(|id| id.to_string() == region)
                    || fields.next().is_some() || index.primary_by_region.contains_key(region)
                {
                    return Err(error());
                }
                index.remember_primary(&region, &address);
                continue;
            }
            if !Identifier::parse(dimension).is_ok_and(|id| id.to_string() == dimension) {
                return Err(error());
            }
            let mut coordinate = || fields.next().and_then(|field| field.parse::<i32>().ok()).ok_or_else(error);
            let pos = [coordinate()?, coordinate()?, coordinate()?];
            let address = fields.next()
                .and_then(|value| Address::parse(value).ok())
                .and_then(full_address)
                .ok_or_else(error)?;
            let preference = if has_preferences {
                let panel = fields.next().and_then(|s| s.parse().ok()).ok_or_else(error)?;
                let opened = fields.next().and_then(|s| s.parse().ok()).ok_or_else(error)?;
                let restricted = fields.next().and_then(|s| s.parse().ok()).ok_or_else(error)?;
                let networks = fields.next().ok_or_else(error)?;
                let networks = if networks.is_empty() {
                    Default::default()
                } else {
                    networks.split(',').map(str::parse).collect::<Result<_, _>>().map_err(|_| error())?
                };
                let family = if has_family { fields.next().ok_or_else(error)? } else { milky_way::BASE };
                if !Identifier::parse(family).is_ok_and(|id| id.to_string() == family) { return Err(error()); }
                Preference { panel, opened, restricted, networks, family: family.into() }
            } else { Preference::default() };
            if fields.next().is_some() || index.address(dimension, pos).is_some()
                || index.by_address.contains_key(&address)
            {
                return Err(error());
            }
            index.insert(dimension, pos, address.clone());
            index.set_preference(&address, preference);
        }
        index.dirty = false;
        Ok(index)
    }
}

fn source_site<'a>(block: &str, data: &'a Compound) -> Option<&'a Compound> {
    if block != "sgjourney:universe_stargate" { return None; }
    let Tag::Compound(site) = data.get(&"sgjourney:generated_gate".into())? else { return None; };
    if !matches!(site.get(&"structure".into()),Some(Tag::String(id)) if id.to_string_lossy()=="sgjourney:stargate/universe/destiny") {
        return None;
    }
    Some(site)
}

pub(crate) fn prepare_site_address(block: &str, data: &mut Compound, next_seed: impl FnOnce() -> i64) {
    apply_structure_address(block, data, universe::settings().randomize_addresses, next_seed)
}

fn apply_structure_address(block: &str, data: &mut Compound, randomize_addresses: bool, next_seed: impl FnOnce() -> i64) {
    let Some(site) = source_site(block, data) else { return; };
    let Some(Tag::IntArray(original)) = site.get(&"requested_address".into()) else { return; };
    let Some(fixed) = Address::from_symbols(original).ok().and_then(full_address) else { return; };
    let randomize = matches!(site.get(&"randomizable".into()), Some(Tag::Byte(1))) && randomize_addresses;
    let address = if randomize {
        let Some(value) = Address::random(0, GATE_ADDRESS_LENGTH, GATE_ADDRESS_LIMIT as u8, next_seed()) else { return; };
        value.with_point_of_origin()
    } else { fixed };
    if let Some(Tag::Compound(marker)) = data.get_mut(&"sgjourney:generated_gate".into()) {
        marker.insert("generation_address".into(),Tag::IntArray(address.symbols().iter().copied().map(i32::from).collect()));
    }
    // The structure modifier supersedes any legacy address in this newly placed template.
    data.remove(&GATE_ADDRESS_TAG.into());
}

fn existing_or_site_address(index: &Index, previous: Option<&Address>, saved: Option<&[i32]>, block: &str, data: &Compound) -> Option<Address> {
    let free = |values: &[i32]| Address::from_symbols(values).ok().and_then(full_address)
        .filter(|address| !index.by_address.contains_key(address));
    saved.and_then(free).or_else(|| previous.cloned()).or_else(|| {
        if saved.is_some_and(|value| !value.is_empty()) { return None; }
        let Tag::IntArray(values) = source_site(block, data)?.get(&"generation_address".into())? else { return None; };
        free(values)
    })
}

fn full_address(address: Address) -> Option<Address> {
    let address = address.with_point_of_origin();
    (address.kind() == AddressKind::NineChevron && address.can_be_dialed()).then_some(address)
}

pub(crate) fn has_address(host: &dyn ServerHost, level: LevelRef, pos: Pos, address: &Address) -> bool {
    let Some(data) = host.block_entity(level, pos).and_then(|entity| entity.data(host)) else { return false };
    let Some(Tag::IntArray(symbols)) = data.get(&GATE_ADDRESS_TAG.into()) else { return false };
    Address::from_symbols(symbols).ok().and_then(full_address).as_ref() == Some(address)
}

#[derive(Clone, Default)]
pub(crate) struct GateRegistry(Arc<Mutex<Option<Index>>>);

#[derive(Clone, Copy, Debug)]
pub(crate) enum RestrictedEndpoint { Source, Target }

impl GateRegistry {
    pub(crate) fn load(&self, host: &dyn ServerHost) {
        let path = ConfigPath::new(FILE).expect("valid registry filename");
        let loaded = match host.world_data_files().read(&path) {
            Ok(bytes) => Index::decode(&bytes),
            Err(ConfigFileError::NotFound) => Ok(Index::default()),
            Err(error) => Err(format!("{error:?}")),
        };
        if let Ok(mut registry) = self.0.lock() {
            *registry = match loaded {
                Ok(index) => Some(index),
                Err(error) => {
                    eprintln!("[StargateJourney] Stargate registry was left untouched: {error}");
                    None
                }
            };
        }
    }

    pub(crate) fn save(&self, host: &dyn ServerHost) {
        let Ok(mut registry) = self.0.lock() else { return };
        let Some(index) = registry.as_mut().filter(|index| index.dirty) else { return };
        let path = ConfigPath::new(FILE).expect("valid registry filename");
        match host.world_data_files().write(&path, index.encode().as_bytes()) {
            Ok(()) => index.dirty = false,
            Err(error) => eprintln!("[StargateJourney] Could not save the Stargate registry: {error:?}"),
        }
    }

    pub(crate) fn clear(&self) {
        if let Ok(mut registry) = self.0.lock() {
            *registry = None;
        }
    }

    pub(crate) fn address(&self, dimension: &str, pos: Pos) -> Option<Address> {
        self.0.lock().ok()?.as_ref()?.address(dimension, pos).cloned()
    }

    pub(crate) fn by_address(&self, address: &Address) -> Option<GateLocation> {
        self.0.lock().ok()?.as_ref()?.by_address.get(address).cloned()
    }

    pub(crate) fn set_primary_for_command(&self, host:&dyn ServerHost,region:&str, value:Option<Address>)->bool {
        let Ok(mut guard)=self.0.lock() else { return false };
        let Some(index)=guard.as_mut() else { return false };
        let allocated=index.by_location.keys().any(|d|universe::route_dimension(d).is_some_and(|r| r.id==region));
        let valid=value.as_ref().is_none_or(|address|address.kind()==AddressKind::NineChevron);
        let repeated=value.as_ref().is_some_and(|address|index.primary_by_region.get(region)==Some(address));
        if !crate::gate_admin::can_set_primary(allocated,valid,repeated){return false}
        let previous=if let Some(address)=value{index.primary_by_region.insert(region.to_owned(),address)}
            else{index.primary_by_region.remove(region)};
        let path=ConfigPath::new(FILE).expect("valid registry filename");
        if let Err(error)=host.world_data_files().write(&path,index.encode().as_bytes()){
            if let Some(address)=previous{index.primary_by_region.insert(region.to_owned(),address);}
            else{index.primary_by_region.remove(region);}
            eprintln!("[StargateJourney] Could not save primary address: {error:?}");
            return false
        }
        index.dirty=false;
        true
    }

    pub(crate) fn primary_address(&self, region: &str) -> Option<Address> {
        self.0.lock().ok()?.as_ref()?.primary_by_region.get(region).cloned()
    }

    pub(crate) fn preference(&self, address: &Address) -> Preference {
        self.0.lock().ok().and_then(|r| r.as_ref()?.preferences.get(address).cloned()).unwrap_or_default()
    }

    /// Java tests the sending endpoint before dispatching tryConnect on the receiver.
    pub(crate) fn restricted_endpoint(&self, source: &Address, target: &Address) -> Option<RestrictedEndpoint> {
        let source = self.preference(source);
        let target = self.preference(target);
        if source.denies(&target) { Some(RestrictedEndpoint::Source) }
        else if target.denies(&source) { Some(RestrictedEndpoint::Target) }
        else { None }
    }

    pub(crate) fn attach_dhd(&self, host: &mut dyn ServerHost, level: LevelRef, base: Pos, panel: Pos) {
        let Some(entity) = host.block_entity(level, base) else { return };
        let Some(controller) = host.block_entity(level, panel) else { return };
        let Some(mut data) = entity.data(host) else { return };
        let Some(panel_data) = controller.data(host) else { return };
        let panel_tag = Tag::IntArray(panel.to_vec());
        let base_tag = Tag::IntArray(base.to_vec());
        let update_gate = data.get(&priority::PANEL_TAG.into()) != Some(&panel_tag);
        let update_panel = panel_data.get(&priority::BASE_TAG.into()) != Some(&base_tag);
        if update_gate || update_panel {
            let written: Result<(), ()> = host.transaction(|host, _| {
                if update_gate && !matches!(entity.merge_data(host, Compound::from([
                    (priority::PANEL_TAG.into(), panel_tag.clone())])), Ok(true)) { return Err(()) }
                if update_panel && !matches!(controller.merge_data(host, Compound::from([
                    (priority::BASE_TAG.into(), base_tag.clone())])), Ok(true)) { return Err(()) }
                Ok(())
            });
            if written.is_err() { return }
            data.insert(priority::PANEL_TAG.into(), panel_tag);
        }
        self.refresh(host, level, base, &data);
    }

    fn refresh(&self, host: &dyn ServerHost, level: LevelRef, pos: Pos, nbt: &Compound) {
        let Ok(mut state) = self.0.lock() else { return };
        let Some(index) = state.as_mut() else { return };
        if let Some(address) = index.address(level.dimension_id(), pos).cloned() {
            let snapshot = Preference::observe(host, level, pos, nbt, index.preferences.get(&address));
            index.set_preference(&address, snapshot);
        }
    }

    pub(crate) fn debug_gates(&self) -> Option<Vec<(String,Pos,Address)>> {
        let registry = self.0.lock().ok()?;
        Some(registry.as_ref()?.by_location.iter().flat_map(|(dim, gates)| gates.iter().map(move |(&pos, address)|
            (dim.clone(), pos, address.clone()))).collect())
    }

    pub(crate) fn listed_dimensions(&self) -> Vec<String> {
        let Ok(registry) = self.0.lock() else { return Vec::new() };
        let Some(index) = registry.as_ref() else { return Vec::new() };
        index.by_location.iter().filter(|(_, gates)| !gates.is_empty()).map(|(id, _)| id.clone()).collect()
    }

    pub(crate) fn list(&self, dimension: &str) -> Option<Vec<(Pos, Address)>> {
        let registry = self.0.lock().ok()?;
        let index = registry.as_ref()?;
        Some(index.by_location.get(dimension).into_iter().flatten()
            .map(|(&pos, address)| (pos, address.clone()))
            .collect())
    }

    pub(crate) fn forget(&self, dimension: &str, pos: Pos) {
        if let Ok(mut registry) = self.0.lock() && let Some(index) = registry.as_mut() {
            index.remove(dimension, pos);
        }
    }

    pub(crate) fn reconcile(&self, host: &dyn ServerHost, level: LevelRef) {
        if !level.game_time(host).is_some_and(|tick| tick.rem_euclid(VALIDATE_INTERVAL) == 0) {
            return;
        }
        let dimension = level.dimension_id();
        let Ok(mut registry) = self.0.lock() else { return };
        let Some(index) = registry.as_mut() else { return };
        // An unavailable chunk is not evidence that a gate was destroyed.
        let stale: Vec<_> = index.by_location.get(dimension).into_iter().flat_map(|gates| gates.keys())
            .copied().filter(|&pos| {
                let family = index.address(dimension,pos).and_then(|addr| index.preferences.get(addr))
                    .map_or(milky_way::BASE, |p| p.family.as_str());
                milky_way::families::integrity(host, level, pos, family) == Some(false)
            }).collect();
        for pos in stale {
            index.remove(dimension, pos);
        }
    }

    pub(crate) fn observe_family(&self, host: &mut dyn ServerHost, level: LevelRef, pos: Pos) {
        let entity = host.block_entity(level, pos);
        let mut data = entity.and_then(|e| e.data(host)).unwrap_or_default();
        if self.remember(host, level, pos, &mut data) && let Some(entity) = entity
            && let Some(address) = data.remove(&GATE_ADDRESS_TAG.into()) {
            let _ = entity.merge_data(host, Compound::from([(GATE_ADDRESS_TAG.into(),address)]));
        }
    }

    pub(crate) fn remember(
        &self, host: &mut dyn ServerHost, level: LevelRef, pos: Pos, nbt: &mut Compound,
    ) -> bool {
        let dimension = level.dimension_id();
        if level.game_time(host).is_some_and(|tick| tick.rem_euclid(VALIDATE_INTERVAL) == 0) {
            self.refresh(host, level, pos, nbt);
        }
        let tag = nbt.get(&GATE_ADDRESS_TAG.into());
        let saved_symbols = match tag {
            Some(Tag::IntArray(symbols)) => Some(symbols.as_slice()),
            _ => None,
        };
        let Ok(mut registry) = self.0.lock() else { return false };
        let Some(index) = registry.as_mut() else { return false };
        let previous = index.address(dimension, pos);
        if previous.zip(saved_symbols).is_some_and(|(address, symbols)| {
            address.symbols().iter().copied().map(i32::from).eq(symbols.iter().copied())
        }) {
            if let Some(address) = previous.cloned()
                && let Some(region) = generated_primary_region(dimension, nbt)
            {
                if index.observed_generated_primaries.insert(address.clone()){index.remember_primary(&region,&address);}
            }
            return false;
        }
        let Some(profile) = level.block_state(host,pos).and_then(|s| host.block_state_string(s))
            .and_then(|s| universe::gate_profile(s.split('[').next()?)) else { return false };
        if milky_way::families::integrity(host, level, pos, profile.block) != Some(true) {
            return false;
        }
        let recorded = existing_or_site_address(index, previous, saved_symbols, profile.block, nbt);
        let address = recorded.or_else(|| {
            level.with_random(host, |random| {
                loop {
                    let address = Address::random(0, GATE_ADDRESS_LENGTH, GATE_ADDRESS_LIMIT as u8, random.next_long())?
                        .with_point_of_origin();
                    if !index.by_address.contains_key(&address) {
                        return Some(address);
                    }
                }
            }).flatten()
        });
        let Some(address) = address else { return false };
        if previous != Some(&address) {
            index.insert(dimension, pos, address.clone());
            index.set_preference(&address, Preference::observe(host, level, pos, nbt, None));
        }
        if let Some(region) = generated_primary_region(dimension, nbt) {
            if index.observed_generated_primaries.insert(address.clone()){index.remember_primary(&region,&address);}
        }
        let symbols: Vec<_> = address.symbols().iter().copied().map(i32::from).collect();
        if saved_symbols == Some(symbols.as_slice()) {
            return false;
        }
        nbt.insert(GATE_ADDRESS_TAG.into(), Tag::IntArray(symbols));
        true
    }
}

fn generated_primary_region(dimension: &str, nbt: &Compound) -> Option<String> {
    if !generated_gate_links::is_primary(nbt) {
        return None;
    }
    universe::route_dimension(dimension).map(|region| region.id)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn world_registry_round_trip_and_remove() {
        let first = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let second = Address::parse("9-10-11-12-13-14-15-16-0").unwrap();
        let mut seeded = Index::default();
        seeded.insert("minecraft:overworld", [0, 0, 0], first.clone());
        seeded.insert("minecraft:the_nether", [0, 0, 0], second.clone());

        let mut saved = Index::decode(seeded.encode().as_bytes()).unwrap();
        assert_eq!(saved.encode(), seeded.encode());
        assert!(!saved.dirty);
        assert_eq!(saved.by_address[&second].dimension, "minecraft:the_nether");
        assert_eq!(saved.by_address[&second].pos, [0, 0, 0]);
        saved.remove("minecraft:the_nether", [0, 0, 0]);
        assert!(!saved.by_address.contains_key(&second));
        assert!(saved.by_address.contains_key(&first));
        assert!(saved.dirty);
    }

    #[test]
    fn preferences_survive_unload_and_older_records_use_original_defaults() {
        let address = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let v2 = format!("{V2}\nminecraft:overworld\t0\t0\t0\t{address}\n");
        let mut index = Index::decode(v2.as_bytes()).unwrap();
        assert_eq!(index.preferences[&address], Preference::default());
        let rank = Preference { family: "sgjourney:pegasus_stargate".into(), panel: true, opened: 17, restricted: true, networks: [42, 64].into() };
        index.set_preference(&address, rank.clone());
        let saved = Index::decode(index.encode().as_bytes()).unwrap();
        assert_eq!(saved.preferences[&address], rank);
        assert!(saved.preferences[&address].can_open_wormhole());
        assert!(!Preference{family:"sgjourney:missing_gate".into(),..rank.clone()}.can_open_wormhole());
        assert!(Preference::default().can_open_wormhole());
        assert!(rank.denies(&Preference::default()));
    }

    #[test]
    fn placed_site_honors_address_modifier_once_without_stealing_registered_addresses() {
        let block = "sgjourney:universe_stargate";
        let id = "sgjourney:stargate/universe/destiny";
        let symbols = vec![5,16,20,30,34,23,4,13,0];
        let expected = Address::from_symbols(&symbols).unwrap();
        let make = || Compound::from([("sgjourney:generated_gate".into(),Tag::Compound(Compound::from([
            ("structure".into(),Tag::String(id.into())),("requested_address".into(),Tag::IntArray(symbols.clone())),
            ("randomizable".into(),Tag::Byte(1)),
        ])))]);
        let mut index=Index::default();
        let mut data=make();
        apply_structure_address(block,&mut data,false,|| panic!("fixed modifier consumed RNG"));
        assert_eq!(existing_or_site_address(&index,None,None,block,&data),Some(expected.clone()));
        let imported = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let imported_symbols:Vec<_> = imported.symbols().iter().copied().map(i32::from).collect();
        assert_eq!(existing_or_site_address(&index,None,Some(&imported_symbols),block,&data),Some(imported.clone()));
        assert_eq!(existing_or_site_address(&index,Some(&imported),None,block,&data),Some(imported.clone()));
        index.insert("example:other",[0,0,0],expected);
        assert_eq!(existing_or_site_address(&index,None,None,block,&data),None);
        let mut random=make();
        apply_structure_address(block,&mut random,true,|| 443);
        assert_eq!(existing_or_site_address(&index,None,None,block,&random),
            Some(Address::random(0,GATE_ADDRESS_LENGTH,GATE_ADDRESS_LIMIT as u8,443).unwrap().with_point_of_origin()));
        assert_eq!(existing_or_site_address(&index,None,None,"sgjourney:classic_stargate",&random),None);
    }

    #[test]
    fn old_v3_registry_keeps_milky_way_capabilities_and_network_override() {
        let address = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let v3 = format!("{V3}\nsgjourney:abydos\t1\t2\t3\t{address}\tfalse\t3\ttrue\t12\n");
        let index = Index::decode(v3.as_bytes()).unwrap();
        let rank=&index.preferences[&address];
        assert_eq!(rank.family, milky_way::BASE);
        assert_eq!(rank.networks, [12].into());
        assert_eq!(rank.opened,3);
        assert!(rank.restricted);
    }

    #[test]
    fn preserves_an_explicit_empty_network_set_in_an_imported_registry() {
        let address = Address::parse("1-2-3-4-5-6-7-8-0").unwrap();
        let data = format!("{FORMAT}\nsgjourney:abydos\t-20\t65\t15\t{address}\ttrue\t7\ttrue\t\tsgjourney:universe_stargate\n");
        let index = Index::decode(data.as_bytes()).unwrap();
        assert!(index.preferences[&address].restricted);
        assert!(index.preferences[&address].networks.is_empty());
        assert_eq!(index.encode(), data);
    }

    #[test]
    fn conflicting_saved_addresses_are_rejected_across_dimensions() {
        let data = format!("{V2}\nminecraft:overworld\t0\t0\t0\t-1-2-3-4-5-6-7-8-0-\n\
                            minecraft:the_nether\t0\t0\t0\t-1-2-3-4-5-6-7-8-\n");
        assert!(Index::decode(data.as_bytes()).is_err());
    }

    #[test]
    fn a_legacy_registry_preserves_the_first_generated_primary_after_reload() {
        let data = format!("{LEGACY_FORMAT}\nsgjourney:abydos\t0\t70\t0\t-1-2-3-4-5-6-7-8-0-\n");
        let mut index = Index::decode(data.as_bytes()).unwrap();
        let original = index.address("sgjourney:abydos", [0, 70, 0]).unwrap().clone();
        let other = Address::parse("9-10-11-12-13-14-15-16-0").unwrap();
        index.remember_primary("sgjourney:abydos", &original);
        index.remember_primary("sgjourney:abydos", &other);
        index.remove("sgjourney:abydos", [0, 70, 0]);
        let restored = Index::decode(index.encode().as_bytes()).unwrap();
        assert_eq!(restored.primary_by_region.get("sgjourney:abydos"), Some(&original));
        assert!(!restored.by_address.contains_key(&original));
    }
}
