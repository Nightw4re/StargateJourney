use std::collections::BTreeSet;

use mod_api::{Identifier, PackType, ServerHost, Suggestion, TabCompleteEvent, Text};

use crate::commands_generated::{DIMENSION_COMMANDS, DimensionCommand};
use crate::worldgen_generated::PACK_DIMENSIONS;

const STOCK_DIMENSIONS: [&str; 3] = ["minecraft:overworld", "minecraft:the_end", "minecraft:the_nether"];

fn dimensions(host: &dyn ServerHost) -> BTreeSet<String> {
    let installed = PACK_DIMENSIONS.iter().copied().filter(|id| has_world_definition(host, id));
    let registered = host.registry_entries("minecraft:dimension").into_iter().flatten();
    STOCK_DIMENSIONS.into_iter()
        .chain(installed)
        .map(str::to_owned)
        .chain(registered.map(|id| id.to_string()))
        .collect()
}

/// Java creates a server level for every installed level stem at startup. Horizon opens levels lazily.
pub(super) fn effective_dimensions(host: &dyn ServerHost) -> BTreeSet<String> {
    let loaded = host.levels().list_levels().into_iter().map(|level| level.dimension_id().to_owned());
    let registered = host.registry_entries("minecraft:dimension").into_iter().flatten().map(|id| id.to_string());
    effective_dimension_ids(loaded, registered, PACK_DIMENSIONS, |id| has_world_definition(host, id))
}

fn effective_dimension_ids(
    loaded: impl IntoIterator<Item=String>, registered: impl IntoIterator<Item=String>,
    converted: &[&str], installed: impl Fn(&str) -> bool,
) -> BTreeSet<String> {
    loaded.into_iter().chain(registered)
        .chain(converted.iter().copied().filter(|id| installed(id)).map(str::to_owned)).collect()
}

pub(super) fn is_known(host: &dyn ServerHost, id: &str) -> bool {
    STOCK_DIMENSIONS.contains(&id) || host.level(id).is_some() || has_world_definition(host, id)
        || host.registry_entries("minecraft:dimension").into_iter().flatten().any(|key| key.to_string() == id)
}

pub(crate) fn has_world_definition(host: &dyn ServerHost, id: &str) -> bool {
    world_definition_file(id).is_some_and(|resource| host.resource(PackType::ServerData, &resource).is_some())
}

fn world_definition_file(id: &str) -> Option<Identifier> {
    let (namespace, path) = id.split_once(':')?;
    if path.split('/').any(|part| matches!(part, "" | "." | "..")) {
        return None;
    }
    Identifier::parse(&format!("{namespace}:dimension/{path}.json")).ok()
}

fn dimension_argument(command: &str, range: [usize; 2]) -> Option<(&'static DimensionCommand, &str)> {
    let [start, end] = range;
    let head = command.get(..start)?.trim_start_matches('/');
    let prefix = command.get(start..end)?;
    let command = DIMENSION_COMMANDS.iter()
        .find(|entry| head.split_ascii_whitespace().eq(entry.path))?;
    (!prefix.contains(char::is_whitespace)).then_some((command, prefix))
}

fn matches_prefix(id: &str, prefix: &str) -> bool {
    id.starts_with(prefix) || (!prefix.contains(':')
        && id.split_once(':').is_some_and(|(_, path)| path.starts_with(prefix)))
}

