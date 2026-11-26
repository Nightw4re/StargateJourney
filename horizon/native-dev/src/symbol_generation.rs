//! Resolve upstream SymbolBlockEntity tables with the level's authoritative random stream.
use mod_api::{BlockEntityRef, Compound, LevelRef, RandomSource, ServerHost, Tag};
use super::{POINT_OF_ORIGIN, paper};
use crate::universe;

#[derive(Clone, Copy)]
enum Choice<'a> {
    Origin(&'a str),
    Number(Option<&'a str>, i32, i32),
}

include!("symbol_generation_generated.rs");

#[path="symbol_reload.rs"] pub(crate) mod reload;
fn weighted<T:Copy>(entries:&[(T,i32)],next:impl FnMut()->f32)->Option<T>{weighted_ref(entries,next).copied()}
fn weighted_ref<T>(entries: &[(T, i32)], mut next: impl FnMut() -> f32) -> Option<&T> {
    let mut total: i32 = 0;
    let mut output = None;
    for (value, weight) in entries {
        let weight=*weight;
        total = total.wrapping_add(weight);
        if next() <= weight as f32 / total as f32 {
            output = Some(value);
        }
    }
    output
}

fn key(data: &Compound, tag: &str) -> Option<String> {
    match data.get(&tag.into())? {
        Tag::String(value) => value.to_string().ok(),
        _ => None,
    }
}

fn origin_table(table: Option<&str>, random: &mut impl RandomSource) -> Option<&'static str> {
    let table = table?;
    let (_, entries) = ORIGINS.iter().find(|(id, _)| *id == table)?;
    weighted(entries, || random.next_float())
}

struct Location {
    tables:Option<std::sync::Arc<reload::Tables>>,
    local_origin: String,
    level_table: Option<String>,
    galaxy_table: Option<String>,
    symbols: String,
}

impl Location {
    fn in_dimension(host:&dyn ServerHost,dimension: &str) -> Self {
        let glyphs = crate::unity_growth::glyphs(host, dimension);
        let region = universe::route_dimension(dimension);
        let galaxy_table = region.as_ref().and_then(|region| region.first_galaxy())
            .and_then(universe::galaxy_origin_table);
        Self {
            tables:reload::active(host),
            local_origin: glyphs.origin
                .or_else(|| region.as_ref().and_then(|region| region.origin.clone())).unwrap_or_else(||DEFAULT_ORIGIN.into()),
            level_table: glyphs.origin_table,
            galaxy_table,
            symbols: glyphs.symbols
                .or_else(|| region.and_then(|region| region.symbols)).unwrap_or_else(||DEFAULT_SYMBOLS.into()),
        }
    }

    fn origin_table(&self,table:Option<&str>,rng:&mut impl RandomSource)->Option<&str>{
        if let Some(tables)=&self.tables{return tables.origin(table?,||rng.next_float())}
        origin_table(table,rng)
    }

    fn symbol(&self,table:&str,rng:&mut impl RandomSource)->Option<Choice<'_>>{
        if let Some(tables)=&self.tables{return tables.symbol(table,||rng.next_float())}
        SYMBOLS.iter().find(|(id,_)|*id==table).and_then(|(_,entries)|weighted(entries,||rng.next_float()))
    }

    fn random_origin(&self, rng: &mut impl RandomSource) -> &str {
        self.origin_table(self.level_table.as_deref(), rng)
            .or_else(|| self.origin_table(self.galaxy_table.as_deref(), rng))
            .unwrap_or(DEFAULT_ORIGIN)
    }
}

pub(crate) fn classic_kit(host: &mut dyn ServerHost, level: LevelRef) -> Option<Compound> {
    let location = Location::in_dimension(host, level.dimension_id());
    level.with_random(host, |rng| Compound::from([
        (paper::ORIGIN_TAG.into(), Tag::String(location.random_origin(rng).into())),
        (paper::SYMBOLS_TAG.into(), Tag::String(location.symbols.as_str().into())),
    ]))
}

