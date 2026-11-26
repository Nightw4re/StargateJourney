//! CartoucheBlockEntity's structure initialization and saved Address.Dimension.
use mod_api::{BlockEntityRef, Compound, Identifier, LevelRef, PackType, RandomSource, ServerHost, Tag};
use mod_api::serde_json::{self, Value};
use std::collections::BTreeSet;
use crate::gate_registry::GateRegistry;
use crate::generated_gate_structures::cartouche::{generated as src, Choice};
use crate::milky_way::property;
use crate::gravers::engraving::blocks::other_half;
use crate::universe;

fn text(data: &Compound, key: &str) -> Option<String> {
    let Tag::String(value) = data.get(&key.into())? else {return None};
    value.to_string().ok()
}

fn table_resource(id: &str) -> Option<Identifier> {
    Identifier::parse(&universe::registry_resource(id, src::ADDRESS_TABLE_DIRECTORY)?).ok()
}

type WeightedAddresses = (bool, Vec<(Tag, i32)>);

fn parse_table(data: &[u8]) -> Option<WeightedAddresses> {
    let value: Value = serde_json::from_slice(data).ok()?;
    let include_generated = value.get("include_generated_addresses")?.as_bool()?;
    let entries = value.get("addresses")?.as_array()?.iter().map(|entry| {
        let weight = match entry.get("weight") {
            Some(value) => i32::try_from(value.as_i64()?).ok().filter(|&value| value > 0)?,
            None => src::DEFAULT_ADDRESS_WEIGHT,
        };
        let address = entry.get("address")?;
        let dimension_address = || {
            let dimension = Identifier::parse(address.get("dimension")?.as_str()?).ok()?.to_string();
            let galaxy = match address.get("galaxy") {
                Some(value) => Some(Identifier::parse(value.as_str()?).ok()?.to_string()),
                None => None,
            };
            let kind = match address.get("address_type") {
                Some(value) => i8::try_from(value.as_i64()?).ok()?,
                None => src::DEFAULT_ADDRESS_TYPE,
            };
            src::ADDRESS_TYPE_RANGE.contains(&kind).then(|| save_dimension(&dimension, galaxy.as_deref(), kind))
        };
        let fixed_address = || {
            let symbols = address.get("symbols")?.as_array()?.iter()
                .map(|number| i32::try_from(number.as_i64()?).ok())
                .collect::<Option<Vec<_>>>()?;
            crate::address::Address::from_symbols(&symbols).ok().map(|_| Tag::IntArray(symbols))
        };
        Some((dimension_address().or_else(fixed_address)?, weight))
    }).collect::<Option<Vec<_>>>()?;
    Some((include_generated, entries))
}

fn choose(host: &mut dyn ServerHost, level: LevelRef, table: &str) -> Option<Tag> {
    let resource = table_resource(table).and_then(|id| host.resource(PackType::ServerData, &id));
    let (include_generated, entries) = if let Some(bytes) = resource {
        let result = parse_table(&bytes);
        if result.is_none() {
            eprintln!("Stargate Journey could not decode address table {table}");
        }
        result?
    } else {
        let &(_, generated, entries) = src::TABLES.iter().find(|row| row.0 == table)?;
        (generated, entries.iter().map(|&(choice, weight)| (save_choice(choice), weight)).collect())
    };
    let mut eligible = Vec::new();
    if include_generated {
        if let Some(local) = universe::route_dimension(&level.dimension_id()) {
            let loaded = host.levels().list_levels().into_iter().map(|level| level.dimension_id().to_owned());
            let locations = universe::SPACE_LOCATIONS.iter()
                .filter(|location| location.pattern.is_none())
                .map(|location| location.id.to_owned())
                .chain(universe::saved_dimensions()).chain(loaded);
            let mut seen = BTreeSet::new();
            for dimension in locations.filter(|id| seen.insert(id.clone())) {
                if host.level(&dimension).is_some()
                    && crate::unity_growth::address_table(host, &dimension)
                    && universe::route_dimension(&dimension).is_some_and(|other| local.shares_galaxy(&other))
                {
                    eligible.push((save_dimension(&dimension, None, src::GENERATED_ADDRESS_TYPE), 1));
                }
            }
        }
    }
    eligible.extend(entries.into_iter().filter(|(address, _)| match address {
        Tag::Compound(data) => text(data, "dimension").is_some_and(|id| host.level(&id).is_some()),
        _ => true,
    }));
    level.with_random(host, |rng| {
        let mut total = 0i32;
        let mut out = None;
        for (choice, weight) in eligible {
            total = total.wrapping_add(weight);
            if src::replace(rng.next_float(), weight, total) {out=Some(choice)}
        }
        out
    }).flatten()
}

