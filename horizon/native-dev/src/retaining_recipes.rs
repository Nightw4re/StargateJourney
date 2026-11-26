//! Crafting adapter for the original NBT-retaining shaped recipes.

use std::collections::{HashMap, HashSet};
use std::sync::RwLock;

use mod_api::serde_json::{self, Value};
use mod_api::{
    ComponentTypesEvent, Compound, CraftingGrid, CraftingRecipeCodec, CraftingRecipeKind, Host,
    HostSide, Identifier, ItemKey, ItemStack, Registrar, Tag, TagsUpdatedEvent,
};

#[path = "retaining_recipes_generated.rs"]
mod generated;

use generated::{
    COMPONENT_ENERGY_ITEMS, ENERGY_BLOCKS, ENERGY_COMPONENT, ENERGY_NBT, INTERFACES, SERIALIZER,
    KNOWN_INPUTS, TAGS, TARGET_COMPONENT, TARGET_NBT, UNSUPPORTED_ENERGY_ITEMS, ZPM_DEFAULT, ZPM_ITEMS,
};

const BLOCK_ENTITY_DATA: &str = "minecraft:block_entity_data";

#[derive(Default)]
struct Resolved {
    tags: HashMap<String, HashSet<ItemKey>>,
    defaults: HashMap<ItemKey, Compound>,
}

// Matching/assembly callbacks have no host. Integrated-server tags are shared
// by both crafting predictions and authoritative crafting, just as the SDK
// shares tag-dependent caches across the two notices in a single-player world.
static RESOLVED: RwLock<Option<Resolved>> = RwLock::new(None);

pub(crate) fn component_types(event: &mut ComponentTypesEvent<'_>) {
    event.types.push(TARGET_COMPONENT.to_owned());
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    registrar.register_crafting_recipe_serializer(SERIALIZER, Retaining);
}

pub(crate) fn tags_updated(host: HostSide<'_>, event: &TagsUpdatedEvent) {
    if !event.cause.should_update_static_data() {
        return;
    }
    let host: &dyn Host = match host {
        HostSide::Client(host) => host,
        HostSide::Server(host) => host,
    };
    let mut definitions = Resolved::default();
    for &tag in TAGS {
        let Some(items) = Identifier::parse(tag).ok()
            .and_then(|id| host.tags().key(&id))
            .and_then(|key| host.tags().items(key))
        else {
            continue;
        };
        definitions.tags.insert(tag.to_owned(), items.into_iter().collect());
    }
    for &id in ENERGY_BLOCKS.iter().chain(COMPONENT_ENERGY_ITEMS.iter()).chain(ZPM_ITEMS.iter()) {
        let Some(item) = Identifier::parse(id).ok().and_then(|id| host.item_key(&id)) else {
            continue;
        };
        let defaults: Compound = [BLOCK_ENTITY_DATA, ENERGY_COMPONENT].into_iter()
            .filter_map(|component| Some((component.into(), host.item_default_component(item, component)?)))
            .collect();
        if !defaults.is_empty() {
            definitions.defaults.insert(item, defaults);
        }
    }
    *RESOLVED.write().unwrap_or_else(|error| error.into_inner()) = Some(definitions);
}

// Grid dimensions, row-major allowed alternatives (empty vector = empty slot),
// output identifier/count and the original JSON for synchronization.
type Recipe = ((u32, u32), Vec<Vec<String>>, (String, u32), String);

struct Retaining;

impl CraftingRecipeKind for Retaining {
    type Value = Recipe;

    fn codec(&self) -> Option<CraftingRecipeCodec<Recipe>> {
        Some(CraftingRecipeCodec::wire())
    }

    fn decode(&self, json: &str) -> Result<Recipe, String> {
        decode_recipe(json)
    }

    fn write(&self, recipe: &Recipe) -> Result<String, String> {
        Ok(recipe.3.clone())
    }

    fn matches(&self, recipe: &Recipe, grid: CraftingGrid) -> bool {
        let cache = RESOLVED.read().unwrap_or_else(|error| error.into_inner());
        if grid.cells.iter().flatten().any(|stack| {
            !mod_api::__private::item_key_id(stack.item()).is_some_and(|id| supported_input(&id))
        }) { return false; }
        let resolve = |ingredient: &str, item| {
            if let Some(tag) = ingredient.strip_prefix('#') {
                cache.as_ref().and_then(|cache| cache.tags.get(tag))
                    .is_some_and(|members| members.contains(&item))
            } else {
                mod_api::__private::item_key_id(item).as_deref() == Some(ingredient)
            }
        };
        let items: Vec<_> = grid.cells.iter().map(|slot| slot.as_ref().map(ItemStack::item)).collect();
        matches_grid(recipe, (grid.width, grid.height), &items, resolve)
    }

