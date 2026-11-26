//! Read effective Java-format Galaxy and AddressRegion registries from server data packs.
//! Admit live addresses only where the original registration order cannot affect the result.
use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::sync::{Arc, RwLock};

use mod_api::serde_json::{self, Value};
use mod_api::{AddServerReloadListenersEvent, FileToIdConverter, Identifier, ReloadApply,
              ReloadResourceError, ServerHost, ServerReloadContext, ServerReloadListener};

use super::{GALAXIES, REGIONS, source};
use crate::address::Address;

include!("universe_live_generated.rs");

#[derive(Clone, Debug, Eq, PartialEq)]
pub(super) struct Galaxy {
    pub(super) name: String,
    pub(super) kind: String,
    pub(super) symbol_limit: u8,
    pub(super) default_symbols: String,
    pub(super) origin_table: Option<String>,
    pub(super) symbol_prefix: u8,
    pub(super) can_generate_address_regions: bool,
}

#[derive(Debug)]
struct Glyphs { values: Vec<u8>, randomizable: bool }

#[derive(Debug)]
pub(super) struct Region {
    pub(super) name: String,
    pub(super) origin: Option<String>,
    pub(super) symbols: Option<String>,
    prefix: u8,
    extra: Glyphs,
    galaxies: BTreeMap<String, Glyphs>,
}

pub(super) type ResolvedRegion<'a> = (&'a str, &'a Region, Vec<(&'a str, Vec<u8>)>);

fn optional<'a>(value: &'a Value, field: &str) -> Option<&'a Value> {
    value.get(field).filter(|value| !value.is_null())
}

fn id(raw: &str) -> Option<String> { crate::unity_growth::space_id(raw) }

fn optional_id(value: &Value, field: &str) -> Option<Option<String>> {
    match optional(value, field) {
        Some(value) => Some(Some(id(value.as_str()?)?)),
        None => Some(None),
    }
}

fn prefix(value: &Value, field: &str) -> Option<u8> {
    match optional(value, field) {
        Some(value) => u8::try_from(value.as_u64()?).ok().filter(|n| (1..=MAX_SYMBOL).contains(n)),
        None => Some(DEFAULT_SYMBOL_PREFIX),
    }
}

fn galaxy(bytes: &[u8]) -> Option<Galaxy> {
    let value: Value = serde_json::from_slice(bytes).ok()?;
    let kind = id(value.get(GALAXY_TYPE)?.as_str()?)?;
    let symbol_limit = GALAXY_TYPES.iter().find_map(|&(known, limit)| (kind == known).then_some(limit))?;
    let can_generate_address_regions = match optional(&value, GALAXY_CAN_GENERATE_ADDRESS_REGIONS) {
        Some(flag) => flag.as_bool()?,
        None => GALAXY_GENERATION_DEFAULT,
    };
    Some(Galaxy {
        name: value.get(GALAXY_NAME)?.as_str()?.to_owned(),
        kind,
        symbol_limit,
        default_symbols: id(value.get(GALAXY_DEFAULT_SYMBOLS)?.as_str()?)?,
        origin_table: optional_id(&value, GALAXY_POINT_OF_ORIGIN_TABLE)?,
        symbol_prefix: prefix(&value, GALAXY_SYMBOL_PREFIX)?,
        can_generate_address_regions,
    })
}

fn glyphs(value: &Value, length: usize) -> Option<Glyphs> {
    let mut numbers = value.get(ADDRESS_SYMBOLS)?.as_array()?.iter()
        .map(|n| i32::try_from(n.as_i64()?).ok()).collect::<Option<Vec<_>>>()?;
    let randomizable = value.get(ADDRESS_RANDOMIZABLE)?.as_bool()?;
    if numbers.last() == Some(&i32::from(source::POINT_OF_ORIGIN)) { numbers.pop(); }
    if numbers.len() != length || numbers.contains(&i32::from(source::POINT_OF_ORIGIN)) { return None; }
    let values = Address::from_symbols(&numbers).ok()?.symbols().to_vec();
    Some(Glyphs { values, randomizable })
}