fn save_choice(choice: Choice) -> Tag {
    match choice {
        Choice::Fixed(symbols) => Tag::IntArray(symbols.to_vec()),
        Choice::Dimension(id, galaxy, kind) => save_dimension(id, galaxy, kind),
    }
}

fn save_dimension(id: &str, galaxy: Option<&str>, kind: i8) -> Tag {
    let mut value = Compound::from([
        ("dimension".into(), Tag::String(id.into())), ("address_type".into(), Tag::Byte(kind)),
    ]);
    if let Some(galaxy) = galaxy {
        value.insert("galaxy".into(), Tag::String(galaxy.into()));
    }
    Tag::Compound(value)
}

fn shares_galaxy(local: &universe::RegionTemplate, other: &universe::RegionTemplate) -> bool {
    local.galactic_addresses.iter().any(|here| {
        other.galactic_addresses.iter().any(|there| here.galaxy == there.galaxy)
    })
}

#[cfg(test)]
#[test]
fn data_pack_cartouche_addresses_follow_the_original_codec() {
    let path = table_resource("example:destinations/test").unwrap();
    assert_eq!(path.to_string(), "example:sgjourney/address_table/destinations/test.json");
    assert!(table_resource("example:path/../test").is_none());
    let source = br#"{"include_generated_addresses":true,"addresses":[
        {"address":{"dimension":"example:world","galaxy":"example:galaxy"}},
        {"address":{"symbols":[1,2,3,4,5,6,0]},"weight":12}
    ]}"#;
    let (include_generated, entries) = parse_table(source).unwrap();
    assert!(include_generated);
    let (Tag::Compound(dimension), weight) = &entries[0]
        else { panic!("dimension address must carry tags") };
    assert_eq!(text(dimension, "dimension").as_deref(), Some("example:world"));
    assert_eq!(text(dimension, "galaxy").as_deref(), Some("example:galaxy"));
    assert_eq!(dimension.get(&"address_type".into()), Some(&Tag::Byte(src::DEFAULT_ADDRESS_TYPE)));
    assert_eq!(*weight, src::DEFAULT_ADDRESS_WEIGHT);
    assert_eq!(entries[1], (Tag::IntArray(vec![1, 2, 3, 4, 5, 6, 0]), 12));
    assert!(parse_table(br#"{"include_generated_addresses":false,"addresses":[
        {"address":{"symbols":[1,1]},"weight":1}
    ]}"#).is_none());
    assert!(parse_table(br#"{"include_generated_addresses":false,"addresses":[
        {"address":{"dimension":"example:world","address_type":10}}
    ]}"#).is_none());
    assert!(parse_table(br#"{"include_generated_addresses":false,"addresses":[
        {"address":{"dimension":"example:world"},"weight":0}
    ]}"#).is_none());
}

#[cfg(test)]
#[test]
fn imported_cartouche_locations_use_the_original_shared_galaxy_filter() {
    let terra = universe::region_for_dimension_template("minecraft:overworld").unwrap();
    let abydos = universe::region_for_dimension_template("sgjourney:abydos").unwrap();
    let athos = universe::region_for_dimension_template("sgjourney:athos").unwrap();
    assert!(shares_galaxy(terra, abydos));
    assert!(!shares_galaxy(terra, athos));
    let Tag::Compound(saved) = save_dimension("test:imported", None, src::GENERATED_ADDRESS_TYPE)
        else { panic!("dimension address must be stored as a compound") };
    assert_eq!(text(&saved, "dimension").as_deref(), Some("test:imported"));
    assert_eq!(saved.get(&"address_type".into()), Some(&Tag::Byte(7)));
}

fn resolve(data: &Compound, registry: &GateRegistry) -> Option<Vec<i32>> {
    let dimension = text(data,"dimension")?;
    let kind = match data.get(&"address_type".into()) {Some(Tag::Byte(n))=>*n, _=>7};
    let region = universe::route_dimension(&dimension);
    let symbols = match kind {
        9 => {
            let gates = registry.list(&dimension)?;
            let first = if universe::settings().primary_stargate {
                region.and_then(|r| registry.primary_address(&r.id))
                    .and_then(|id| gates.iter().find(|(_,addr)| *addr == id))
            } else {None};
            // The original falls back to the first gate registered in that dimension.
            // With several non-primary gates the index lacks Java's insertion order.
            let (_,address) = first.or_else(|| (gates.len()==1).then(|| &gates[0]))?;
            return Some(address.symbols().iter().copied().map(i32::from).collect());
        }
        8 => {
            region?.address(None)?
        }
        7 => {
            let region = region?;
            let galaxy = text(data,"galaxy");
            let galaxy = galaxy.as_deref().or_else(||region.first_galaxy())?;
            region.address(Some(galaxy))?
        }
        _ => return None,
    };
    Some(symbols.iter().copied().map(i32::from).collect())
}