    fn assemble(&self, recipe: &Recipe, grid: CraftingGrid) -> Option<ItemStack> {
        let cache = RESOLVED.read().unwrap_or_else(|error| error.into_inner());
        let defaults = |item: ItemKey| cache.as_ref().and_then(|cache| cache.defaults.get(&item));
        let mut energy = 0i64;
        let mut target = -1;
        for stack in grid.cells.iter().flatten() {
            let item = stack.item();
            let id = mod_api::__private::item_key_id(item)?;
            let data = stack.components().map(|components| components.as_nbt());
            let retained = retained_input(&id, data, defaults(item))?;
            energy = energy.wrapping_add(retained.0);
            if let Some(input_target) = retained.1 {
                target = target.max(input_target);
            }
        }
        let (id, count) = &recipe.2;
        let item = mod_api::__private::item_key(id)?;
        let mut result = ItemStack::new(item, *count)?;
        let data = defaults(item).and_then(|patch| optional_compound(patch.get(&BLOCK_ENTITY_DATA.into())));
        result.set_components(result_patch(id, data, energy, target)).ok()?;
        Some(result)
    }
}

fn decode_recipe(json: &str) -> Result<Recipe, String> {
    let value: Value = serde_json::from_str(json).map_err(|error| error.to_string())?;
    let pattern = value["pattern"].as_array().ok_or("missing pattern")?;
    let pattern: Vec<_> = pattern.iter().map(|row| row.as_str().ok_or("invalid pattern row"))
        .collect::<Result<Vec<_>, _>>()?;
    let width = pattern.first().map_or(0, |row| row.len());
    if !(1..=3).contains(&pattern.len()) || !(1..=3).contains(&width)
        || pattern.iter().any(|row| !row.is_ascii() || row.len() != width)
    {
        return Err("invalid 1–3 by 1–3 shaped pattern".into());
    }
    let mut defined = HashMap::new();
    for (symbol, ingredient) in value["key"].as_object().ok_or("missing ingredient keys")? {
        if symbol.len() != 1 || symbol == " " || !symbol.is_ascii() {
            return Err(format!("invalid ingredient symbol {symbol:?}"));
        }
        let mut alternatives = Vec::new();
        decode_ingredient(ingredient, &mut alternatives)?;
        if alternatives.is_empty() {
            return Err(format!("no ingredient for {symbol:?}"));
        }
        defined.insert(symbol.as_bytes()[0], alternatives);
    }
    let filled: Vec<_> = pattern.iter().enumerate().flat_map(|(y, row)| {
        row.bytes().enumerate().filter_map(move |(x, symbol)| (symbol != b' ').then_some((x, y)))
    }).collect();
    let left = filled.iter().map(|(x, _)| x).min().copied().ok_or("empty pattern")?;
    let right = filled.iter().map(|(x, _)| x).max().copied().ok_or("empty pattern")?;
    let top = filled.iter().map(|(_, y)| y).min().copied().ok_or("empty pattern")?;
    let bottom = filled.iter().map(|(_, y)| y).max().copied().ok_or("empty pattern")?;
    let mut symbols = HashSet::new();
    let mut slots = Vec::new();
    for row in &pattern[top..=bottom] {
        for &symbol in &row.as_bytes()[left..=right] {
            if symbol == b' ' {
                slots.push(Vec::new());
                continue;
            }
            symbols.insert(symbol);
            slots.push(defined.get(&symbol).ok_or("undefined ingredient symbol")?.clone());
        }
    }
    if symbols.len() != defined.len() {
        return Err("unused ingredient symbol".into());
    }
    let result = value["result"].as_object().ok_or("missing result")?;
    let id = result.get("id").and_then(Value::as_str).ok_or("missing result item")?;
    if !ENERGY_BLOCKS.contains(&id) || result.keys().any(|key| key != "id" && key != "count") {
        return Err("result must be a Java energy block item without extra recipe components".into());
    }
    let count = result.get("count").map_or(Some(1), Value::as_u64)
        .filter(|count| (1..=99).contains(count)).ok_or("invalid result count")?;
    Ok((((right - left + 1) as u32, (bottom - top + 1) as u32), slots,
        (id.to_owned(), count as u32), json.to_owned()))
}

