//! Render client-localized source tooltips from a server-side panel snapshot.
use mod_api::{BlockEntityRef, ClientHost, Compound, LevelRef, ServerHost, Text};

use super::{hit, panel_energy, power, ui, Pos, WORDS};

#[derive(Clone, Copy)]
enum Field { Plain, Gauge, Target, Rate, Range, Reach, Stored, LinkRange, Restricted, Networks, Interdimensional }
#[derive(Clone, Copy)]
enum Style { Standalone, Argument, Append }
include!("ring_tooltips_generated.rs");

pub(super) fn append(host: &dyn ServerHost, level: LevelRef, pos: Pos, entity: BlockEntityRef, data: &Compound, values: &mut Vec<i32>) {
    let [target, rate] = power::limits(host, entity, data);
    let route = crate::ring_route::panel_route_info(host, level, pos);
    let (range, reach, stored, restricted, interdimensional, networks) = match route {
        Some(r) => (r.range, r.reach, r.stored, r.restricted, r.interdimensional, r.networks),
        None => (0, 0, -1, false, false, super::frequencies(host, level, pos)),
    };
    // The private payload carries full 64-bit energies as pairs, independently
    // of the short menu data slots used for the launcher gauge and buttons.
    for v in [panel_energy(data), target, rate, range, reach, stored] {
        values.extend([v as i32, (v >> 32) as i32]);
    }
    values.push(i32::from(restricted));
    values.push(i32::from(interdimensional));
    values.extend(networks);
}

pub(super) fn show(host: &dyn ClientHost, at: [f32; 2], values: &[i32], lines: &mut Vec<String>) -> bool {
    let Some((_, rows)) = GROUPS.iter().find(|(rect, _)| hit(*rect, at)) else { return false };
    let data = values.get(2 + ui::COUNT * WORDS..).unwrap_or_default();
    let num = |i: usize| data.get(i*2..i*2+2).map(|w| (i64::from(w[1]) << 32) | i64::from(w[0] as u32));
    for &(key, field, style) in *rows {
        let value = match field {
            Field::Plain => Some(String::new()),
            Field::Gauge => num(0).map(|v| format!("{v} FE/{} FE", ui::CAPACITY)),
            Field::Target => num(1).map(|v| format!("{v} FE")),
            Field::Rate => num(2).map(|v| format!("{v} FE/t")),
            Field::Range => num(3).map(|v| v.to_string()),
            Field::Reach => num(4).map(|v| v.to_string()),
            Field::Stored => num(5).map(|v| if v < 0 { "NaN".to_owned() } else { format!("{v} FE") }),
            Field::LinkRange => Some(crate::ring_route::source::LINK_RANGE.to_string()),
            Field::Restricted => data.get(12).map(|&n| (n != 0).to_string()),
            Field::Networks => data.get(14..).map(|networks| format!("{networks:?}")),
            Field::Interdimensional => data.get(13).map(|&n| (n != 0).to_string()),
        };
        let Some(value) = value else { continue };
        let args = if matches!(style,Style::Argument) { vec![Text::literal(value.clone())] } else { vec![] };
        if let Ok(mut label) = host.text_string(&Text::translate(key, args)) {
            if matches!(style,Style::Append) { label.push_str(": "); label.push_str(&value); }
            lines.push(label);
        }
    }
    true
}