fn generate(data: &mut Compound, location: &Location, random: &mut impl RandomSource) {
    if let Some(table) = key(data, SYMBOL_TABLE) {
        let choice = location.symbol(&table,random);
        match choice {
            Some(Choice::Origin(id)) => {
                data.insert(paper::GLYPH_TAG.into(), Tag::String(id.into()));
                data.insert(paper::NUMBER_TAG.into(), Tag::Int(POINT_OF_ORIGIN));
            }
            Some(Choice::Number(symbols, min, max)) => {
                let id = symbols.unwrap_or(&location.symbols);
                data.insert(paper::SYMBOLS_TAG.into(), Tag::String(id.into()));
                let offset = random.next_int_bound(max - min + 1).expect("generated symbol bounds are positive");
                let number = min + offset;
                data.insert(paper::NUMBER_TAG.into(), Tag::Int(number));
            }
            None => {}
        }
        data.remove(&SYMBOL_TABLE.into());
    }
    if let Some(table) = key(data, POINT_OF_ORIGIN_TABLE) {
        if let Some(origin) = location.origin_table(Some(&table), random) {
            data.insert(paper::GLYPH_TAG.into(), Tag::String(origin.into()));
        }
        data.remove(&POINT_OF_ORIGIN_TABLE.into());
    }
    data.remove(&GENERATION_STEP.into());
}

fn fill_defaults(data: &mut Compound, location: &Location, random: &mut impl RandomSource) {
    if key(data, paper::GLYPH_TAG).is_none() {
        data.insert(paper::GLYPH_TAG.into(), Tag::String(location.random_origin(random).into()));
    }
    if key(data, paper::SYMBOLS_TAG).is_none() {
        data.insert(paper::SYMBOLS_TAG.into(), Tag::String(location.symbols.as_str().into()));
    }
}

pub(super) fn on_load(host: &mut dyn ServerHost, entity: BlockEntityRef) {
    let Some(level) = entity.level(host) else { return };
    let Some(mut data) = entity.data(host) else { return };
    let before = data.clone();
    let location = Location::in_dimension(host,level.dimension_id());
    let _ = level.with_random(host, |random| {
        if data.get(&GENERATION_STEP.into()) == Some(&Tag::Byte(READY)) {
            generate(&mut data, &location, random);
        }
        fill_defaults(&mut data, &location, random);
    });
    if data != before {
        let _ = entity.replace_data(host, data);
    }
}

pub(super) fn placed(host: &mut dyn ServerHost, level: LevelRef, entity: BlockEntityRef, item_data: &Compound) {
    if matches!(item_data.get(&GENERATION_STEP.into()), Some(Tag::Byte(step)) if *step != GENERATED) {
        return;
    }
    let location = Location::in_dimension(host,level.dimension_id());
    let Some(mut data) = entity.data(host) else { return };
    let before = data.clone();
    let _ = level.with_random(host, |random| {
        if key(item_data, POINT_OF_ORIGIN_TABLE).is_some() || key(item_data, SYMBOL_TABLE).is_some() {
            generate(&mut data, &location, random);
        } else if item_data.contains_key(&LOCAL_POINT_OF_ORIGIN.into()) {
            data.insert(paper::GLYPH_TAG.into(), Tag::String(location.local_origin.as_str().into()));
            data.insert(paper::NUMBER_TAG.into(), Tag::Int(POINT_OF_ORIGIN));
        } else if item_data.contains_key(&RANDOM_POINT_OF_ORIGIN.into()) {
            let origin = location.random_origin(random);
            data.insert(paper::GLYPH_TAG.into(), Tag::String(origin.into()));
            data.insert(paper::NUMBER_TAG.into(), Tag::Int(POINT_OF_ORIGIN));
        } else if let Some(Tag::Int(number)) = item_data.get(&paper::NUMBER_TAG.into()) {
            data.insert(paper::NUMBER_TAG.into(), Tag::Int(*number));
        }
        for tag in [paper::GLYPH_TAG, paper::SYMBOLS_TAG] {
            if let Some(value @ Tag::String(_)) = item_data.get(&tag.into()) {
                data.insert(tag.into(), value.clone());
            }
        }
        data.remove(&LOCAL_POINT_OF_ORIGIN.into());
        data.remove(&RANDOM_POINT_OF_ORIGIN.into());
        fill_defaults(&mut data, &location, random);
    });
    if data != before {
        let _ = entity.replace_data(host, data);
    }
}

#[cfg(test)]
#[test]
fn weighting_consumes_one_sample_per_entry_and_matches_the_java_equality() {
    let mut draws = [1.0, 0.99, 0.25].into_iter();
    assert_eq!(weighted(&[("first", 1), ("second", 2), ("last", 1)], || draws.next().unwrap()), Some("last"));
    assert!(draws.next().is_none());
    assert_eq!(weighted::<i32>(&[], || panic!("empty tables must consume no randomness")), None);
}