fn decode_ingredient(value: &Value, items: &mut Vec<String>) -> Result<(), String> {
    let option = match value {
        Value::String(id) => id.clone(),
        Value::Array(entries) => {
            for entry in entries {
                decode_ingredient(entry, items)?;
            }
            return Ok(());
        }
        Value::Object(entry) if entry.len() == 1 => {
            if let Some(item) = entry.get("item").and_then(Value::as_str) {
                item.to_owned()
            } else if let Some(tag) = entry.get("tag").and_then(Value::as_str) {
                format!("#{tag}")
            } else {
                return Err("unsupported ingredient predicate".into());
            }
        }
        _ => return Err("unsupported ingredient predicate".into()),
    };
    let id = option.strip_prefix('#').unwrap_or(&option);
    let id = Identifier::parse(id).map_err(|error| error.to_string())?.to_string();
    if option.starts_with('#') {
        if !TAGS.contains(&id.as_str()) {
            return Err(format!("item tag {id} was not discovered by the Java recipe converter"));
        }
        items.push(format!("#{id}"));
    } else {
        items.push(id);
    }
    Ok(())
}

fn matches_grid<K: Copy>(
    recipe: &Recipe,
    (width, height): (u32, u32),
    cells: &[Option<K>],
    contains: impl Fn(&str, K) -> bool,
) -> bool {
    let ((recipe_width, recipe_height), pattern, _, _) = recipe;
    let (recipe_width, recipe_height) = (*recipe_width, *recipe_height);
    if width < recipe_width || height < recipe_height || cells.len() != (width * height) as usize {
        return false;
    }
    (0..=height - recipe_height).any(|top| (0..=width - recipe_width).any(|left| {
        [false, true].into_iter().any(|mirrored| {
            cells.iter().enumerate().all(|(index, item)| {
                let x = (index as u32 % width).checked_sub(left).filter(|&x| x < recipe_width);
                let y = (index as u32 / width).checked_sub(top).filter(|&y| y < recipe_height);
                let (Some(x), Some(y)) = (x, y) else { return item.is_none() };
                let x = if mirrored { recipe_width - 1 - x } else { x };
                let allowed = &pattern[(y * recipe_width + x) as usize];
                match item {
                    Some(item) => allowed.iter().any(|candidate| contains(candidate, *item)),
                    None => allowed.is_empty(),
                }
            })
        })
    }))
}

fn optional_compound(value: Option<&Tag>) -> Option<&Compound> {
    match value {
        Some(Tag::Compound(data)) => Some(data),
        _ => None,
    }
}

fn long(value: Option<&Tag>) -> Option<i64> {
    match value {
        Some(Tag::Long(value)) => Some(*value),
        _ => None,
    }
}

fn effective<'a>(patch: Option<&'a Compound>, defaults: Option<&'a Compound>, key: &str) -> Option<&'a Tag> {
    if let Some(patch) = patch {
        if let Some(value) = patch.get(&key.into()) {
            return Some(value);
        }
        if patch.contains_key(&format!("!{key}").as_str().into()) {
            return None;
        }
    }
    defaults.and_then(|defaults| defaults.get(&key.into()))
}

fn supported_input(id: &str) -> bool {
    KNOWN_INPUTS.binary_search(&id).is_ok() && !UNSUPPORTED_ENERGY_ITEMS.contains(&id)
}

fn retained_input(id: &str, patch: Option<&Compound>, defaults: Option<&Compound>) -> Option<(i64, Option<i64>)> {
    if !supported_input(id) {
        return None;
    }
    let component_energy = || long(effective(patch, defaults, ENERGY_COMPONENT)).unwrap_or(0);
    let capability = if ZPM_ITEMS.contains(&id) {
        long(effective(patch, defaults, ENERGY_COMPONENT)).unwrap_or_else(crate::energy_items::zpm_settings::crafting)
    } else if COMPONENT_ENERGY_ITEMS.contains(&id) { component_energy() } else { 0 };
    if !ENERGY_BLOCKS.contains(&id) {
        return Some((capability, None));
    }
    let data = optional_compound(effective(patch, defaults, BLOCK_ENTITY_DATA));
    let block_energy = data.and_then(|nbt| long(nbt.get(&ENERGY_NBT.into()))).unwrap_or_else(component_energy);
    let target = INTERFACES.contains(&id)
        .then(|| data.and_then(|nbt| long(nbt.get(&TARGET_NBT.into()))).unwrap_or(0));
    Some((capability.wrapping_add(block_energy), target))
}

