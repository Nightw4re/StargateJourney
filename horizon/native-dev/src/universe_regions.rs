//! Addresses resolved for this save, indexed separately within each galaxy.
use std::collections::{BTreeMap,BTreeSet};
use std::sync::Mutex;
use mod_api::{ConfigFileError,ConfigPath,ServerHost};
use super::{GALAXIES,REGIONS,RegionTemplate,NETWORK_DEFAULTS,live,source};
use crate::address::Address;

type Key=(String,String);
#[derive(Clone,Default)]
struct Regions {
    entries:BTreeMap<Key,Vec<u8>>,
    used:BTreeMap<(String,Vec<u8>),String>,
    dimensions:BTreeMap<String,String>,
    omitted:BTreeSet<Key>,
    glyphs:BTreeMap<(String,String),Option<String>>,
    names: BTreeMap<String, String>,
}
impl Regions {
    fn insert(&mut self,region:&str,galaxy:&str,glyphs:Vec<u8>)->bool{
        let key=(region.to_owned(),galaxy.to_owned());
        let reverse=(galaxy.to_owned(),glyphs.clone());
        if self.entries.contains_key(&key) || self.used.contains_key(&reverse){return false}
        self.used.insert(reverse,region.to_owned());
        self.entries.insert(key,glyphs);
        true
    }
    fn resolve(&mut self,region:&RegionTemplate,galaxy:&str,template:&[u8],random:bool,prefix:u8,limit:u8,world:i64)->bool{
        if self.entries.contains_key(&(region.id.to_owned(),galaxy.to_owned())){return true}
        if !random{return self.insert(region.id,galaxy,template.to_vec())}
        let mut seed=source::region_seed(world,region.id);
        for attempt in 0i64.. {
            seed=source::collision_seed(seed,attempt);
            let Some(address)=Address::random(prefix.into(),template.len(),limit,seed)else{return false};
            if self.insert(region.id,galaxy,address.symbols().to_vec()){return true}
        }
        false
    }
    fn initialize(&mut self,randomize:bool,world:i64){
        for region in REGIONS{
            let extra=&region.extragalactic_address;
            let prefix=if region.symbol_prefix>0{region.symbol_prefix}else{source::DEFAULT_PREFIX};
            if !self.resolve(region,"",&extra.symbols,randomize&&extra.randomizable,prefix,source::GENERATION_LIMIT,world){continue}
            for entry in region.galactic_addresses{
                if self.omitted.contains(&(region.id.into(),entry.galaxy.into())){continue}
                let Some(galaxy)=GALAXIES.iter().find(|g|g.id==entry.galaxy)else{continue};
                self.resolve(region,galaxy.id,&entry.address.symbols,randomize&&entry.address.randomizable,0,galaxy.symbol_limit,world);
            }
        }
    }
    fn encode(&self)->String{
        let mut out = String::from(if !self.names.is_empty() {
            "sgjourney-regions-v5\n"
        } else if !self.omitted.is_empty() || self.glyphs.values().any(Option::is_none) {
            "sgjourney-regions-v4\n"
        } else if !self.glyphs.is_empty() {
            "sgjourney-regions-v3\n"
        } else if self.dimensions.is_empty() {
            "sgjourney-regions-v1\n"
        } else {
            "sgjourney-regions-v2\n"
        });
        for ((region,galaxy),symbols) in &self.entries{
            out.push_str(&format!("{region}\t{galaxy}\t{}\n",symbols.iter().map(u8::to_string).collect::<Vec<_>>().join(",")));
        }
        for (dimension, region) in &self.dimensions {
            out.push_str(&format!("@dimension\t{dimension}\t{region}\n"));
        }
        for ((kind,region),glyph) in &self.glyphs {let value=glyph.as_deref().unwrap_or("-");out.push_str(&format!("@{kind}\t{region}\t{value}\n"));}
        for (region,galaxy) in &self.omitted {out.push_str(&format!("@omit\t{region}\t{galaxy}\n"));}
        use std::fmt::Write;
        for (region, name) in &self.names {
            write!(&mut out, "@name\t{region}\t").expect("writing to String");
            for byte in name.bytes() { write!(&mut out, "{byte:02x}").expect("writing to String"); }
            out.push('\n');
        }
        out
    }
    fn decode(bytes:&[u8])->Option<Self>{
        let mut lines=std::str::from_utf8(bytes).ok()?.lines();
        let header=lines.next()?;
        let with_dimensions = match header {
            "sgjourney-regions-v1" => false,
            "sgjourney-regions-v2" | "sgjourney-regions-v3" | "sgjourney-regions-v4" | "sgjourney-regions-v5" => true,
            _ => return None,
        };
        let mut out=Self::default();
        for line in lines{
            let mut fields=line.split('\t');
            let region=fields.next()?;let galaxy=fields.next()?;let raw=fields.next()?;
            if region.is_empty() || fields.next().is_some(){return None}
            let supports_omission = matches!(header, "sgjourney-regions-v4" | "sgjourney-regions-v5");
            if header == "sgjourney-regions-v5" && region == "@name" {
                if !valid_dimension(galaxy) || out.names.insert(galaxy.to_owned(), decode_name(raw)?).is_some() { return None; }
                continue;
            }
            if supports_omission && region=="@omit" {
                if !valid_dimension(galaxy) || !valid_dimension(raw)
                    || !out.omitted.insert((galaxy.into(),raw.into())) {return None}
                continue;
            }
            if (header == "sgjourney-regions-v3" || supports_omission) && matches!(region,"@origin"|"@symbols") {
                let value = if raw == "-" && supports_omission {None}
                    else if valid_dimension(raw) {Some(raw.to_owned())} else {return None};
                if !valid_dimension(galaxy) || out.glyphs.insert((region[1..].into(),galaxy.into()),value).is_some() {return None}
                continue;
            }
            if with_dimensions && region == "@dimension" {
                if !valid_dimension(galaxy) || !valid_dimension(raw)
                    || out.dimensions.insert(galaxy.to_owned(), raw.to_owned()).is_some()
                {
                    return None;
                }
                continue;
            }
            let values=raw.split(',').map(str::parse::<i32>).collect::<Result<Vec<_>,_>>().ok()?;
            let addr=Address::from_symbols(&values).ok()?;
            if values.len()!=if galaxy.is_empty(){source::EXTRAGALACTIC_SYMBOLS}else{source::GALACTIC_SYMBOLS}
                || values.contains(&0) || !out.insert(region,galaxy,addr.symbols().to_vec()){return None}
        }
        if out.omitted.iter().any(|(region,galaxy)|out.entries.contains_key(&(region.clone(),galaxy.clone()))
            || !out.entries.contains_key(&(region.clone(),String::new()))) {return None}
        if out.glyphs.keys().map(|(_, id)| id).chain(out.names.keys())
            .any(|id| !out.entries.contains_key(&(id.clone(), String::new()))) { return None; }
        Some(out)
    }
}

