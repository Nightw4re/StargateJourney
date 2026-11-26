//! Apply the original BuddingUnityBlock.randomTick to generated space locations.
use std::collections::BTreeMap;
use std::io;
use std::sync::{Arc, Mutex, RwLock};
use mod_api::{AddServerReloadListenersEvent, BlockPart, BlockUpdateFlags, FileToIdConverter, Flow,
              FluidKey, Identifier, LevelWriteHost, PackType, RandomSource, RandomTickEvent, Registrar,
              ReloadApply, ReloadResourceError, ServerHost, ServerReloadContext, ServerReloadListener};
use mod_api::serde_json::{self, Value};
include!("unity_growth_generated.rs");

struct LocationCache {
    growth: BTreeMap<String, (bool, f64)>,
    active: Option<Arc<SpaceLocations>>,
}

static CACHE: Mutex<LocationCache> = Mutex::new(LocationCache { growth: BTreeMap::new(), active: None });

#[derive(Debug, Eq, PartialEq)]
pub(crate) enum AddressRegionBinding {
    StockOrSaved,
    SavedOnly,
    Override(Option<String>),
}

struct LocationGrowth {
    grow: bool,
    gravity: f64,
    prefix: Option<String>,
    preload: Vec<String>,
    address_table: bool,
    in_network: bool,
    glyphs: SpaceGlyphs,
    region: Option<String>,
    generate_region: bool,
}

#[derive(Clone, Debug, Default, Eq, PartialEq)]
pub(crate) struct SpaceGlyphs {
    pub(crate) origin: Option<String>,
    pub(crate) symbols: Option<String>,
    pub(crate) origin_table: Option<String>,
}

pub(crate) fn space_id(raw: &str) -> Option<String> {
    // Java ResourceLocation defaults the namespace and permits empty components.
    let (namespace, path) = raw.split_once(':').unwrap_or(("", raw));
    let common = |c: u8| c.is_ascii_lowercase() || c.is_ascii_digit() || b"._-".contains(&c);
    if !namespace.bytes().all(common) || !path.bytes().all(|c| common(c) || c == b'/') {
        return None;
    }
    let namespace = if namespace.is_empty() { "minecraft" } else { namespace };
    Some(format!("{namespace}:{path}"))
}

fn pack_location(bytes: &[u8]) -> Option<LocationGrowth> {
    let data: Value = serde_json::from_slice(bytes).ok()?;
    let fields = data.as_object()?;
    // DFU JsonOps.getMap hides JSON null members from optionalFieldOf.
    let optional = |key: &str| fields.get(key).filter(|value| !value.is_null());
    let grow = match optional(UNITY_FIELD) {
        Some(flag) => flag.as_bool()?,
        None => DEFAULT_GROWS_IN_PACK,
    };
    let address_table = match optional(ADDRESS_TABLE_FIELD) {
        Some(flag) => flag.as_bool()?,
        None => DEFAULT_ADDRESS_TABLE_IN_PACK,
    };
    let in_network = match optional(NETWORK_FIELD) {
        Some(flag) => flag.as_bool()?,
        None => DEFAULT_NETWORK_IN_PACK,
    };
    let resource_key = |key| match optional(key) {
        Some(value) => Some(Some(space_id(value.as_str()?)?)),
        None => Some(None),
    };
    let glyphs = SpaceGlyphs {
        origin: resource_key(ORIGIN_FIELD)?,
        symbols: resource_key(SYMBOLS_FIELD)?,
        origin_table: resource_key(ORIGIN_TABLE_FIELD)?,
    };
    let region = resource_key(REGION_FIELD)?;
    let (prefix, generate_region) = match optional(TEMPLATE_FIELD) {
        Some(template) => {
            let generate = template.get(REGION_FLAG_FIELD)?.as_bool()?;
            if let Some(galaxies) = template.get(GALAXIES_FIELD).filter(|v| !v.is_null()) {
                for galaxy in galaxies.as_array()? {
                    // ResourceKey.codec only checks ResourceLocation syntax, not registry membership.
                    space_id(galaxy.as_str()?)?;
                }
            }
            (Some(template.get(PREFIX_FIELD)?.as_str()?.to_owned()), generate)
        }
        None => (None, false),
    };
    let gravity = match optional(GRAVITY_FIELD) {
        Some(value) => value.as_f64().filter(|v| v.is_finite() && *v >= 0.0)?,
        None => DEFAULT_GRAVITY_IN_PACK,
    };
    let mut preload = Vec::new();
    if let Some(tags) = optional(PRELOAD_FIELD) {
        for tag in tags.as_array()? {
            let raw = tag.as_str()?;
            let id = if raw.contains(':') { raw.to_owned() } else { format!("minecraft:{raw}") };
            preload.push(Identifier::parse(&id).ok()?.to_string());
        }
    }
    Some(LocationGrowth { grow, gravity, prefix, preload, address_table, in_network, glyphs, region, generate_region })
}