fn region(bytes: &[u8]) -> Option<Region> {
    let value: Value = serde_json::from_slice(bytes).ok()?;
    let extra = glyphs(value.get(REGION_EXTRAGALACTIC_ADDRESS)?, source::EXTRAGALACTIC_SYMBOLS)?;
    let mut galaxies = BTreeMap::new();
    for (key, wrapped) in value.get(REGION_GALACTIC_ADDRESSES)?.as_object()? {
        let glyphs = glyphs(wrapped.get(ADDRESS_ADDRESS)?, source::GALACTIC_SYMBOLS)?;
        if galaxies.insert(id(key)?, glyphs).is_some() { return None; }
    }
    Some(Region {
        name: value.get(REGION_NAME)?.as_str()?.to_owned(),
        origin: optional_id(&value, REGION_POINT_OF_ORIGIN)?,
        symbols: optional_id(&value, REGION_SYMBOLS)?,
        prefix: prefix(&value, REGION_SYMBOL_PREFIX)?,
        extra,
        galaxies,
    })
}

#[derive(Default)]
pub(super) struct Definitions {
    galaxies: BTreeMap<String, Galaxy>,
    regions: BTreeMap<String, Region>,
}

type Claims<'a> = BTreeMap<(&'a str, Vec<u8>), BTreeSet<&'a str>>;

#[derive(Clone, Copy, Eq, Ord, PartialEq, PartialOrd)]
enum RetryScope<'a> {
    ExtragalacticAny,
    Extragalactic(u8),
    Galactic(&'a str),
}

impl<'a> RetryScope<'a> {
    fn new(scope: &'a str, prefix: u8, limit: u8) -> Self {
        if !scope.is_empty() { Self::Galactic(scope) }
        else if prefix > 0 && prefix < limit { Self::Extragalactic(prefix) }
        else { Self::ExtragalacticAny }
    }
}

struct FirstDraw<'a> {
    owner: &'a str,
    key: (&'a str, Vec<u8>),
    retry: Option<RetryScope<'a>>,
}

#[derive(Default)]
struct Reservations<'a> {
    claims: Claims<'a>,
    draws: Vec<FirstDraw<'a>>,
    retry_scopes: BTreeSet<RetryScope<'a>>,
}

impl<'a> Reservations<'a> {
    fn reserve(&mut self, owner: &'a str, scope: &'a str, glyphs: Vec<u8>) {
        self.claims.entry((scope, glyphs)).or_default().insert(owner);
    }

    fn draw(&mut self, owner: &'a str, scope: &'a str, template: &[u8],
            random: bool, prefix: u8, limit: u8, seed: Option<i64>) {
        let retry = random.then(|| RetryScope::new(scope, prefix, limit));
        let glyphs = if let Some(retry) = retry {
            let Some(address) = seed.and_then(|world| {
                let seed = source::region_seed(world, owner);
                Address::random(prefix.into(), template.len(), limit, seed)
            }) else {
                self.retry_scopes.insert(retry);
                return;
            };
            address.symbols().to_vec()
        } else {
            template.to_vec()
        };
        self.reserve(owner, scope, glyphs.clone());
        self.draws.push(FirstDraw { owner, key: (scope, glyphs), retry });
    }

    fn finish(&mut self) {
        // Java retries a contested random draw. Without Java's registration order,
        // any address in that draw's scope could then become occupied.
        for draw in &self.draws {
            if let Some(scope) = draw.retry && self.claims[&draw.key].len() > 1 {
                self.retry_scopes.insert(scope);
            }
        }
    }

    fn independent(&self, draw: &FirstDraw<'a>) -> bool {
        let (scope, glyphs) = &draw.key;
        let hazard = if scope.is_empty() {
            self.retry_scopes.contains(&RetryScope::ExtragalacticAny)
                || self.retry_scopes.contains(&RetryScope::Extragalactic(glyphs[0]))
        } else {
            self.retry_scopes.contains(&RetryScope::Galactic(scope))
        };
        !hazard && self.claims[&draw.key].len() == 1
    }
}