fn decode_name(raw: &str) -> Option<String> {
    if raw.len() % 2 != 0 || !raw.bytes().all(|byte| byte.is_ascii_hexdigit()) { return None; }
    let bytes = (0..raw.len()).step_by(2)
        .map(|start| u8::from_str_radix(&raw[start..start + 2], 16))
        .collect::<Result<Vec<_>, _>>().ok()?;
    String::from_utf8(bytes).ok()
}

fn valid_dimension(id: &str) -> bool {
    let Some((namespace, path)) = id.split_once(':') else { return false };
    let common = |byte: u8| byte.is_ascii_lowercase() || byte.is_ascii_digit() || b"_.-".contains(&byte);
    !namespace.is_empty() && !path.is_empty()
        && namespace.bytes().all(common) && path.bytes().all(|byte| common(byte) || byte == b'/')
}

struct WorldRegions {
    saved: Regions,
    live: Option<Regions>,
    galaxies: BTreeMap<String, live::Galaxy>,
}

impl WorldRegions {
    fn new(saved: Regions) -> Self { Self { saved, live: None, galaxies: BTreeMap::new() } }

    fn effective(&self) -> &Regions { self.live.as_ref().unwrap_or(&self.saved) }

    fn replace_live(&mut self, incoming: Option<&live::Definitions>, randomize: bool, seed: Option<i64>) {
        let Some(incoming) = incoming else {
            self.live = None;
            self.galaxies.clear();
            return;
        };
        let mut effective = self.saved.clone();
        let stored = self.saved.entries.iter()
            .map(|((id, scope), glyphs)| (id.as_str(), scope.as_str(), glyphs.as_slice()));
        for (id, candidate, addresses) in incoming.resolved_regions(randomize, seed, stored) {
            if effective.entries.contains_key(&(id.to_owned(), String::new())) || addresses.iter().any(|(scope, values)| {
                effective.entries.contains_key(&(id.to_owned(), (*scope).to_owned())) ||
                effective.used.contains_key(&((*scope).to_owned(), values.clone()))
            }) {
                continue;
            }
            for (scope, values) in addresses {
                effective.insert(id, scope, values);
            }
            effective.names.insert(id.to_owned(), candidate.name.clone());
            for (kind, value) in [("origin", &candidate.origin), ("symbols", &candidate.symbols)] {
                effective.glyphs.insert((kind.into(), id.to_owned()), value.clone());
            }
        }
        self.galaxies = incoming.galaxies().map(|(id, galaxy)| (id.clone(), galaxy.clone())).collect();
        self.live = Some(effective);
    }