#[derive(Default)]
struct SpaceLocations(BTreeMap<String, LocationGrowth>);

enum Location<'a> {
    Pack(&'a LocationGrowth),
    Stock(&'a crate::universe::SpaceLocationTemplate),
}

impl Location<'_> {
    fn settings(self) -> (bool, f64) {
        match self {
            Self::Pack(record) => (record.grow, record.gravity),
            Self::Stock(record) => (record.unity_crystals_grow, record.parent_gravity),
        }
    }

    fn preload(self) -> Vec<String> {
        match self {
            Self::Pack(record) => record.preload.clone(),
            Self::Stock(record) => record.preload_stargate_structures.iter().map(|tag| (*tag).to_owned()).collect(),
        }
    }

    fn address_table(self) -> bool {
        match self {
            Self::Pack(record) => record.address_table,
            Self::Stock(record) => record.generate_in_address_tables,
        }
    }

    fn in_network(self) -> bool {
        match self {
            Self::Pack(record) => record.in_network,
            Self::Stock(record) => record.in_stargate_network,
        }
    }

    fn glyphs(self) -> SpaceGlyphs {
        match self {
            Self::Pack(record) => record.glyphs.clone(),
            Self::Stock(record) => SpaceGlyphs {
                origin: record.point_of_origin.map(str::to_owned),
                symbols: record.symbols.map(str::to_owned),
                origin_table: record.point_of_origin_table.map(str::to_owned),
            },
        }
    }
}

impl SpaceLocations {
    fn resolve<'a>(&'a self, dimension: &str, stock: &'a [crate::universe::SpaceLocationTemplate]) -> Option<Location<'a>> {
        if let Some(location) = self.0.get(dimension) { return Some(Location::Pack(location)); }
        if let Some(location) = stock.iter().find(|location| location.id == dimension) {
            return Some(Location::Stock(location));
        }
        let original = stock.iter().filter(|location| !self.0.contains_key(location.id))
            .filter_map(|location| Some((location.pattern.as_ref()?.prefix, Location::Stock(location))));
        let overrides = self.0.values().filter_map(|location| Some((location.prefix.as_deref()?, Location::Pack(location))));
        let matches = original.chain(overrides).filter(|(prefix, _)| dimension.starts_with(*prefix));
        let best = if PREFER_LONGER_PREFIX {
            matches.max_by_key(|(prefix, _)| prefix.len())
        } else {
            matches.min_by_key(|(prefix, _)| prefix.len())
        };
        best.map(|(_, value)| value)
    }

    fn address_region(&self, dimension: &str, stock: &[crate::universe::SpaceLocationTemplate],
                      generate_random_regions: bool) -> AddressRegionBinding {
        use AddressRegionBinding::*;
        let Some(Location::Pack(location)) = self.resolve(dimension, stock) else {return StockOrSaved};
        // A registered dimension uses its explicit region even if that record is also a template.
        if !self.0.contains_key(dimension) && location.generate_region && generate_random_regions {
            return SavedOnly;
        }
        let original = SpaceLocations::default();
        if let Some(Location::Stock(record)) = original.resolve(dimension, stock) {
            if location.region.as_deref() == record.address_region {
                // A bundled record also appears in the effective pack. Keep imported saves
                // compatible when the registry has no different assignment for this dimension.
                return StockOrSaved;
            }
        }
        Override(location.region.clone())
    }

    #[cfg(test)]
    fn settings(&self, dimension: &str, stock: &[crate::universe::SpaceLocationTemplate]) -> (bool, f64) {
        self.resolve(dimension, stock).map(Location::settings).unwrap_or((UNKNOWN_DIMENSION_GROWS, UNKNOWN_GRAVITY))
    }
}

