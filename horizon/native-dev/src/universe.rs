//! The stock Java datapack templates. A world's resolved Universe can also
//! contain saved overrides, generated regions and additional datapacks.

#![allow(dead_code)]

#[path = "universe_generated.rs"]
mod source;
#[path="universe_regions.rs"]
mod saved;
#[path="universe_live_regions.rs"]
mod live;
pub(crate) use saved::debug_region_addresses;
pub(crate) use saved::{RouteRegion,route_dimension,regions_in_galaxy,find_route};
#[path="universe_settings.rs"]
mod settings;
pub(crate) fn load(host:&dyn mod_api::ServerHost){
    if settings::load(host){saved::load(host)}else{saved::clear()}
}
pub(crate) fn clear(){saved::clear();settings::clear()}
pub(crate) fn settings()->NetworkDefaults{settings::view()}
pub(crate) fn saved_dimensions()->Vec<String>{saved::imported_dimensions()}
pub(crate) fn register_live_reload(event:&mut mod_api::AddServerReloadListenersEvent<'_>){live::register(event)}
pub(crate) fn refresh_live_regions(host:&dyn mod_api::ServerHost){
    let incoming=live::active(host);
    let config = settings();
    let seed = if config.random_addresses_from_seed {
        host.level("minecraft:overworld").and_then(|level| level.seed(host))
    } else {
        Some(0)
    };
    saved::replace_live(incoming.as_deref(), config.randomize_addresses, seed);
}
pub(crate) fn galaxy_origin_table(id:&str)->Option<String>{saved::galaxy_origin_table(id)}
pub(crate) fn galaxy_ids()->Vec<String>{saved::galaxy_ids()}
pub(crate) fn settings_available()->bool{settings::readable()}
pub(crate) fn change_setting(host:&dyn mod_api::ServerHost,key:usize,value:bool)->bool{settings::set(host,key,value)}
pub(crate) fn resolved_address(region:&RegionTemplate,galaxy:Option<&str>)->Option<Vec<u8>>{
    saved::address(region,galaxy)
}
#[cfg(test)]
pub(crate) fn init_test_regions(){saved::init_test_regions()}
fn describe_resolved(region:&saved::RouteRegion,galaxy:Option<&str>)->String{
    let Some(glyphs)=region.address(galaxy)else{return "unavailable in this save".into()};
    let digits=glyphs.into_iter().map(i32::from).collect::<Vec<_>>();
    crate::address::Address::from_symbols(&digits).map_or_else(|e|e.to_string(),|addr|addr.with_point_of_origin().to_string())
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct NetworkDefaults {
    pub(crate) primary_stargate: bool,
    pub(crate) disable_dhd_preference: bool,
    pub(crate) disable_stargate_generation_preference: bool,
    pub(crate) milky_way_generation: i32,
    pub(crate) milky_way_network: i32,
    pub(crate) randomize_addresses: bool,
    pub(crate) generate_random_address_regions: bool,
    pub(crate) random_addresses_from_seed: bool,
    pub(crate) allow_interstellar_8_chevron_addresses: bool,
}

/// Joined from the original block/entity, gate type and capability registrations.
pub(crate) struct GateProfile {
    pub(crate) block: &'static str,
    pub(crate) network: i32,
    pub(crate) generation: i32,
    pub(crate) symbols: i32,
    pub(crate) dhd: bool,
}
pub(crate) fn gate_profile(block: &str) -> Option<&'static GateProfile> {
    source::GATE_PROFILES.iter().find(|profile| profile.block == block)
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum AddressRoute { Galactic, Extragalactic, Direct }

pub(crate) fn address_route(kind: crate::address::AddressKind) -> Option<AddressRoute> {
    use crate::address::AddressKind;
    match kind {
        AddressKind::SevenChevron => Some(source::ROUTE_7),
        AddressKind::EightChevron => Some(source::ROUTE_8),
        AddressKind::NineChevron => Some(source::ROUTE_9),
        _ => None,
    }
}

pub(crate) use source::{GATE_LEGACY_NETWORK, GATE_NETWORKS, GATE_RESTRICT_NETWORK};
pub(crate) const NETWORK_DEFAULTS: NetworkDefaults = source::DEFAULTS;

pub(crate) struct AddressTemplate<const N: usize> {
    pub(crate) symbols: [u8; N],
    pub(crate) randomizable: bool,
}

pub(crate) struct GalacticMembership {
    pub(crate) galaxy: &'static str,
    pub(crate) address: AddressTemplate<{ source::GALACTIC_SYMBOLS }>,
}

pub(crate) struct RegionTemplate {
    pub(crate) id: &'static str,
    pub(crate) name: &'static str,
    pub(crate) point_of_origin: Option<&'static str>,
    pub(crate) symbols: Option<&'static str>,
    pub(crate) symbol_prefix: u8,
    pub(crate) extragalactic_address: AddressTemplate<{ source::EXTRAGALACTIC_SYMBOLS }>,
    pub(crate) galactic_addresses: &'static [GalacticMembership],
}

pub(crate) struct GalaxyTemplate {
    pub(crate) id: &'static str,
    pub(crate) name: &'static str,
    pub(crate) kind: &'static str,
    /// The Java GalaxyType size used as the exclusive address generation limit.
    pub(crate) symbol_limit: u8,
    pub(crate) default_symbols: &'static str,
    pub(crate) point_of_origin_table: Option<&'static str>,
    pub(crate) symbol_prefix: u8,
    pub(crate) can_generate_address_regions: bool,
}

pub(crate) struct SpaceLocationTemplate {
    pub(crate) id: &'static str,
    pub(crate) address_region: Option<&'static str>,
    pub(crate) pattern: Option<LocationPattern>,
    pub(crate) in_stargate_network: bool,
    pub(crate) point_of_origin: Option<&'static str>,
    pub(crate) symbols: Option<&'static str>,
    pub(crate) point_of_origin_table: Option<&'static str>,
    pub(crate) parent_gravity: f64,
    pub(crate) unity_crystals_grow: bool,
    pub(crate) generate_in_address_tables: bool,
    pub(crate) preload_stargate_structures: &'static [&'static str],
}

pub(crate) struct LocationPattern {
    pub(crate) prefix: &'static str,
    pub(crate) generate_address_region: bool,
    pub(crate) galaxies: Option<&'static [&'static str]>,
}