pub(crate) struct Reader(pub(crate) GateRegistry);

fn label((key, separator, color): (&str, &str, &str), value: mod_api::Text) -> mod_api::Text {
    let mut row = mod_api::Text::translate(key, vec![]);
    row.style.color = Some(color.to_owned());
    row.children.push(mod_api::Text::literal(separator));
    row.children.push(value);
    row
}

#[mod_api::horizon_part]
impl mod_api::BlockPart for Reader {
    fn use_without_item(&self, host: &mut dyn ServerHost, event: &mut mod_api::UseWithoutItemEvent<'_>)
        -> Option<mod_api::InteractionResult>
    {
        use crate::address::{Address, AddressKind};
        use mod_api::{InteractionResult, Text};
        use mod_api::text::{TextClick, TextHover};
        let player = host.player(event.click.player)?;
        if host.living(player.entity())?.hand_item(host, mod_api::Hand::Main).is_some() {
            return Some(InteractionResult::Fail);
        }
        let level = host.level(host.dimension())?;
        let clicked = event.click.pos;
        let state = host.block_state_string(level.block_state(host, clicked)?)?;
        let lower = if property(&state, "half") == Some("upper") {other_half(&state, clicked)?} else {clicked};
        let lower_state = host.block_state_string(level.block_state(host, lower)?)?;
        if property(&lower_state, "half") != Some("lower") || lower_state.split('[').next() != state.split('[').next() {
            return Some(InteractionResult::SuccessServer);
        }
        let entity = host.block_entity(level, lower)?;
        load(host, entity, &self.0);
        let data = entity.data(host)?;
        let stored = data.get(&"address".into());
        let address_tag = if let Some(Tag::Compound(destination)) = stored {
            if let Some(id) = text(destination,"dimension") {
                let _ = player.tell(host,label(src::CHAT_DIMENSION, Text::literal(id)));
            }
            destination.get(&"address".into())
        } else {stored};
        let values: &[i32] = match address_tag {Some(Tag::IntArray(values)) => values, _ => &[]};
        let mut address = Address::from_symbols(values).or_else(|_| Address::from_symbols(&[])).ok()?;
        let upper = other_half(&lower_state, lower)?;
        let under = std::array::from_fn(|i| lower[i] - (upper[i] - lower[i]));
        let symbol_state = level.block_state(host, under).and_then(|s|host.block_state_string(s));
        if symbol_state.as_deref().and_then(|s|s.split('[').next()).is_some_and(|id|src::SYMBOL_BLOCKS.contains(&id))
            && host.block_entity(level, under).and_then(|e|e.data(host)).is_some_and(|d|d.get(&"symbol_number".into()) == Some(&Tag::Int(0))) {
            address = address.with_point_of_origin();
        }
        let clipboard = address.to_string();
        let mut value = Text::literal(clipboard.clone());
        let color_index = match address.kind() {
            AddressKind::Invalid => 0, AddressKind::SevenChevron => 1, AddressKind::EightChevron => 2, AddressKind::NineChevron => 3,
        };
        value.style.color = Some(src::ADDRESS_COLORS[color_index].to_owned());
        value.style.click = Some(TextClick::CopyToClipboard(clipboard));
        value.style.hover = Some(TextHover::Text(Box::new(Text::translate(crate::commands_generated::GATE_ADDRESS_HOVER, vec![]))));
        let _ = player.tell(host,label(src::CHAT_ADDRESS, value));
        for (field, style) in [("symbols", src::CHAT_SYMBOLS), ("address_table", src::CHAT_ADDRESS_TABLE)] {
            if let Some(id) = text(&data, field) {let _ = player.tell(host, label(style, Text::literal(id)));}
        }
        Some(InteractionResult::SuccessServer)
    }
}

fn migrate_legacy_dimension(data: &mut Compound) {
    use crate::address::{Address, AddressKind};
    if matches!(data.get(&"address".into()), Some(Tag::Compound(_))) {return}
    let Some(dimension) = text(data, "dimension") else {return};
    let mut destination = Compound::from([("dimension".into(), Tag::String(dimension.as_str().into()))]);
    let kind = if let Some(Tag::IntArray(values)) = data.get(&"address".into()) {
        destination.insert("address".into(), Tag::IntArray(values.clone()));
        match Address::from_symbols(values).ok().map(|a|a.kind()) {
            Some(AddressKind::SevenChevron) => 7, Some(AddressKind::EightChevron) => 8,
            Some(AddressKind::NineChevron) => 9, _ => 0,
        }
    } else {match data.get(&"address_type".into()) {Some(Tag::Byte(n)) => *n, _ => 7}};
    destination.insert("address_type".into(), Tag::Byte(kind));
    if let Some(galaxy) = text(data,"galaxy").filter(|g|!g.is_empty()) {
        destination.insert("galaxy".into(), Tag::String(galaxy.as_str().into()));
    }
    data.insert("address".into(), Tag::Compound(destination));
    for key in ["galaxy","dimension","address_type"] {data.remove(&key.into());}
}

fn sync_upper(lower: &Compound, upper: &mut Compound) {
    for key in ["symbols", "address"] {
        if let Some(v) = lower.get(&key.into()) {upper.insert(key.into(), v.clone());}
        else {upper.remove(&key.into());}
    }
}

pub(crate) fn sync_display(host: &mut dyn ServerHost, level: LevelRef, pos: [i32; 3]) {
    let Some(state) = level.block_state(host, pos).and_then(|s| host.block_state_string(s)) else { return };
    if property(&state, "half") != Some("lower") { return }
    let Some(upper_pos) = other_half(&state, pos) else { return };
    let Some(upper_state) = level.block_state(host, upper_pos).and_then(|s| host.block_state_string(s)) else { return };
    if property(&upper_state, "half") != Some("upper")
        || state.split('[').next() != upper_state.split('[').next()
        || property(&state, "orientation") != property(&upper_state, "orientation")
        || property(&state, "facing") != property(&upper_state, "facing") { return }
    let Some(lower) = host.block_entity(level, pos).and_then(|entity| entity.data(host)) else { return };
    let Some(upper) = host.block_entity(level, upper_pos) else { return };
    let Some(mut saved) = upper.data(host) else { return };
    let previous = saved.clone();
    sync_upper(&lower, &mut saved);
    if saved != previous {
        let _ = upper.replace_data(host, saved);
    }
}

pub(crate) fn load(host:&mut dyn ServerHost, entity:BlockEntityRef, registry:&GateRegistry) {
    let Some(level)=entity.level(host) else {return};
    let Some(pos)=entity.position(host) else {return};
    let Some(state)=level.block_state(host,pos).and_then(|s|host.block_state_string(s)) else {return};
    let Some(half)=property(&state,"half") else {return};
    let Some(mut data)=entity.data(host) else {return};
    let original=data.clone();
    if half=="upper" {
        let Some(lower)=other_half(&state,pos) else {return};
        let Some(lower_state)=level.block_state(host,lower).and_then(|s|host.block_state_string(s)) else {return};
        if property(&lower_state,"half")!=Some("lower") || state.split('[').next()!=lower_state.split('[').next() {return}
        let Some(src)=host.block_entity(level,lower).and_then(|e|e.data(host)) else {return};
        sync_upper(&src, &mut data);
    } else if half=="lower" {
        migrate_legacy_dimension(&mut data);
        if data.get(&"generation_step".into()) == Some(&Tag::Byte(src::READY)) {
            if let Some(table)=text(&data,"address_table") {
                if let Some(address)=choose(host,level,&table) {data.insert("address".into(),address);}
                data.remove(&"address_table".into());
            }
            if !data.contains_key(&"symbols".into()) {
                let dim=level.dimension_id();
                let symbols=crate::unity_growth::glyphs(host, &dim).symbols
                    .or_else(|| universe::route_dimension(&dim).and_then(|r|r.symbols))
                    .unwrap_or_else(||src::DEFAULT_SYMBOLS.into());
                data.insert("symbols".into(),Tag::String(symbols.as_str().into()));
            }
            data.insert("generation_step".into(),Tag::Byte(src::GENERATED));
        }
        if let Some(Tag::Compound(address))=data.get_mut(&"address".into()) {
            if let Some(values)=resolve(address,registry) {address.insert("address".into(),Tag::IntArray(values));}
        }
    }
    if data!=original && entity.replace_data(host,data.clone()).is_err() {return}
    // Chunk deserialization may load the upper half before its lower partner.
    if half == "lower" {
        sync_display(host, level, pos);
    }
}