impl Definitions {
    pub(super) fn galaxies(&self) -> impl Iterator<Item = (&String, &Galaxy)> {
        self.galaxies.iter()
    }

    fn galaxy_limit(&self, id: &str) -> Option<u8> {
        self.galaxies.get(id).map(|galaxy| galaxy.symbol_limit)
            .or_else(|| GALAXIES.iter().find(|galaxy| galaxy.id == id).map(|galaxy| galaxy.symbol_limit))
    }

    pub(super) fn resolved_regions<'a>(&'a self, randomize: bool, seed: Option<i64>,
        saved: impl Iterator<Item = (&'a str, &'a str, &'a [u8])>,
    ) -> Vec<ResolvedRegion<'a>> {
        let mut reservations = Reservations::default();
        for (owner, scope, glyphs) in saved {
            reservations.reserve(owner, scope, glyphs.to_vec());
        }
        let mut ranges = Vec::new();
        for (owner, region) in &self.regions {
            let start = reservations.draws.len();
            reservations.draw(owner, "", &region.extra.values, randomize && region.extra.randomizable,
                              region.prefix, source::GENERATION_LIMIT, seed);
            let mut expected = 1;
            for (galaxy, address) in &region.galaxies {
                if let Some(limit) = self.galaxy_limit(galaxy) {
                    expected += 1;
                    reservations.draw(owner, galaxy, &address.values, randomize && address.randomizable, 0, limit, seed);
                }
            }
            let end = reservations.draws.len();
            if expected == end - start && REGIONS.iter().all(|stock| stock.id != owner) {
                ranges.push((owner.as_str(), region, start..end));
            }
        }
        for stock in REGIONS {
            if self.regions.contains_key(stock.id) { continue; }
            let prefix = if stock.symbol_prefix == 0 { DEFAULT_SYMBOL_PREFIX } else { stock.symbol_prefix };
            reservations.draw(stock.id, "", &stock.extragalactic_address.symbols,
                              randomize && stock.extragalactic_address.randomizable, prefix, source::GENERATION_LIMIT, seed);
            for entry in stock.galactic_addresses {
                if let Some(limit) = self.galaxy_limit(entry.galaxy) {
                    reservations.draw(stock.id, entry.galaxy, &entry.address.symbols,
                                      randomize && entry.address.randomizable, 0, limit, seed);
                }
            }
        }
        reservations.finish();
        ranges.into_iter().filter_map(|(owner, region, range)| {
            let draws = &reservations.draws[range];
            draws.iter().all(|draw| reservations.independent(draw)).then(|| {
                (owner, region, draws.iter().map(|draw| draw.key.clone()).collect())
            })
        }).collect()
    }
}

#[derive(Default)]
struct Snapshot(RwLock<Option<Arc<Definitions>>>);

struct Reader(Arc<Snapshot>);

fn key() -> Identifier {
    Identifier::parse("sgjourney:universe_live_regions").expect("valid live Universe listener ID")
}

impl ServerReloadListener for Reader {
    fn prepare(&self, context: &ServerReloadContext) -> Result<Box<dyn ReloadApply>, ReloadResourceError> {
        let mut defs = Definitions::default();
        for entry in context.list() {
            let resource = entry.to_string();
            let Some((namespace, path)) = resource.split_once(':') else {continue};
            let Some((directory, name)) = path.split_once('/') else {continue};
            if directory != GALAXY_DIR && directory != REGION_DIR {continue}
            let error = || ReloadResourceError::new(entry.clone(), io::Error::new(io::ErrorKind::InvalidData, "Invalid Java Universe definition"));
            let bytes = context.read(entry).ok_or_else(error)?;
            let id = format!("{namespace}:{name}");
            if directory == GALAXY_DIR {
                defs.galaxies.insert(id, galaxy(bytes).ok_or_else(error)?);
            } else {
                defs.regions.insert(id, region(bytes).ok_or_else(error)?);
            }
        }
        let published = Arc::new(defs);
        let store = Arc::clone(&self.0);
        Ok(<dyn ReloadApply>::new(move || *store.0.write().unwrap() = Some(published)))
    }
}