pub(crate) const GALAXIES: &[GalaxyTemplate] = source::GALAXIES;
pub(crate) const REGIONS: &[RegionTemplate] = source::REGIONS;
pub(crate) const SPACE_LOCATIONS: &[SpaceLocationTemplate] = source::SPACE_LOCATIONS;
pub(crate) const DEFAULT_GENERATED_ADDRESS_TABLE: bool = source::DEFAULT_GENERATED_ADDRESS_TABLE;

/// Resolve an exact registry entry or a dimension prefix from the original datapack.
pub(crate) fn registry_resource(id: &str, directory: &str) -> Option<String> {
    let (namespace, name) = id.split_once(':').unwrap_or(("minecraft", id));
    if namespace.is_empty() || name.split('/').any(|part| matches!(part, "" | "." | "..")) {
        return None;
    }
    Some(format!("{namespace}:{directory}/{name}.json"))
}

pub(crate) fn dimension_template(dimension: &str) -> Option<&'static SpaceLocationTemplate> {
    if let Some(exact) = SPACE_LOCATIONS.iter().find(|location| location.id == dimension && location.pattern.is_none()) {
        return Some(exact);
    }
    let (_, key) = source::PREFIX_LOCATIONS.iter().find(|(prefix, _)| dimension.starts_with(*prefix))?;
    SPACE_LOCATIONS.iter().find(|location| location.id == *key)
}

/// Core and compatibility dimension IDs declared in the template. The caller
/// still needs to establish whether each dimension exists in the current world.
pub(crate) fn dimension_templates_in_region(region: &str) -> impl Iterator<Item = &'static SpaceLocationTemplate> + '_ {
    SPACE_LOCATIONS.iter().filter(move |location| location.address_region == Some(region) && location.pattern.is_none())
}

pub(crate) fn region_for_dimension_template(dimension: &str) -> Option<&'static RegionTemplate> {
    if let Some(id)=saved::dimension_override(dimension) {return REGIONS.iter().find(|region|region.id==id)}
    (|| {
        let key = dimension_template(dimension)?.address_region?;
        REGIONS.iter().find(|region| region.id == key)
    })()
}

pub(super) fn describe_address_templates(source: &str, destination: &str, extragalactic: bool) -> Vec<String> {
    let Some(target) = route_dimension(destination) else {
        return vec![format!("Stargate Journey: no saved address region for {destination}.")];
    };
    if extragalactic {
        return vec![format!("{destination} [{}]  {}", target.id, describe_resolved(&target,None))];
    }
    let Some(source) = route_dimension(source).filter(|region| !region.galaxies.is_empty()) else {
        return vec![format!("Stargate Journey: no known galaxy for {source}.")];
    };
    source.galaxies.iter().map(|galaxy| {
        let address = target.galaxies.iter().find(|entry| *entry == galaxy)
            .map(|entry| describe_resolved(&target,Some(entry)))
            .unwrap_or_else(|| "no address in this galaxy".to_owned());
        format!("{destination} [{galaxy}]  {address}")
    }).collect()
}