    fn galaxy_origin_table(&self, id: &str) -> Option<String> {
        if let Some(galaxy) = self.galaxies.get(id) { return galaxy.origin_table.clone(); }
        stock_galaxy_origin_table(id)
    }
}

static WORLD:Mutex<Option<WorldRegions>>=Mutex::new(None);
const FILE:&str="universe-address-regions.tsv";

pub(super) fn load(host:&dyn ServerHost){
    let path=ConfigPath::new(FILE).unwrap();
    clear();
    let before=match host.world_data_files().read(&path){
        Ok(bytes)=>Some(bytes),
        Err(ConfigFileError::NotFound)=>None,
        Err(e)=>{eprintln!("Stargate Journey universe address load: {e:?}");return}
    };
    let mut state=match before.as_deref().map(Regions::decode){
        None=>Regions::default(),
        Some(Some(s))=>s,
        Some(None)=>{eprintln!("Stargate Journey universe address save is invalid");return}
    };
    let previous=before.as_ref().map(|_|state.clone());
    let config=super::settings();
    let seed=if config.random_addresses_from_seed{
        let Some(seed)=host.level("minecraft:overworld").and_then(|level|level.seed(host))else{
            eprintln!("Stargate Journey universe initialization could not read the overworld seed");return
        };
        seed
    }else{0};
    state.initialize(config.randomize_addresses,seed);
    let contents=state.encode();
    if before.as_deref()!=Some(contents.as_bytes()){
        if let Err(e)=host.world_data_files().write(&path,contents.as_bytes()){
            eprintln!("Stargate Journey universe address write: {e:?}");
            if let Ok(mut world)=WORLD.lock(){*world=previous.map(WorldRegions::new)}
            return
        }
    }
    if let Ok(mut world)=WORLD.lock(){*world=Some(WorldRegions::new(state))}
}
pub(super) fn clear(){if let Ok(mut world)=WORLD.lock(){*world=None}}

pub(super) fn replace_live(incoming:Option<&live::Definitions>, randomize:bool, seed:Option<i64>){
    if let Ok(mut guard)=WORLD.lock() && let Some(world)=guard.as_mut(){
        world.replace_live(incoming,randomize,seed);
    }
}

fn stock_galaxy_origin_table(id: &str) -> Option<String> {
    GALAXIES.iter().find(|galaxy| galaxy.id == id)?.point_of_origin_table.map(str::to_owned)
}

pub(super) fn galaxy_origin_table(id:&str)->Option<String>{
    let world = WORLD.lock().ok()?;
    match world.as_ref() {
        Some(world) => world.galaxy_origin_table(id),
        None => stock_galaxy_origin_table(id),
    }
}

pub(super) fn galaxy_ids()->Vec<String>{
    let mut ids: Vec<_> = GALAXIES.iter().map(|galaxy|galaxy.id.to_owned()).collect();
    if let Ok(guard)=WORLD.lock() && let Some(world)=guard.as_ref(){
        ids.extend(world.galaxies.keys().filter(|id| GALAXIES.iter().all(|stock| stock.id != id.as_str())).cloned());
    }
    ids
}
pub(crate) struct DebugRegion {
    pub(crate) region: String,
    pub(crate) galaxy: String,
    pub(crate) address: Vec<u8>,
    pub(crate) name: Option<String>,
}