pub(super) fn complete(host: &mut dyn ServerHost, event: &mut TabCompleteEvent<'_>, registry: &crate::gate_registry::GateRegistry) {
    let [start, end] = event.range;
    let Some(head) = event.command.get(..start) else { return };
    let Some(prefix) = event.command.get(start..end) else { return };
    if prefix.contains(char::is_whitespace) { return; }
    let command = dimension_argument(event.command, event.range).map(|(command, _)| command);
    let required = command.map(|c| c.permission)
        .or_else(|| crate::gate_admin::dimension_permission(head.trim_start_matches('/')));
    let Some(required) = required else { return };
    let permission = host.player(event.player)
        .and_then(|player| player.permission_level(host))
        .unwrap_or(0);
    if permission < required {
        return;
    }
    let mut candidates = if command.is_some() { dimensions(host) } else { effective_dimensions(host) };
    if command.is_some_and(|cmd| matches!(cmd.handler, crate::commands_generated::Handler::ListGates)) {
        candidates.extend(registry.listed_dimensions());
    }
    for id in candidates.into_iter().filter(|id| matches_prefix(id, prefix)) {
        if !event.suggestions.iter().any(|existing| existing.range == (start, end) && existing.text == id) {
            event.suggestions.push(Suggestion::new((start, end), id));
        }
    }
}

pub(super) fn list_transporters(host: &mut dyn ServerHost, dimension: &str) {
    use mod_api::text::{TextClick, TextHover};
    use crate::commands_generated::{DIMENSION_COLOR, RING_COPY, RING_EMPTY, RING_HEADER, RING_HOVER,
        RING_ID_COLOR, RING_ID_DIVIDER, RING_LABEL_SPACE, RING_POS_COLOR, RING_POS_LABELS, RING_SEPARATOR};
    let devices = crate::ring_route::identity::devices_in(dimension);
    let label = if devices.is_empty() { RING_EMPTY } else { RING_HEADER };
    let mut name = Text::literal(dimension.to_owned());
    name.style.color = Some(DIMENSION_COLOR.to_owned());
    let _ = host.commands().feedback(Text::translate(label, vec![name]));
    if devices.is_empty() { return }
    let _ = host.commands().feedback(Text::literal(RING_SEPARATOR));
    for (pos, symbols) in devices {
        let id = symbols.map(|n| n.to_string()).join(RING_ID_DIVIDER);
        let [x, y, z] = pos.map(|n| f64::from(n) + 0.5);
        let full_id = format!("{RING_ID_DIVIDER}{id}{RING_ID_DIVIDER}");
        let mut row = Text::literal(full_id.clone());
        row.style.color = Some(RING_ID_COLOR.to_owned());
        if RING_COPY {
            row.style.click = Some(TextClick::CopyToClipboard(full_id));
            row.style.hover = Some(TextHover::Text(Box::new(Text::translate(RING_HOVER, vec![]))));
        }
        let [a, b, c, d] = RING_POS_LABELS;
        let mut coordinates = Text::literal(format!("{a}{x}{b}{y}{c}{z}{d}"));
        coordinates.style.color = Some(RING_POS_COLOR.to_owned());
        row.children.push(Text::literal(RING_LABEL_SPACE));
        row.children.push(coordinates);
        let _ = host.commands().feedback(row);
    }
    let _ = host.commands().feedback(Text::literal(RING_SEPARATOR));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn completion_only_targets_the_generated_dimension_argument() {
        let path = DIMENSION_COMMANDS[0].path.join(" ");
        let start = path.len() + 1;
        let command = format!("{path} sgjourney:at");
        assert_eq!(dimension_argument(&command, [start, command.len()]).unwrap().1, "sgjourney:at");
        assert!(dimension_argument(&command, [0, 3]).is_none());
        assert!(dimension_argument("someOtherCommand sgjourney:at", [17, 28]).is_none());
    }

    #[test]
    fn completions_accept_both_unqualified_and_namespaced_prefixes() {
        assert!(matches_prefix("sgjourney:athos", "at"));
        assert!(matches_prefix("sgjourney:athos", "sgjourney:at"));
        assert!(!matches_prefix("sgjourney:athos", "minecraft:at"));
    }

    #[test]
    fn dimension_lookup_uses_the_level_stem_in_its_resource_namespace() {
        let path = world_definition_file("sgjourney:athos").unwrap();
        assert_eq!(path.to_string(), "sgjourney:dimension/athos.json");
        assert!(world_definition_file("sgjourney:../other").is_none());
    }
}