#[derive(Default)]
struct LocationSnapshot(RwLock<Option<Arc<SpaceLocations>>>);

struct LocationReload(Arc<LocationSnapshot>);

fn reload_id() -> Identifier {
    Identifier::parse("sgjourney:unity_space_locations").expect("valid location registry listener ID")
}

impl ServerReloadListener for LocationReload {
    fn prepare(&self, context: &ServerReloadContext) -> Result<Box<dyn ReloadApply>, ReloadResourceError> {
        let mut locations = SpaceLocations::default();
        for file in context.list() {
            let invalid = || ReloadResourceError::new(
                file.clone(), io::Error::new(io::ErrorKind::InvalidData, "Invalid Unity growth SpaceLocation"),
            );
            let content = context.read(file).ok_or_else(invalid)?;
            let location = pack_location(content).ok_or_else(invalid)?;
            locations.0.insert(file.to_string(), location);
        }
        let state = Arc::new(locations);
        let store = self.0.clone();
        Ok(<dyn ReloadApply>::new(move || *store.0.write().unwrap() = Some(state)))
    }
}

pub(crate) fn register_reload(event: &mut AddServerReloadListenersEvent<'_>) {
    crate::universe::register_live_reload(event);
    let store = Arc::new(LocationSnapshot::default());
    let converter = FileToIdConverter::json(SPACE_LOCATION_DIRECTORY).expect("valid SpaceLocation registry directory");
    if let Err(error) = event.listeners.add_retained(
        reload_id(), converter, Arc::new(LocationReload(store.clone())), store,
    ) {
        eprintln!("Stargate Journey SpaceLocation reload listener: {error:?}");
    }
}

fn current_pack(host: &dyn ServerHost) -> Option<Arc<SpaceLocations>> {
    let snapshot = host.reload_resources().retained(&reload_id())?.downcast::<LocationSnapshot>().ok()?;
    snapshot.0.read().ok()?.clone()
}