pub(crate) fn debug_region_addresses() -> Option<Vec<DebugRegion>> {
    let world = WORLD.lock().ok()?;
    let world = world.as_ref()?.effective();
    Some(world.entries.iter().map(|((region, galaxy), address)| DebugRegion {
        region: region.clone(),
        galaxy: galaxy.clone(),
        address: address.clone(),
        name: world.names.get(region).cloned().or_else(|| REGIONS.iter()
            .find(|template| template.id == region).map(|template| template.name.to_owned())),
    }).collect())
}
pub(super) fn imported_dimensions() -> Vec<String> {
    WORLD.lock().ok().and_then(|world| {
        world.as_ref().map(|regions| regions.saved.dimensions.keys().cloned().collect())
    }).unwrap_or_default()
}

pub(super) fn dimension_override(dimension: &str) -> Option<String> {
    let world = WORLD.lock().ok()?;
    let target = world.as_ref()?.saved.dimensions.get(dimension)?;
    Some(target.clone())
}

pub(super) fn address(region:&RegionTemplate,galaxy:Option<&str>)->Option<Vec<u8>>{
    WORLD.lock().ok()?.as_ref()?.effective().entries.get(&(region.id.to_owned(),galaxy.unwrap_or("").to_owned())).cloned()
}

#[cfg(test)]
pub(super) fn init_test_regions(){
    WORLD.lock().unwrap().get_or_insert_with(||{
        let mut state=Regions::default();state.initialize(NETWORK_DEFAULTS.randomize_addresses,0);
        WorldRegions::new(state)
    });
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn imported_java_dimension_override_survives_a_native_save() {
        let encoded = b"sgjourney-regions-v2\nsgjourney:terra\t\t2,3,4,5,6,7,8\n@dimension\ttest:changed\tsgjourney:terra\n";
        let decoded = Regions::decode(encoded).unwrap();
        assert_eq!(decoded.dimensions["test:changed"], "sgjourney:terra");
        assert_eq!(decoded.encode().as_bytes(), encoded);
        let removed = b"sgjourney-regions-v2\n@dimension\ttest:changed\ttest:unknown\n";
        assert_eq!(Regions::decode(removed).unwrap().encode().as_bytes(), removed);
        assert!(Regions::decode(b"sgjourney-regions-v2\n@dimension\tinvalid\tsgjourney:terra\n").is_none());
        assert!(Regions::decode(b"sgjourney-regions-v1\n@dimension\ttest:changed\tsgjourney:terra\n").is_none());
    }

    #[test]
    fn imported_region_names_preserve_exact_text_under_v5() {
        let input = "sgjourney-regions-v5\nsgjourney:terra\t\t1,2,3,4,5,6,7\n@name\tsgjourney:terra\t61090ac5be\n";
        let decoded = Regions::decode(input.as_bytes()).unwrap();
        assert_eq!(decoded.names["sgjourney:terra"], "a\t\nž");
        assert_eq!(decoded.encode(), input);
        for invalid in [input.replace("61090ac5be", "f"), input.replace("61090ac5be", "ff"), input.replace("61090ac5be", "+1"),
                        input.replace("@name\tsgjourney:terra", "@name\tcustom:missing"),
                        input.replace("regions-v5", "regions-v4"), format!("{input}@name\tsgjourney:terra\t00\n")] {
            assert!(Regions::decode(invalid.as_bytes()).is_none());
        }
    }

    #[test] fn randomized_addresses_survive_restart_and_collisions(){
        let mut index=Regions::default();
        let r=&REGIONS[0];
        let seed=source::region_seed(5,r.id);
        let first=Address::random(1,7,36,seed).unwrap();
        assert!(index.insert("test:other","",first.symbols().into()));
        assert!(index.resolve(r,"",&r.extragalactic_address.symbols,true,1,36,5));
        let second=Address::random(1,7,36,seed+1).unwrap();
        assert_eq!(index.entries[&(r.id.into(),"".into())],second.symbols());
        let encoded=index.encode();
        let mut roundtrip=Regions::decode(encoded.as_bytes()).unwrap();
        roundtrip.initialize(true,9);
        assert_eq!(roundtrip.entries[&(r.id.into(),"".into())],second.symbols());
        assert!(Regions::decode(b"sgjourney-regions-v1\nr\t\t1,2,3,4,5,6,7\ns\t\t1,2,3,4,5,6,7").is_none());
    }
}


/// Address data for a region in this world. Template order is available only for
/// builtin regions. An imported datapack region's Java HashMap key order is not serialized.
#[derive(Clone)]
pub(crate) struct RouteRegion {
    pub(crate) id: String,
    pub(crate) galaxies: Vec<String>,
    ordered: bool,
    pub(crate) origin:Option<String>,
    pub(crate) symbols:Option<String>,
}

