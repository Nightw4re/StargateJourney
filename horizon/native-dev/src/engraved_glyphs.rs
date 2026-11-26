//! Render the original glyph overlay over the independently converted block model.
use mod_api::{BlockEntityDrawContext, Compound, Tag};

use super::{Kind, address, paper, selected_number};

mod original {
    include!("engraved_glyphs_generated.rs");
}

fn live_symbol(id:&str,n:i32,unique:bool)->Option<&'static str>{
    use crate::symbol_paper::symbols_pack::{self,Glyph};
    match symbols_pack::glyph(id,n,unique)?{
        Glyph::Original(id,n,unique)=>original::symbols_for(id,n,unique),
        Glyph::Default(n)=>Some(original::default_symbol(n)),
    }
}

pub(crate) fn gate_glyph(origin: &str, symbols: &str, number: i32,unique:bool) -> Option<&'static str> {
    if number == 0 { crate::symbol_paper::origin_pack::donor(origin).and_then(original::origins) } else { live_symbol(symbols, number,unique) }
}

pub(crate) fn button_glyph(id:&str,number:usize,unique:bool)->Option<(&'static str,[f32;4])>{
    let sprite=if number==0{crate::symbol_paper::origin_pack::donor(id).and_then(original::origins)}else{live_symbol(id,i32::try_from(number).ok()?,unique)}?;
    original::button_sprite(sprite)
}

pub(crate) fn switchable(id:&str)->bool{crate::symbol_paper::symbols_pack::switchable(id).unwrap_or_else(||original::switchable(id))}

const CENTER: [f32; 3] = [0.5; 3];
const FULL_UV: [f32; 4] = [0.0, 0.0, 16.0, 16.0];

#[derive(Clone, Copy)]
enum Face {
    Front,
    Top,
    Bottom,
}

impl Face {
    fn corners(self, start: [f32; 3], end: [f32; 3]) -> [[f32; 3]; 4] {
        let [x0, y0, z0] = start;
        let [x1, y1, z1] = end;
        match self {
            Self::Front => [[x0, y1, z0], [x0, y0, z0], [x1, y0, z0], [x1, y1, z0]],
            Self::Top => [[x0, y0, z0], [x0, y0, z1], [x1, y0, z1], [x1, y0, z0]],
            Self::Bottom => [[x0, y0, z1], [x0, y0, z0], [x1, y0, z0], [x1, y0, z1]],
        }
    }
}

struct Glyph {
    index: usize,
    vertical: [f32; 2],
    horizontal: [f32; 2],
    uv: [f32; 4],
}

fn cartouche_slots(count: usize, upper: bool) -> impl Iterator<Item = Glyph> {
    let [max_width, max_height] = original::CARTOUCHE_DIMENSIONS;
    let size = (max_height / count as f32).min(max_width);
    let start = if upper { 0 } else { count / 2 };
    let end = if upper { count.div_ceil(2) } else { count };
    (start..end).map(move |index| {
        let center = (size * count as f32 / 2.0).min(max_height / 2.0)
            - size / 2.0 - size * index as f32 + if upper { 0.0 } else { 16.0 };
        let split = count % 2 != 0 && index == count / 2;
        let bottom = if split && upper { center } else { center - size / 2.0 };
        let top = if split && !upper { center } else { center + size / 2.0 };
        let uv = if !split {
            FULL_UV
        } else if upper {
            [0.0, 0.0, 16.0, 8.0]
        } else {
            [0.0, 8.0, 16.0, 16.0]
        };
        Glyph { index, vertical: [bottom / 16.0, top / 16.0],
            horizontal: [(8.0 - size / 2.0) / 16.0, (8.0 + size / 2.0) / 16.0], uv }
    })
}

fn field(data: &Compound, key: &str) -> Option<String> {
    match data.get(&key.into())? {
        Tag::String(value) => Some(value.to_string_lossy()),
        _ => None,
    }
}