pub(super) fn register(event: &mut AddServerReloadListenersEvent<'_>) {
    let store = Arc::new(Snapshot::default());
    let converter = FileToIdConverter::json(DATA_DIR).expect("valid Java Universe directory");
    if let Err(error) = event.listeners.add_retained(key(), converter, Arc::new(Reader(Arc::clone(&store))), store) {
        eprintln!("Stargate Journey live Universe listener: {error:?}");
    }
}

pub(super) fn active(host: &dyn ServerHost) -> Option<Arc<Definitions>> {
    let store = host.reload_resources().retained(&key())?.downcast::<Snapshot>().ok()?;
    store.0.read().ok()?.clone()
}

#[cfg(test)]
mod tests {
    use super::*;
    use mod_api::serde_json::json;

    fn live_galaxy() -> Galaxy {
        galaxy(br#"{"name":"test.galaxy","type":"sgjourney:medium_galaxy","default_symbols":"test:default","point_of_origin_table":"test:origins"}"#).unwrap()
    }

    fn new_region(extra: [u8; 7], local: [u8; 6], randomizable: bool) -> Region {
        let value = json!({
            "name": "test.region", "point_of_origin": "test:origin", "symbols": "test:signs", "symbol_prefix": extra[0],
            "extragalactic_address": {"symbols": extra, "randomizable": randomizable},
            "galactic_addresses": {"test:galaxy": {"address": {"symbols": local, "randomizable": randomizable}}},
        });
        region(&serde_json::to_vec(&value).unwrap()).unwrap()
    }

    #[test]
    fn java_fixed_address_schema_checks_source_type_and_randomizable_fields() {
        let result = live_galaxy();
        assert_eq!(result.symbol_limit, 39);
        assert_eq!(result.symbol_prefix, 3);
        assert!(!result.can_generate_address_regions);
        assert!(galaxy(br#"{"name":"test.unknown","type":"test:custom_type","default_symbols":"test:default"}"#).is_none());
        let missing_flag = region(br#"{"name":"test","extragalactic_address":{"symbols":[1,2,3,4,5,6,7]},"galactic_addresses":{}}"#);
        assert!(missing_flag.is_none());
        let invalid = region(br#"{"name":"test","extragalactic_address":{"symbols":[1,2,3,4,5,6,6],"randomizable":false},"galactic_addresses":{}}"#);
        assert!(invalid.is_none());
    }

    #[test]
    fn reservations_admit_only_uncontested_first_draws() {
        let mut defs = Definitions::default();
        defs.galaxies.insert("test:galaxy".into(), live_galaxy());
        defs.regions.insert("test:a".into(), new_region([29,8,19,10,21,12,23], [20,11,22,13,24,15], false));
        defs.regions.insert("test:b".into(), new_region([28,8,19,10,21,12,23], [20,11,22,13,24,15], false));
        assert!(defs.resolved_regions(false, Some(0), std::iter::empty()).is_empty());
        defs.regions.insert("test:b".into(), new_region([28,8,19,10,21,12,23], [19,11,22,13,24,15], true));
        let world_seed = 8675309;
        let seed = source::region_seed(world_seed, "test:b");
        let local_draw = Address::random(0, source::GALACTIC_SYMBOLS, live_galaxy().symbol_limit, seed).unwrap();
        let extra_draw = Address::random(28, source::EXTRAGALACTIC_SYMBOLS, source::GENERATION_LIMIT, seed).unwrap();
        let accepted = defs.resolved_regions(true, Some(world_seed), std::iter::empty());
        assert_eq!(accepted.len(), 2);
        assert_eq!(accepted[1].2, [("", extra_draw.symbols().to_vec()), ("test:galaxy", local_draw.symbols().to_vec())]);
        assert!(defs.resolved_regions(true, None, std::iter::empty()).is_empty());

        let saved = [("test:old", "test:galaxy", local_draw.symbols())];
        assert!(defs.resolved_regions(true, Some(world_seed), saved.into_iter()).is_empty());
        let same_owner = [("test:b", "test:galaxy", local_draw.symbols())];
        assert_eq!(defs.resolved_regions(true, Some(world_seed), same_owner.into_iter()).len(), 2);

        // A retry in another galaxy cannot claim either of these addresses.
        defs.galaxies.insert("test:other_galaxy".into(), live_galaxy());
        let mut other = new_region([27,8,19,10,21,12,23], [19,11,22,13,24,16], true);
        let glyphs = other.galaxies.remove("test:galaxy").unwrap();
        other.galaxies.insert("test:other_galaxy".into(), glyphs);
        defs.regions.insert("test:other".into(), other);
        let seed = source::region_seed(world_seed, "test:other");
        let other = Address::random(0, source::GALACTIC_SYMBOLS, live_galaxy().symbol_limit, seed).unwrap();
        let saved = [("test:old", "test:other_galaxy", other.symbols())];
        let accepted = defs.resolved_regions(true, Some(world_seed), saved.into_iter());
        assert_eq!(accepted.iter().map(|(id, _, _)| *id).collect::<Vec<_>>(), ["test:a", "test:b"]);
    }

    #[test]
    fn extragalactic_retries_keep_the_original_prefix() {
        let mut defs = Definitions::default();
        defs.regions.insert("test:random".into(), new_region([29,8,19,10,21,12,23], [20,11,22,13,24,15], true));
        defs.regions.insert("test:same_prefix".into(), new_region([29,8,19,10,21,12,24], [20,11,22,13,24,15], false));
        defs.regions.insert("test:other_prefix".into(), new_region([28,8,19,10,21,12,24], [20,11,22,13,24,15], false));
        let world_seed = -12345;
        let seed = source::region_seed(world_seed, "test:random");
        let draw = Address::random(29, source::EXTRAGALACTIC_SYMBOLS, source::GENERATION_LIMIT, seed).unwrap();
        let saved = [("test:old", "", draw.symbols())];
        let accepted = defs.resolved_regions(true, Some(world_seed), saved.into_iter());
        assert_eq!(accepted.len(), 1);
        assert_eq!(accepted[0].0, "test:other_prefix");
        // Java ignores a missing galaxy reference without discarding the region.
        assert_eq!(accepted[0].2, [("", vec![28,8,19,10,21,12,24])]);

        // An out-of-range configured prefix is ignored by the Java sampler.
        defs.regions.get_mut("test:random").unwrap().prefix = source::GENERATION_LIMIT;
        let wildcard = Address::random(i32::from(source::GENERATION_LIMIT), source::EXTRAGALACTIC_SYMBOLS,
                                       source::GENERATION_LIMIT, seed).unwrap();
        let saved = [("test:old", "", wildcard.symbols())];
        assert!(defs.resolved_regions(true, Some(world_seed), saved.into_iter()).is_empty());
    }

    #[test]
    fn published_regions_route_by_original_addresses_and_are_retired_on_reload() {
        let mut defs = Definitions::default();
        defs.galaxies.insert("test:galaxy".into(), live_galaxy());
        let stock_galaxy = GALAXIES.iter().find(|galaxy| galaxy.point_of_origin_table.is_some()).unwrap();
        let mut overlay = live_galaxy();
        overlay.origin_table = None;
        defs.galaxies.insert(stock_galaxy.id.to_owned(), overlay);
        let extra = [29,8,19,10,21,12,23];
        let local = [20,11,22,13,24,15];
        let other = [19,11,22,13,24,15];
        defs.regions.insert("test:a".into(), new_region(extra, local, false));
        defs.regions.insert("test:b".into(), new_region([28,8,19,10,21,12,23], other, false));
        let mut reserved = new_region([30,8,19,10,21,12,23], [18,11,22,13,24,15], false);
        reserved.extra.values = REGIONS.iter().find(|region| region.id == "sgjourney:terra").unwrap().extragalactic_address.symbols.to_vec();
        defs.regions.insert("test:stock_conflict".into(), reserved);
        super::super::saved::test_live_routes(&defs, stock_galaxy.id, &extra, &local, &other);
    }
}