impl RouteRegion {
    pub(crate) fn shares_galaxy(&self, other: &Self) -> bool {
        self.galaxies.iter().any(|g| other.galaxies.contains(g))
    }

    pub(crate) fn first_galaxy(&self) -> Option<&str> {
        if self.ordered || self.galaxies.len() == 1 {
            self.galaxies.first().map(String::as_str)
        } else {
            None
        }
    }

    pub(crate) fn address(&self, galaxy: Option<&str>) -> Option<Vec<u8>> {
        let world = WORLD.lock().ok()?;
        world.as_ref()?.effective().entries.get(&(self.id.clone(), galaxy.unwrap_or("").into())).cloned()
    }
}

fn view(world: Option<&Regions>, id: &str) -> Option<RouteRegion> {
    let glyph = |kind: &str, fallback: Option<&str>| {
        world.and_then(|world|world.glyphs.get(&(kind.into(),id.into()))).cloned()
            .unwrap_or_else(||fallback.map(str::to_owned))
    };
    if let Some(region) = REGIONS.iter().find(|r| r.id == id) {
        let mut known: Vec<_> = region.galactic_addresses.iter()
            .filter(|m|!world.is_some_and(|w|w.omitted.contains(&(id.to_owned(),m.galaxy.to_owned()))))
            .map(|m|m.galaxy.to_owned()).collect();
        let mut ordered=true;
        if let Some(world)=world {
            for galaxy in world.members(id) {
                if !known.contains(galaxy) {known.push(galaxy.clone());ordered=false;}
            }
        }
        return Some(RouteRegion {id:id.into(), ordered,origin:glyph("origin",region.point_of_origin),
            symbols:glyph("symbols",region.symbols),galaxies:known});
    }
    let world = world?;
    if !world.entries.contains_key(&(id.to_owned(), String::new())) {return None}
    let galaxies = world.members(id).cloned().collect();
    Some(RouteRegion {id:id.into(), ordered:false, galaxies, origin:glyph("origin",None), symbols:glyph("symbols",None)})
}

pub(crate) fn route_dimension(dimension: &str) -> Option<RouteRegion> {
    let active = crate::unity_growth::address_region(dimension);
    let held = WORLD.lock().ok()?;
    let world = held.as_ref().map(WorldRegions::effective);
    route_bound_dimension(world, dimension, &active)
}

fn route_bound_dimension(world: Option<&Regions>, dimension: &str,
                         active: &crate::unity_growth::AddressRegionBinding) -> Option<RouteRegion> {
    use crate::unity_growth::AddressRegionBinding::*;
    let saved = || world.and_then(|data|data.dimensions.get(dimension).map(String::as_str));
    let id = match active {
        StockOrSaved => saved().or_else(||super::dimension_template(dimension)?.address_region),
        SavedOnly => saved(),
        Override(region) => region.as_deref(),
    }?;
    view(world, id)
}

#[cfg(test)]
#[test]
fn effective_explicit_region_overrides_the_old_save_without_creating_an_unknown_region() {
    use crate::unity_growth::AddressRegionBinding::*;
    let saved = Regions::decode(b"sgjourney-regions-v2\nsgjourney:terra\t\t2,3,4,5,6,7,8\n@dimension\ttest:world\tsgjourney:terra\n").unwrap();
    let route = |binding| route_bound_dimension(Some(&saved), "test:world", &binding).map(|region| region.id);
    assert_eq!(route(StockOrSaved).as_deref(), Some("sgjourney:terra"));
    assert_eq!(route(SavedOnly).as_deref(), Some("sgjourney:terra"));
    assert_eq!(route(Override(Some("sgjourney:abydos".into()))).as_deref(), Some("sgjourney:abydos"));
    assert!(route(Override(Some("test:not_registered".into()))).is_none());
    assert!(route(Override(None)).is_none());
}

/// The effective galaxy can include imported and empty regions. Retain their
/// galactic addresses because Java hashes them before it shuffles the values.
pub(crate) fn regions_in_galaxy(galaxy: &str) -> Option<Vec<(String, Vec<u8>)>> {
    let state = WORLD.lock().ok()?;
    Some(state.as_ref()?.effective().entries.iter()
        .filter(|((_, key), _)| key == galaxy)
        .map(|((region, _), address)| (region.clone(), address.clone()))
        .collect())
}