fn result_patch(id: &str, data: Option<&Compound>, energy: i64, target: i64) -> Compound {
    if let Some(data) = data {
        let mut data = data.clone();
        data.insert(ENERGY_NBT.into(), Tag::Long(energy));
        if INTERFACES.contains(&id) {
            data.insert(TARGET_NBT.into(), Tag::Long(target));
        }
        return Compound::from([(BLOCK_ENTITY_DATA.into(), Tag::Compound(data))]);
    }
    let mut patch = Compound::from([(ENERGY_COMPONENT.into(), Tag::Long(energy))]);
    if INTERFACES.contains(&id) {
        patch.insert(TARGET_COMPONENT.into(), Tag::Long(target));
    }
    patch
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn grid_matches_trimmed_and_mirrored_shapes_with_strict_empty_spaces() {
        let json = r##"{
            "pattern": [" AB", " A ", "   "],
            "key": {"A":{"item":"minecraft:iron_ingot"},"B":{"tag":"sgjourney:naquadah"}},
            "result": {"id":"sgjourney:crystal_interface"}
        }"##;
        let recipe = decode_recipe(json).unwrap();
        let a = "minecraft:iron_ingot";
        let b = "sgjourney:naquadah";
        let contains = |candidate: &str, item| candidate.trim_start_matches('#') == item;
        let normal = [None, None, None, None, Some(a), Some(b), None, Some(a), None];
        assert!(matches_grid(&recipe, (3, 3), &normal, contains));
        let mirrored = [None, Some(b), Some(a), None, None, Some(a), None, None, None];
        assert!(matches_grid(&recipe, (3, 3), &mirrored, contains));
        let mut occupied_gap = mirrored;
        occupied_gap[4] = Some(b);
        assert!(!matches_grid(&recipe, (3, 3), &occupied_gap, contains));
        let mut extra_item = normal;
        extra_item[0] = Some(a);
        assert!(!matches_grid(&recipe, (3, 3), &extra_item, contains));
        assert_eq!(Retaining.write(&recipe).unwrap(), json);
    }

    #[test]
    fn input_prefers_saved_block_data_and_distinguishes_standalone_targets() {
        let component = Compound::from([
            (ENERGY_COMPONENT.into(), Tag::Long(13)),
            (TARGET_COMPONENT.into(), Tag::Long(99)),
        ]);
        assert_eq!(retained_input("sgjourney:crystal_interface", Some(&component), None), Some((13, Some(0))));
        assert_eq!(retained_input("sgjourney:advanced_energy_crystal", Some(&component), None), Some((13, None)));
        assert_eq!(retained_input("third_party:charged_ingot", Some(&component), None), None);
        assert_eq!(retained_input("sgjourney:naquadah_ingot", Some(&component), None), Some((0, None)));
        assert_eq!(retained_input(ZPM_ITEMS[0],None,None),Some((ZPM_DEFAULT,None)));
        assert_eq!(retained_input(ZPM_ITEMS[0],Some(&component),None),Some((13,None)));
        let mut compound = component.clone();
        compound.insert(BLOCK_ENTITY_DATA.into(), Tag::Compound(Compound::from([
            (ENERGY_NBT.into(), Tag::Long(4_000_000_000)),
            (TARGET_NBT.into(), Tag::Long(123)),
        ])));
        assert_eq!(retained_input("sgjourney:basic_interface", Some(&compound), None),
            Some((4_000_000_000, Some(123))));
        let wrong_type = Compound::from([(BLOCK_ENTITY_DATA.into(), Tag::Compound(Compound::from([
            (ENERGY_NBT.into(), Tag::Int(1700)),
            (TARGET_NBT.into(), Tag::Int(80)),
        ])))]);
        assert_eq!(retained_input("sgjourney:crystal_interface", Some(&wrong_type), Some(&component)),
            Some((13, Some(0))));
    }

    #[test]
    fn output_keeps_full_longs_and_writes_existing_block_data_without_discarding_it() {
        let energy = 5_000_000_000;
        let target = 4_900_000_000;
        let patch = result_patch("sgjourney:advanced_crystal_interface", None, energy, target);
        assert_eq!(long(patch.get(&ENERGY_COMPONENT.into())), Some(energy));
        assert_eq!(long(patch.get(&TARGET_COMPONENT.into())), Some(target));
        assert!(!patch.contains_key(&BLOCK_ENTITY_DATA.into()));

        let data = Compound::from([("id".into(), Tag::String("sgjourney:crystal_interface".into()))]);
        let patch = result_patch("sgjourney:crystal_interface", Some(&data), energy, target);
        let result = optional_compound(patch.get(&BLOCK_ENTITY_DATA.into())).unwrap();
        assert_eq!(result.get(&"id".into()), data.get(&"id".into()));
        assert_eq!(long(result.get(&ENERGY_NBT.into())), Some(energy));
        assert_eq!(long(result.get(&TARGET_NBT.into())), Some(target));
        assert_eq!(patch.len(), 1);
    }
}