fn effective<T>(host: &dyn ServerHost, dimension: &str, read: impl Fn(Location<'_>) -> T) -> Option<T> {
    let stock = crate::universe::SPACE_LOCATIONS;
    if let Some(locations) = current_pack(host) {
        return locations.resolve(dimension, stock).map(read);
    }
    let resource = |key| {
        let id = Identifier::parse(&crate::universe::registry_resource(key, SPACE_LOCATION_DIRECTORY)?).ok()?;
        host.resource(PackType::ServerData, &id)
    };
    let fallback = SpaceLocations::default();
    let template = fallback.resolve(dimension, stock);
    let bytes = resource(dimension).or_else(|| match &template {
        Some(Location::Stock(location)) if location.id != dimension => resource(location.id),
        _ => None,
    });
    if let Some(bytes) = bytes {
        let location = pack_location(&bytes)?;
        return Some(read(Location::Pack(&location)));
    }
    template.map(read)
}

fn read_settings(host: &dyn ServerHost, dimension: &str) -> (bool, f64) {
    effective(host, dimension, |location| location.settings()).unwrap_or((UNKNOWN_DIMENSION_GROWS, UNKNOWN_GRAVITY))
}

pub(crate) fn preload_tags(host: &dyn ServerHost, dimension: &str) -> Vec<String> {
    effective(host, dimension, |location| location.preload()).unwrap_or_default()
}

pub(crate) fn address_table(host: &dyn ServerHost, dimension: &str) -> bool {
    effective(host, dimension, |location| location.address_table())
        .unwrap_or(crate::universe::DEFAULT_GENERATED_ADDRESS_TABLE)
}

pub(crate) fn in_stargate_network(host: &dyn ServerHost, dimension: &str) -> bool {
    effective(host, dimension, |location| location.in_network()).unwrap_or(UNKNOWN_IN_NETWORK)
}

pub(crate) fn glyphs(host: &dyn ServerHost, dimension: &str) -> SpaceGlyphs {
    effective(host, dimension, |location| location.glyphs()).unwrap_or_default()
}

pub(crate) fn address_region(dimension: &str) -> AddressRegionBinding {
    let active = CACHE.lock().unwrap().active.clone();
    active.map_or(AddressRegionBinding::StockOrSaved, |locations| {
        locations.address_region(dimension, crate::universe::SPACE_LOCATIONS,
                                 crate::universe::settings().generate_random_address_regions)
    })
}

pub(crate) fn refresh(host: &dyn ServerHost) {
    crate::universe::refresh_live_regions(host);
    let active = current_pack(host);
    let map = host.levels().list_levels().into_iter().map(|level| {
        let dimension = level.dimension_id();
        let settings = match &active {
            Some(locations) => locations.resolve(dimension, crate::universe::SPACE_LOCATIONS)
                .map(Location::settings).unwrap_or((UNKNOWN_DIMENSION_GROWS, UNKNOWN_GRAVITY)),
            None => read_settings(host, dimension),
        };
        (dimension.to_owned(), settings)
    }).collect();
    *CACHE.lock().unwrap() = LocationCache { growth: map, active };
}

pub(crate) fn update(host: &dyn ServerHost, dimension: &str) {
    let settings = read_settings(host, dimension);
    CACHE.lock().unwrap().growth.insert(dimension.to_owned(), settings);
}

pub(crate) fn clear() {
    *CACHE.lock().unwrap() = LocationCache { growth: BTreeMap::new(), active: None };
}

fn location_settings(dimension: &str) -> (bool, f64) {
    let overridden = CACHE.lock().unwrap().growth.get(dimension).copied();
    overridden.unwrap_or_else(|| {
        // A Java prefix template is also registered under its exact resource key.
        crate::universe::SPACE_LOCATIONS.iter().find(|location| location.id == dimension)
            .or_else(|| crate::universe::dimension_template(dimension))
            .map_or((UNKNOWN_DIMENSION_GROWS, UNKNOWN_GRAVITY), |location| (location.unity_crystals_grow, location.parent_gravity))
    })
}

fn allowed(dimension: &str) -> bool { location_settings(dimension).0 }

pub(crate) fn parent_gravity(dimension: &str) -> f64 { location_settings(dimension).1 }

// Minecraft Direction.values() declaration order.
const DIRECTIONS: [(&str, [i32; 3]); 6] = [
    ("down", [0,-1,0]), ("up", [0,1,0]), ("north", [0,0,-1]),
    ("south", [0,0,1]), ("west", [-1,0,0]), ("east", [1,0,0]),
];

fn next_stage(state: &str, facing: &str, water_amount: u8) -> Option<&'static str> {
    let (id, properties) = state.split_once('[').unwrap_or((state, ""));
    if matches!(id, "minecraft:air" | "minecraft:cave_air" | "minecraft:void_air")
        || (id == "minecraft:water" && water_amount == WATER_AMOUNT) {
        return STAGES.first().copied();
    }
    let next = STAGES.windows(2).find(|pair| pair[0] == id)?[1];
    let same_facing = properties.trim_end_matches(']').split(',')
        .any(|p| p.split_once('=') == Some(("facing", facing)));
    same_facing.then_some(next)
}

struct Budding { water: FluidKey }

pub(crate) fn register(registrar: &mut dyn Registrar) {
    let water = registrar.fluid_key("minecraft:water");
    for &id in BLOCKS {
        let block = registrar.block_key(id);
        registrar.block_part(block, Budding { water });
    }
}

#[mod_api::horizon_part]
impl BlockPart for Budding {
    fn random_tick(&self, host: &mut dyn LevelWriteHost, e: &mut RandomTickEvent) -> Flow {
        if !allowed(e.dimension.key().id()) { return Flow::Cancel; }
        let Some(mut rng) = host.random() else { return Flow::Cancel };
        let choice = if rng.next_int_bound(CHANCE).ok() == Some(0) {
            rng.next_int_bound(DIRECTIONS.len() as i32).ok()
        } else { None };
        if !host.set_random(rng) { return Flow::Cancel; }
        let Some((direction, [dx,dy,dz])) = choice.map(|i| DIRECTIONS[i as usize]) else { return Flow::Cancel };
        let at = [e.pos.x + dx, e.pos.y + dy, e.pos.z + dz];
        let Some(state) = host.block_state(at).and_then(|state| host.state_string(state)) else { return Flow::Cancel };
        let Some(fluid) = host.fluid_state(at) else { return Flow::Cancel };
        if let Some(next) = next_stage(&state, direction, fluid.amount) {
            let wet = fluid.fluid == self.water;
            if let Some(s) = host.block_state_id(&format!("{next}[facing={direction},waterlogged={wet}]")) {
                host.set_block(at, s, BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS);
            }
        }
        Flow::Cancel
    }
}