impl Regions {
    fn members<'a>(&'a self, id: &'a str) -> impl Iterator<Item=&'a String> {
        self.entries.range((id.to_owned(),String::new())..)
            .take_while(move |((region,_),_)|region==id)
            .filter(|((_,galaxy),_)|!galaxy.is_empty()).map(|((_,galaxy),_)|galaxy)
    }

    fn find_route(&self, local: &RouteRegion, glyphs: &[u8], extragalactic: bool) -> Option<RouteRegion> {
        let glyphs = super::without_origin(glyphs);
        let mut found = None;
        let scopes = if extragalactic {vec![""]} else {local.galaxies.iter().map(String::as_str).collect()};
        for galaxy in scopes {
            if let Some(id) = self.used.get(&(galaxy.to_owned(),glyphs.to_vec())) {
                if extragalactic || local.ordered {return view(Some(self),id)}
                if found.is_some_and(|previous|previous != id.as_str()) {return None}
                found = Some(id.as_str());
            }
        }
        view(Some(self),found?)
    }
}

pub(crate) fn find_route(local: &RouteRegion, glyphs: &[u8], extragalactic: bool) -> Option<RouteRegion> {
    WORLD.lock().ok()?.as_ref()?.effective().find_route(local,glyphs,extragalactic)
}

#[cfg(test)]
pub(super) fn test_live_routes(defs: &live::Definitions, stock_galaxy: &str, extra: &[u8], local: &[u8], other: &[u8]) {
    let mut saved = Regions::default();
    saved.initialize(false, 0);
    let saved_bytes = saved.encode();
    let mut world = WorldRegions::new(saved);
    let stock_origin = world.galaxy_origin_table(stock_galaxy).unwrap();
    let base = route_bound_dimension(Some(world.effective()), "minecraft:overworld",
                                     &crate::unity_growth::AddressRegionBinding::StockOrSaved).unwrap();
    world.replace_live(Some(defs), false, Some(0));
    assert_eq!(world.galaxies["test:galaxy"].origin_table.as_deref(), Some("test:origins"));
    assert_eq!(world.galaxy_origin_table(stock_galaxy), None);
    let state = world.effective();
    let first = state.find_route(&base, extra, true).unwrap();
    assert_eq!(first.id, "test:a");
    assert_eq!(first.origin.as_deref(), Some("test:origin"));
    assert_eq!(first.symbols.as_deref(), Some("test:signs"));
    assert_eq!(state.entries.get(&(first.id.clone(), "test:galaxy".into())).map(Vec::as_slice), Some(local));
    assert_eq!(state.find_route(&first, other, false).unwrap().id, "test:b");
    assert!(view(Some(state), "test:stock_conflict").is_none());

    world.replace_live(Some(&live::Definitions::default()), false, Some(0));
    assert!(world.effective().find_route(&base, extra, true).is_none());
    assert!(world.galaxies.is_empty());
    world.replace_live(None, false, Some(0));
    assert!(world.live.is_none());
    assert_eq!(world.galaxy_origin_table(stock_galaxy).as_deref(), Some(stock_origin.as_str()));
    assert_eq!(world.effective().encode(), saved_bytes);
}