/// Resolve the address saved for this world across all registered regions.
pub(crate) fn extragalactic_region_in_save(symbols: &[u8]) -> Option<&'static RegionTemplate> {
    let symbols = without_origin(symbols);
    REGIONS.iter().find(|region|resolved_address(region,None).as_deref()==Some(symbols))
}

/// Resolve inside the caller's galaxies in AddressRegion.getSameGalaxyAddressRegion order.
pub(crate) fn galactic_region_in_save(
    source_region: &RegionTemplate,
    symbols: &[u8],
) -> Option<&'static RegionTemplate> {
    let symbols = without_origin(symbols);
    source_region.galactic_addresses.iter().find_map(|source_membership| {
        REGIONS.iter().find(|region| region.galactic_addresses.iter().any(|membership| {
            membership.galaxy == source_membership.galaxy
                && resolved_address(region,Some(membership.galaxy)).as_deref()==Some(symbols)
        }))
    })
}

fn without_origin(symbols: &[u8]) -> &[u8] {
    symbols.strip_suffix(&[source::POINT_OF_ORIGIN]).unwrap_or(symbols)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn source_galaxies_limit_seven_chevron_lookup() {
        init_test_regions();
        let terra = region_for_dimension_template("minecraft:overworld").unwrap();
        let end = region_for_dimension_template("minecraft:the_end").unwrap();
        assert_eq!(end.galactic_addresses[0].galaxy, "sgjourney:pegasus");
        assert_eq!(end.galactic_addresses[1].galaxy, "sgjourney:milky_way");
        let abydos = region_for_dimension_template("sgjourney:abydos").unwrap();
        let abydos_symbols = &abydos.galactic_addresses[0].address.symbols;
        assert_eq!(galactic_region_in_save(terra, abydos_symbols).unwrap().id, abydos.id);
        let athos = region_for_dimension_template("sgjourney:athos").unwrap();
        let athos_symbols = &athos.galactic_addresses[0].address.symbols;
        assert!(galactic_region_in_save(terra, athos_symbols).is_none());
        assert_eq!(galactic_region_in_save(end, athos_symbols).unwrap().id, athos.id);
    }

    #[test]
    fn eight_chevron_template_lookup_retains_the_randomizable_flag() {
        init_test_regions();
        let nether = region_for_dimension_template("minecraft:the_nether").unwrap();
        let mut symbols = nether.extragalactic_address.symbols.to_vec();
        symbols.push(source::POINT_OF_ORIGIN);
        let region = extragalactic_region_in_save(&symbols).unwrap();
        assert_eq!(region.id, nether.id);
        assert_eq!(region.extragalactic_address.randomizable, nether.extragalactic_address.randomizable);
        symbols.push(source::POINT_OF_ORIGIN);
        assert!(extragalactic_region_in_save(&symbols).is_none());
    }

    #[test]
    fn dimension_templates_include_compatibility_without_enabling_absent_worlds() {
        let terra: Vec<_> = dimension_templates_in_region("sgjourney:terra").map(|location| location.id).collect();
        assert!(terra.contains(&"minecraft:overworld"));
        assert!(terra.contains(&"ad_astra:mars"));
        assert!(!dimension_template("ae2:spatial_storage").unwrap().in_stargate_network);
        assert!(region_for_dimension_template("sgjourney:destiny").is_none());
        assert!(dimension_template("rftools:rftoolsdim").is_none());
        assert_eq!(dimension_template("rftoolsdim:new_world").unwrap().id, "rftools:rftoolsdim");
        let pattern = SPACE_LOCATIONS.iter().find_map(|location| location.pattern.as_ref()).unwrap();
        assert_eq!(pattern.prefix, "rftoolsdim:");
        assert!(!pattern.generate_address_region);
        assert_eq!(pattern.galaxies, Some([].as_slice()));
    }

    #[test]
    fn galactic_command_reports_addresses_in_the_callers_galaxies() {
        init_test_regions();
        let lines = describe_address_templates("minecraft:the_end", "minecraft:the_nether", false);
        assert_eq!(lines.len(), 2);
        assert!(lines[0].contains("[sgjourney:pegasus]  no address in this galaxy"));
        assert!(lines[1].contains("[sgjourney:milky_way]  -27-23-4-34-12-28-0-"));
        let lines = describe_address_templates("minecraft:overworld", "minecraft:the_nether", true);
        assert!(lines[0].contains("-1-35-6-31-15-28-32-0-"));
    }
}