#[cfg(test)]
#[test]
fn effective_space_location_uses_the_java_optional_boolean() {
    let grow = |bytes: &[u8]| pack_location(bytes).map(|record| record.grow);
    assert_eq!(grow(b"{}"), Some(DEFAULT_GROWS_IN_PACK));
    assert_eq!(grow(br#"{"unity_crystals_grow":true}"#), Some(true));
    assert_eq!(grow(br#"{"unity_crystals_grow":false}"#), Some(false));
    assert_eq!(grow(br#"{"unity_crystals_grow":1}"#), None);
}

#[cfg(test)]
#[test]
fn registered_space_location_prefixes_include_data_pack_additions_and_replacements() {
    let mut overrides = SpaceLocations::default();
    let growth = |locations: &SpaceLocations, dimension: &str, stock: &[crate::universe::SpaceLocationTemplate]| locations.settings(dimension, stock).0;
    for (key, prefix, grow) in [("test:general", "test:", false), ("test:specific", "test:inner/", true)] {
        overrides.0.insert(key.to_owned(), LocationGrowth { grow, gravity: 0.125, preload: vec![], prefix: Some(prefix.to_owned()), address_table: false, in_network: true, glyphs: SpaceGlyphs::default(), region: None, generate_region: false });
    }
    overrides.0.insert("test:inner/explicit".to_owned(), LocationGrowth { grow: false, gravity: 0.25, preload: vec![], prefix: None, address_table: false, in_network: true, glyphs: SpaceGlyphs::default(), region: None, generate_region: false });
    assert!(!growth(&overrides, "test:outer", &[]));
    assert!(growth(&overrides, "test:inner/other", &[]));
    assert!(!growth(&overrides, "test:inner/explicit", &[]));

    let stock = crate::universe::SPACE_LOCATIONS;
    assert_eq!(overrides.settings("test:inner/other", &[]).1, 0.125);
    assert_eq!(overrides.settings("test:inner/explicit", &[]).1, 0.25);
    assert!(!growth(&overrides, "rftoolsdim:other", stock));
    overrides.0.insert("rftools:rftoolsdim".to_owned(), LocationGrowth {
        grow: false, gravity: 0.0, preload: vec![], prefix: Some("test:new_prefix/".to_owned()), address_table: false, in_network: true, glyphs: SpaceGlyphs::default(), region: None, generate_region: false,
    });
    assert_eq!(growth(&overrides, "rftoolsdim:other", stock), UNKNOWN_DIMENSION_GROWS);
    assert!(!growth(&overrides, "test:new_prefix/other", stock));
}

#[cfg(test)]
#[test]
fn address_table_inclusion_follows_datapack_exact_prefix_and_codec_default() {
    let mut locations = SpaceLocations::default();
    let insert = |locations: &mut SpaceLocations, id: &str, record: Value| {
        locations.0.insert(id.into(), pack_location(&serde_json::to_vec(&record).unwrap()).unwrap());
    };
    let includes = |locations: &SpaceLocations, id: &str| locations.resolve(id, &[])
        .map(Location::address_table).unwrap_or(crate::universe::DEFAULT_GENERATED_ADDRESS_TABLE);
    insert(&mut locations, "test:root", serde_json::json!({
        (TEMPLATE_FIELD): { (PREFIX_FIELD): "test:sub/", (REGION_FLAG_FIELD): false },
        (ADDRESS_TABLE_FIELD): true,
    }));
    insert(&mut locations, "test:sub/hidden", serde_json::json!({ (ADDRESS_TABLE_FIELD): false }));
    insert(&mut locations, "test:sub/default", serde_json::json!({ (ADDRESS_TABLE_FIELD): null }));
    assert!(includes(&locations, "test:sub/new"));
    assert!(!includes(&locations, "test:sub/hidden"));
    assert_eq!(includes(&locations, "test:sub/default"), DEFAULT_ADDRESS_TABLE_IN_PACK);
    assert_eq!(includes(&locations, "test:unmatched"), crate::universe::DEFAULT_GENERATED_ADDRESS_TABLE);
    assert!(pack_location(&serde_json::to_vec(&serde_json::json!({ (ADDRESS_TABLE_FIELD): 1 })).unwrap()).is_none());
}

#[cfg(test)]
#[test]
fn network_and_glyphs_preserve_datapack_replacements_and_inheritance() {
    let parse = |record| pack_location(&serde_json::to_vec(&record).unwrap()).unwrap();
    let mut locations = SpaceLocations::default();
    let stock = crate::universe::SPACE_LOCATIONS;
    locations.0.insert("test:template".into(), parse(serde_json::json!({
        (TEMPLATE_FIELD): { (PREFIX_FIELD): "test:new/", (REGION_FLAG_FIELD): false },
        (NETWORK_FIELD): false,
        (ORIGIN_FIELD): "other:origin",
        (SYMBOLS_FIELD): "symbol_set",
        (ORIGIN_TABLE_FIELD): "other:origins/table",
    })));
    let inherited = locations.resolve("test:new/inherited", stock).unwrap();
    assert!(!inherited.in_network());
    let glyphs = locations.resolve("test:new/inherited", stock).unwrap().glyphs();
    assert_eq!(glyphs, SpaceGlyphs {
        origin: Some("other:origin".into()),
        symbols: Some("minecraft:symbol_set".into()),
        origin_table: Some("other:origins/table".into()),
    });

    locations.0.insert("test:new/exact".into(), parse(serde_json::json!({
        (NETWORK_FIELD): true,
        (SYMBOLS_FIELD): "other:new_symbols",
    })));
    assert!(locations.resolve("test:new/exact", stock).unwrap().in_network());
    assert_eq!(locations.resolve("test:new/exact", stock).unwrap().glyphs(), SpaceGlyphs {
        symbols: Some("other:new_symbols".into()), ..SpaceGlyphs::default()
    });
    assert!(pack_location(&serde_json::to_vec(&serde_json::json!({ (ORIGIN_FIELD): "other:UPPER" })).unwrap()).is_none());
}

#[cfg(test)]
#[test]
fn effective_region_uses_registered_locations_and_generated_template_precedence() {
    use AddressRegionBinding::*;
    let parse = |record| pack_location(&serde_json::to_vec(&record).unwrap()).unwrap();
    let template = serde_json::json!({
        (TEMPLATE_FIELD): { (PREFIX_FIELD): "test:sub/", (REGION_FLAG_FIELD): true },
        (REGION_FIELD): "sgjourney:abydos",
    });
    let mut locations = SpaceLocations::default();
    let stock = crate::universe::SPACE_LOCATIONS;
    locations.0.insert("test:template".into(), parse(template));
    locations.0.insert("test:sub/masked".into(), parse(serde_json::json!({ (REGION_FIELD): null })));
    assert_eq!(locations.address_region("test:template", stock, true), Override(Some("sgjourney:abydos".into())));
    assert_eq!(locations.address_region("test:sub/fresh", stock, true), SavedOnly);
    assert_eq!(locations.address_region("test:sub/fresh", stock, false), Override(Some("sgjourney:abydos".into())));
    assert_eq!(locations.address_region("test:sub/masked", stock, false), Override(None));
    assert_eq!(locations.address_region("elsewhere:world", stock, true), StockOrSaved);
    assert!(pack_location(&serde_json::to_vec(&serde_json::json!({ (REGION_FIELD): "sgjourney:UPPER" })).unwrap()).is_none());
}

#[cfg(test)]
#[test]
fn world_region_cache_replaces_and_retires_snapshots() {
    use AddressRegionBinding::*;
    let publish = |region| {
        let mut locations = SpaceLocations::default();
        let selected = serde_json::json!({(REGION_FIELD): region});
        locations.0.insert("test:changed".into(), pack_location(&serde_json::to_vec(&selected).unwrap()).unwrap());
        let active = Arc::new(locations);
        CACHE.lock().unwrap().active = Some(Arc::clone(&active));
        active
    };
    let first = publish("sgjourney:terra");
    assert_eq!(address_region("test:changed"), Override(Some("sgjourney:terra".into())));
    let _second = publish("sgjourney:abydos");
    assert_eq!(address_region("test:changed"), Override(Some("sgjourney:abydos".into())));
    assert_eq!(first.address_region("test:changed", &[], false), Override(Some("sgjourney:terra".into())));
    clear();
    assert_eq!(address_region("test:changed"), StockOrSaved);
}

#[cfg(test)]
#[test]
fn effective_preload_preserves_order_duplicates_empty_masks_and_replaced_prefixes() {
    let parse = |json: serde_json::Value| pack_location(&serde_json::to_vec(&json).unwrap()).unwrap();
    let mut locations = SpaceLocations::default();
    let custom = |prefix: &str, tags| parse(serde_json::json!({
        (TEMPLATE_FIELD): { (PREFIX_FIELD): prefix, (REGION_FLAG_FIELD): false }, (PRELOAD_FIELD): tags,
    }));
    let tags = |locs: &SpaceLocations, dimension: &str| locs.resolve(dimension, crate::universe::SPACE_LOCATIONS)
        .map(Location::preload).unwrap_or_default();
    locations.0.insert("test:general".into(), custom("test:", vec!["test:general"]));
    locations.0.insert("test:specific".into(), custom("test:sub/", vec!["test:second", "first", "test:second"]));
    assert_eq!(tags(&locations, "test:sub/new"), ["test:second", "minecraft:first", "test:second"]);
    assert_eq!(tags(&locations, "test:general"), ["test:general"]);
    locations.0.insert("test:sub/empty".into(), parse(serde_json::json!({(PRELOAD_FIELD): []})));
    locations.0.insert("test:sub/default".into(), parse(serde_json::json!({})));
    assert!(tags(&locations, "test:sub/empty").is_empty());
    assert!(tags(&locations, "test:sub/default").is_empty());
    assert!(tags(&locations, "missing:new").is_empty());
    locations.0.insert("rftools:rftoolsdim".into(), custom("test:new/", vec!["test:gate"]));
    assert!(locations.resolve("rftoolsdim:old", crate::universe::SPACE_LOCATIONS).is_none());
    assert_eq!(tags(&locations, "test:new/other"), ["test:gate"]);
    let valid = serde_json::json!({(PREFIX_FIELD): "test:", (REGION_FLAG_FIELD): true});
    let accepts = |template: Value| pack_location(&serde_json::to_vec(&serde_json::json!({(TEMPLATE_FIELD): template})).unwrap()).is_some();
    assert!(accepts(valid.clone()));
    assert!(accepts(Value::Null));
    assert!(!accepts(serde_json::json!({(PREFIX_FIELD): "test:"})));
    let mut template = valid.clone();
    template[REGION_FLAG_FIELD] = serde_json::json!("false");
    assert!(!accepts(template));
    for (galaxies, expected) in [
        (serde_json::json!(["unknown:galaxy", "unqualified", ":path", "", "namespace:"]), true),
        (serde_json::json!([]), true), (Value::Null, true), (serde_json::json!({}), false),
        (serde_json::json!([1]), false), (serde_json::json!(["UPPER:CASE"]), false),
    ] {
        let mut template = valid.clone();
        template[GALAXIES_FIELD] = galaxies;
        assert_eq!(accepts(template), expected);
    }
    for bad in [serde_json::json!("test:tag"), serde_json::json!([1]), serde_json::json!(["#test:tag"])] {
        assert!(pack_location(&serde_json::to_vec(&serde_json::json!({(PRELOAD_FIELD): bad})).unwrap()).is_none());
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn original_growth_and_stopping_conditions() {
        for (facing, _) in DIRECTIONS {
            for air in ["air","cave_air","void_air"] {
                assert_eq!(next_stage(&format!("minecraft:{air}"), facing, 0), Some(STAGES[0]));
            }
            assert_eq!(next_stage("minecraft:water[level=0]", facing, WATER_AMOUNT), Some(STAGES[0]));
            assert_eq!(next_stage("minecraft:water[level=1]", facing, WATER_AMOUNT-1), None);
            assert_eq!(next_stage("minecraft:stone", facing, 0), None);
            for pair in STAGES.windows(2) {
                let state = format!("{}[waterlogged=true,facing={facing}]",pair[0]);
                assert_eq!(next_stage(&state, facing, WATER_AMOUNT), Some(pair[1]));
                assert_eq!(next_stage(&state, "wrong", WATER_AMOUNT), None);
            }
            assert_eq!(next_stage(&format!("{}[facing={facing}]",STAGES.last().unwrap()), facing, 0), None);
        }
    }
}
