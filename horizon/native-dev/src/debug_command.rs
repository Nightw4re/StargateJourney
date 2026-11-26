//! Read-only snapshot of the port's real server diagnostic tables.
use std::collections::{BTreeMap, BTreeSet};
use mod_api::{Command, Flow, RegisterCommandsEvent, RunModCommandEvent, ServerHost, Text};
use crate::commands_generated::{DebugAction, DEBUG_ADDRESS_DIVIDER, DEBUG_COMMAND, DEBUG_DATAPACK_REGION_GENERATED,
    DEBUG_GALAXY_PREFIX, DEBUG_GALAXY_REGION_ROW, DEBUG_PRINTED, DEBUG_REGION_ROW, DEBUG_ROWS};
use crate::{dhd::Dialling, universe};

fn region_address(symbols: &[u8]) -> String {
    use std::fmt::Write;
    let divider = DEBUG_ADDRESS_DIVIDER;
    let mut address = String::from(divider);
    for symbol in symbols { write!(&mut address, "{symbol}{divider}").expect("writing to String"); }
    address
}

pub(crate) fn register(event: &mut RegisterCommandsEvent<'_>) {
    event.commands.push(Command::op(DEBUG_COMMAND.0, DEBUG_COMMAND.1));
}

pub(crate) fn run(host: &mut dyn ServerHost, event: &RunModCommandEvent<'_>, dial: &Dialling) -> Flow {
    if !event.command.literals.iter().map(String::as_str).eq(DEBUG_COMMAND.0.split_whitespace()) {
        return Flow::Continue;
    }
    let loaded: BTreeSet<_> = host.levels().list_levels().into_iter()
        .map(|l| l.dimension_id().to_owned()).collect();
    let saved: BTreeSet<_> = universe::saved_dimensions().into_iter().collect();
    let dimensions: BTreeSet<_> = loaded.union(&saved).cloned().collect();
    let snapshot = dial.registry.debug_gates();
    let gates = snapshot.as_deref().unwrap_or_default();
    let regional = universe::debug_region_addresses();
    let rings = crate::ring_route::identity::debug_devices();
    let mut lines = Vec::new();
    for action in DEBUG_ROWS {
        match action {
            DebugAction::Heading(title) => lines.push((*title).to_owned()),
            DebugAction::Locations => for dim in &dimensions {
                let region = universe::route_dimension(dim).map(|r|r.id);
                lines.push(format!("- |{dim}| region={region:?} loaded={} saved_mapping={}",loaded.contains(dim),saved.contains(dim)));
            },
            DebugAction::Regions => if let Some(entries) = &regional {
                let [prefix, status_end, separator] = DEBUG_REGION_ROW;
                for row in entries.iter().filter(|row| row.galaxy.is_empty()) {
                    let address = region_address(&row.address);
                    let name = row.name.as_deref().unwrap_or(&row.region);
                    lines.push(format!("{prefix}{DEBUG_DATAPACK_REGION_GENERATED}{status_end}{address}{separator}{name}"));
                }
            } else { lines.push("Native saved address index unavailable".into()); },
            DebugAction::Galaxies => {
                let mut galaxies: BTreeMap<String, Vec<_>> = universe::galaxy_ids().into_iter().map(|id|(id,Vec::new())).collect();
                for row in regional.iter().flatten().filter(|row| !row.galaxy.is_empty()) {
                    galaxies.entry(row.galaxy.clone()).or_default().push(row);
                }
                let [prefix, separator] = DEBUG_GALAXY_REGION_ROW;
                for (galaxy, members) in galaxies {
                    lines.push(format!("{DEBUG_GALAXY_PREFIX}{galaxy}"));
                    for row in members {
                        let address = region_address(&row.address);
                        let name = row.name.as_deref().unwrap_or(&row.region);
                        lines.push(format!("{prefix}{address}{separator}{name}"));
                    }
                }
            },
            DebugAction::Gates | DebugAction::RegionGates | DebugAction::DimensionGates if snapshot.is_none() => {
                lines.push("Native saved gate index unavailable".into());
            }
            DebugAction::Gates => for (dim,pos,address) in gates {lines.push(format!("- {address} {dim} {pos:?}"));},
            DebugAction::RegionGates | DebugAction::DimensionGates => {
                let mut groups = BTreeMap::<String, Vec<String>>::new();
                for (dim,pos,address) in gates {
                    let key = if matches!(action,DebugAction::RegionGates) {
                        universe::route_dimension(dim).map(|r|r.id).unwrap_or_else(||"(unassigned)".into())
                    } else {dim.to_string()};
                    groups.entry(key).or_default().push(format!("--- {pos:?} {address}"));
                }
                for (key, rows) in groups { lines.push(key); lines.extend(rows); }
            }
            DebugAction::Connections => {
                lines.push("Native active endpoints, archived connection UUIDs and timing.".into());
                lines.extend(dial.connections.debug_rows());
            }
            DebugAction::Transporters | DebugAction::DimensionTransporters => {
                let Some(devices) = &rings else {
                    lines.push("Native saved transporter index unavailable".into());
                    continue;
                };
                let mut previous = None;
                for (dim,pos,id) in devices {
                    if matches!(action, DebugAction::DimensionTransporters) && previous != Some(dim) {
                        lines.push(format!("Dimension: {dim}"));
                        previous = Some(dim);
                    }
                    lines.push(format!("- {dim} {pos:?} {}",id.map(|n|n.to_string()).join(crate::commands_generated::RING_ID_DIVIDER)));
                }
            }
            DebugAction::Conduits => {
                lines.push("Reachable native cable graph cached by energy transfers:".into());
                lines.extend(crate::cable_models::debug_rows(host));
                lines.extend(crate::cable_models::java_debug_rows(host));
            }
        }
    }
    println!("{}", lines.join("\n"));
    let _ = host.commands().feedback(Text::literal(DEBUG_PRINTED));
    Flow::Cancel
}