pub(super) fn render(draw: &mut dyn BlockEntityDrawContext, state: &str, nbt: &Compound, kind: Kind,unique:bool) -> Option<()> {
    let id = state.split('[').next()?;
    let property = |key| crate::milky_way::property(state, key);
    let upper = property("half") == Some("upper");
    let tint = original::tint(id, upper)?;
    let facing = property("facing")?;
    let (yaw, upward_uv, downward_uv) = original::pose(facing)
        .or_else(|| matches!(facing, "up" | "down").then_some((0.0, 0, 0)))?;
    let face = match property("orientation").unwrap_or("regular") {
        "upward" => Face::Top,
        "downward" => Face::Bottom,
        _ => Face::Front,
    };
    let symbols = field(nbt, paper::SYMBOLS_TAG);
    match kind {
        Kind::Symbol => {
            use original::{BOTTOM_END, BOTTOM_START, FRONT_END, FRONT_START, TOP_END, TOP_START};
            let number = selected_number(nbt);
            if number < 0 {
                return None;
            }
            let sprite = (number == 0).then(|| field(nbt, paper::GLYPH_TAG))
                .flatten().and_then(|key| crate::symbol_paper::origin_pack::donor(&key).and_then(original::origins))
                .or_else(|| live_symbol(symbols.as_deref()?, number,unique))?;
            let (start, end, yaw, uv_turns) = match face {
                Face::Front => (FRONT_START, FRONT_END, yaw, 0),
                Face::Top => (TOP_START, TOP_END, 0.0, upward_uv),
                Face::Bottom => (BOTTOM_START, BOTTOM_END, 0.0, downward_uv),
            };
            let mut corners = face.corners(start, end);
            corners.rotate_right(uv_turns);
            draw.push();
            draw.rotate_about([0.0, 1.0, 0.0], yaw, CENTER);
            draw.quad(sprite, corners, FULL_UV, tint);
            draw.pop();
        }
        Kind::Cartouche => {
            let key = symbols?;
            let mut numbers = address(nbt);
            if numbers.last() == Some(&0) {
                numbers = &numbers[..numbers.len() - 1];
            }
            draw.push();
            let rotate = if matches!(face, Face::Top) { yaw + 180.0 } else { yaw };
            draw.rotate_about([0.0, 1.0, 0.0], rotate, CENTER);
            for glyph in cartouche_slots(numbers.len(), upper) {
                let Some(sprite) = live_symbol(&key, numbers[glyph.index],unique) else { continue };
                let [x0, x1] = glyph.horizontal;
                let [row0, row1] = glyph.vertical;
                let plane = 1.0 + original::OFFSET;
                let (start, end) = match face {
                    Face::Front => ([x0, row0, plane], [x1, row1, plane]),
                    Face::Top => ([x0, plane, row0], [x1, plane, row1]),
                    Face::Bottom => ([x0, -original::OFFSET, row0], [x1, -original::OFFSET, row1]),
                };
                let mut corners = face.corners(start, end);
                if matches!(face, Face::Top) {
                    corners.rotate_right(2);
                }
                draw.quad(sprite, corners, glyph.uv, tint);
            }
            draw.pop();
        }
        _ => return None,
    }
    Some(())
}

#[cfg(test)]
#[test]
fn the_halves_share_the_middle_glyph_only_for_an_odd_address() {
    let upper: Vec<_> = cartouche_slots(7, true).collect();
    let lower: Vec<_> = cartouche_slots(7, false).collect();
    assert_eq!(upper.last().unwrap().index, lower[0].index);
    assert_eq!(upper.last().unwrap().uv, [0.0, 0.0, 16.0, 8.0]);
    assert_eq!(lower[0].uv, [0.0, 8.0, 16.0, 16.0]);
    assert!((upper.last().unwrap().vertical[0] - (lower[0].vertical[1] - 1.0)).abs() < 0.000001);
    let upper: Vec<_> = cartouche_slots(6, true).collect();
    let lower: Vec<_> = cartouche_slots(6, false).collect();
    assert_eq!(upper.last().unwrap().index + 1, lower[0].index);
    assert_eq!(lower[0].uv, FULL_UV);
}

#[test]
fn the_client_symbol_option_changes_abydos_but_preserves_origin_and_fallback(){
    let id="sgjourney:abydos";
    assert!(switchable(id));
    assert_ne!(gate_glyph(id,id,1,true),gate_glyph(id,id,1,false));
    assert_eq!(gate_glyph(id,id,0,true),gate_glyph(id,id,0,false));
    assert_eq!(gate_glyph(id,id,52,true),gate_glyph(id,id,52,false));
}

#[test]
fn custom_dhd_glyphs_resolve_through_gui_sprites_not_world_texture_names(){
    let id="sgjourney:abydos";
    let (atlas,origin)=button_glyph(id,0,false).unwrap();
    assert!(atlas.starts_with("sgjourney:gui/dhd/inscriptions/"));
    assert_eq!(button_glyph(id,0,true),Some((atlas,origin)));
    assert_ne!(button_glyph(id,1,true),button_glyph(id,1,false));
    assert!(button_glyph("missing:unregistered",1,true).is_none());
}