#[cfg(test)]
mod imported_routes {
    use super::*;
    #[test]
    fn transport_ring_routes_follow_two_imported_dimensions_in_one_custom_region() {
        use crate::{ring_route::history::route_type,transporter_rules::TransporterRules as Rules};
        let save=b"sgjourney-regions-v2\ncustom:a\t\t1,2,3,4,5,6,7\ncustom:b\t\t2,3,4,5,6,7,8\ncustom:a\tcustom:galaxy\t1,2,3,4,5,6\ncustom:b\tcustom:galaxy\t2,3,4,5,6,7\n@dimension\tcustom:first\tcustom:a\n@dimension\tcustom:second\tcustom:a\n@dimension\tcustom:third\tcustom:b\n";
        let restored=Regions::decode(save).unwrap();
        let route=|from:&str,to:&str|route_type(from==to,||{
            let region=|dim:&str|view(Some(&restored),restored.dimensions.get(dim)?);
            region(from).zip(region(to))
        });
        assert_eq!(route("custom:first","custom:second"),Rules::SYSTEM_WIDE);
        assert_eq!(route("custom:first","custom:third"),Rules::NO_ROUTE);
        assert_eq!(route("custom:first","custom:missing"),Rules::NO_ROUTE);
        assert_eq!(route("custom:missing","custom:missing"),Rules::DIMENSIONAL);
    }
    #[test]
    fn saved_stock_glyphs_override_or_clear_by_original_region_id(){
        let encoded=b"sgjourney-regions-v4\nsgjourney:terra\t\t1,2,3,4,5,6,7\n@origin\tsgjourney:terra\t-\n@symbols\tsgjourney:terra\tcustom:new\n";
        let state=Regions::decode(encoded).unwrap();
        let region=view(Some(&state),"sgjourney:terra").unwrap();
        assert!(region.origin.is_none());
        assert_eq!(region.symbols.as_deref(),Some("custom:new"));
        assert_eq!(state.encode().as_bytes(),encoded);
        assert!(Regions::decode(String::from_utf8_lossy(encoded).replace("-v4", "-v3").as_bytes()).is_none());
    }
    #[test]
    fn saved_galaxy_replaces_template_membership_after_reinitialization() {
        let input=b"sgjourney-regions-v4\nsgjourney:terra\t\t31,30,29,28,27,26,25\nsgjourney:terra\tsgjourney:pegasus\t31,30,29,28,27,26\n@omit\tsgjourney:terra\tsgjourney:milky_way\n";
        let mut world=Regions::decode(input).unwrap();
        world.initialize(false,0);
        let restored=Regions::decode(world.encode().as_bytes()).unwrap();
        let terra=view(Some(&restored),"sgjourney:terra").unwrap();
        assert_eq!(terra.galaxies,vec!["sgjourney:pegasus"]);
        assert_eq!(terra.first_galaxy(),Some("sgjourney:pegasus"));
        assert!(!restored.entries.contains_key(&("sgjourney:terra".into(),"sgjourney:milky_way".into())));
        assert_eq!(restored.find_route(&terra,&[31,30,29,28,27,26],false).unwrap().id,terra.id);
        let conflict=String::from_utf8(input.to_vec()).unwrap().replace("@omit\tsgjourney:terra\tsgjourney:milky_way","@omit\tsgjourney:terra\tsgjourney:pegasus");
        assert!(Regions::decode(conflict.as_bytes()).is_none());
    }
    #[test]
    fn imported_datapack_routes_use_saved_bytes_and_ambiguous_galaxies_are_not_guessed() {
        let bytes = b"sgjourney-regions-v2\nsgjourney:p11\t\t1,2,3,4,5,6,7\nsgjourney:p11\tsgjourney:milky_way\t1,2,3,4,5,6\nsgjourney:p11\tsgjourney:pegasus\t2,3,4,5,6,7\nsgjourney:p12\t\t3,4,5,6,7,8,9\nsgjourney:p12\tsgjourney:pegasus\t1,2,3,4,5,6\n@dimension\ttest:p11\tsgjourney:p11\n";
        let world=Regions::decode(bytes).unwrap();
        let local=view(Some(&world),&world.dimensions["test:p11"]).unwrap();
        assert!(local.first_galaxy().is_none());
        assert!(world.find_route(&local,&[1,2,3,4,5,6,0],false).is_none());
        assert_eq!(world.find_route(&local,&[2,3,4,5,6,7],false).unwrap().id,"sgjourney:p11");
        assert_eq!(world.find_route(&local,&[3,4,5,6,7,8,9,0],true).unwrap().id,"sgjourney:p12");
        let roundtrip=Regions::decode(world.encode().as_bytes()).unwrap();
        assert_eq!(roundtrip.dimensions,world.dimensions);
        assert_eq!(roundtrip.entries,world.entries);
        let extra="sgjourney-regions-v3\nother:place\t\t1,2,3,4,5,6,7\n@origin\tother:place\tother:sun\n@symbols\tother:place\tother:glyphs\n";
        let saved=Regions::decode(extra.as_bytes()).unwrap();
        let projected=view(Some(&saved),"other:place").unwrap();
        assert_eq!(projected.origin.as_deref(),Some("other:sun"));
        assert_eq!(projected.symbols.as_deref(),Some("other:glyphs"));
        assert_eq!(saved.encode(),extra);
        assert!(Regions::decode(extra.replace("other:place\tother:sun","other:missing\tother:sun").as_bytes()).is_none());
    }
}

