use std::sync::Mutex;

use mod_api::{
    ClientHost, DrawContext, Flow, MenuClick, MenuRef, MouseButton, ScreenKeyPressedPreEvent,
    ScreenMouseButtonPressedPreEvent, ScreenRenderPreEvent, Tag, Text,
};

use crate::address::Address;
use crate::dhd::{CENTER_SLOT, CLEAR_SLOT, STATUS_SLOT};
use crate::dhd_ui_generated::{
    Button, BUTTON_VIEW, BUTTON_HELP, show_button_glyphs, DHD_THEMES, GLYPH_SETS, GlyphSet, PANEL_SIZE, Theme,
};

struct Status {
    theme: &'static Theme,
    canonical:bool,
    glyphs: &'static GlyphSet,
    engraving:[Option<String>;2],
    unique:bool,
    symbols: Vec<i32>,
    connected: bool,
}

#[derive(Clone, Copy)]
struct Panel {
    menu: MenuRef,
    canonical: bool,
    origin: [f32; 2],
    scale: f32,
}

impl Panel {
    fn new(menu: MenuRef, [width, height]: [f32; 2], canonical: bool) -> Self {
        let scale = (width / PANEL_SIZE[0])
            .min(height / (PANEL_SIZE[1] + 24.0))
            .min(1.0);
        Self {
            menu,
            canonical,
            scale,
            origin: [
                ((width - PANEL_SIZE[0] * scale) / 2.0).floor(),
                ((height - PANEL_SIZE[1] * scale) / 2.0).floor(),
            ],
        }
    }

    fn rect(self, [x, y, w, h]: [f32; 4]) -> [f32; 4] {
        [
            self.origin[0] + x * self.scale,
            self.origin[1] + y * self.scale,
            w * self.scale,
            h * self.scale,
        ]
    }

    fn point(self, [x, y]: [f32; 2]) -> [f32; 2] {
        [
            (x - self.origin[0]) / self.scale,
            (y - self.origin[1]) / self.scale,
        ]
    }
}

#[derive(Default)]
pub(crate) struct DhdScreen {
    panel: Mutex<Option<Panel>>,
    pending: Mutex<Vec<(MenuRef, usize)>>,
}

impl DhdScreen {
    pub(crate) fn render(
        &self, host: &dyn ClientHost, event: &mut ScreenRenderPreEvent<'_>,
    ) -> Flow {
        let Ok(mut current) = self.panel.lock() else { return Flow::Continue };
        *current = None;
        if event.screen.id != "inventory" {
            return Flow::Continue;
        }
        let Some((menu, status)) = open_dhd(host) else { return Flow::Continue };
        let size = event.draw.size();
        let panel = Panel::new(menu, size, status.canonical);
        if panel.scale <= 0.0 {
            return Flow::Continue;
        }

        event.draw.draw_menu_background([0.0, 0.0, size[0], size[1]], true);
        let [w, h] = PANEL_SIZE;
        let bounds = [0.0, 0.0, w, h];
        if !event.draw.sprite(status.theme.background, bounds, panel.rect(bounds), None) {
            // Preserve the clickable stock grid if the native sprite was not loaded.
            return Flow::Continue;
        }
        *current = Some(panel);
        drop(current);

        let shift = host.is_key_down("key.keyboard.left.shift")
            || host.is_key_down("key.keyboard.right.shift");
        let choice=host.setting_choice(BUTTON_VIEW.0).and_then(|v|usize::try_from(v).ok())
            .filter(|&v|v<BUTTON_VIEW.2.len()).unwrap_or(BUTTON_VIEW.3);
        let show=show_button_glyphs(choice==0,shift);
        draw_panel(&mut *event.draw,panel,event.screen.mouse,&status,show);
        let help_key=BUTTON_HELP[choice];
        if let Ok(help) = host.text_string(&Text::translate(help_key, vec![])) {
            let [x, y, w, _] = panel.rect([0.0, h + 1.0, w, 0.0]);
            centered_text(&mut *event.draw, &help, x + w / 2.0, y);
        }
        if !status.symbols.is_empty() {
            let [x, y, w, _] = panel.rect([0.0, h + 1.0, w, 0.0]);
            centered_text(&mut *event.draw, "Backspace clears address", x + w / 2.0, y + 10.0);
            if let Ok(address) = Address::from_symbols(&status.symbols) {
                let [x, y, w, _] = panel.rect(bounds);
                centered_text(&mut *event.draw, &address.to_string(), x + w / 2.0, (y - 11.0).max(1.0));
            }
        }
        Flow::Cancel
    }

    pub(crate) fn mouse_pressed(
        &self, host: &dyn ClientHost, event: &mut ScreenMouseButtonPressedPreEvent<'_>,
    ) -> Flow {
        if event.screen.id != "inventory" {
            return Flow::Continue;
        }
        let Some((menu, status)) = open_dhd(host) else { return Flow::Continue };
        let Ok(current) = self.panel.lock() else { return Flow::Continue };
        let Some(panel) = current.filter(|panel| panel.menu == menu) else { return Flow::Continue };
        drop(current);
        if event.button == 0 {
            let point = panel.point(event.screen.mouse);
            if let Some(slot) = button_at(status.theme,panel.canonical,point) {
                self.queue_click(menu, slot);
            }
        }
        Flow::Cancel
    }

    pub(crate) fn key_pressed(
        &self, host: &dyn ClientHost, event: &mut ScreenKeyPressedPreEvent<'_>,
    ) -> Flow {
        if event.screen.id != "inventory" || event.key != "key.keyboard.backspace" {
            return Flow::Continue;
        }
        let Some((menu, _)) = open_dhd(host) else { return Flow::Continue };
        if !event.repeat {
            self.queue_click(menu, CLEAR_SLOT);
        }
        Flow::Cancel
    }

    fn queue_click(&self, menu: MenuRef, slot: usize) {
        if let Ok(mut clicks) = self.pending.lock() {
            clicks.push((menu, slot));
        }
    }

    pub(crate) fn tick(&self, host: &mut dyn ClientHost) {
        let Ok(mut pending) = self.pending.lock() else { return };
        if pending.is_empty() {
            return;
        }
        let clicks = std::mem::take(&mut *pending);
        drop(pending);
        let Some((open_menu, _)) = open_dhd(host) else { return };
        for (menu, slot) in clicks {
            if menu == open_menu {
                let _ = menu.click(
                    host,
                    &[MenuClick::Pickup { slot: Some(slot), button: MouseButton::Left }],
                );
            }
        }
    }
}

fn open_dhd(host: &dyn ClientHost) -> Option<(MenuRef, Status)> {
    let title = host.screen_title()?;
    let theme = DHD_THEMES.iter().find(|theme| theme.title == title)?;
    let menu = host.local_player()?.container_menu(host)?;
    let stack = menu.slot(host, STATUS_SLOT)??;
    let nbt = stack.to_nbt(host)?;
    let Tag::Compound(components) = nbt.get(&"components".into())? else { return None };
    let Tag::Compound(custom_data) = components.get(&"minecraft:custom_data".into())? else {
        return None;
    };
    let Tag::Compound(dhd) = custom_data.get(&"sgjourney_dhd".into())? else { return None };
    let Tag::String(marker_theme) = dhd.get(&"theme".into())? else { return None };
    if marker_theme.to_string_lossy() != theme.key {
        return None;
    }
    let Tag::String(dimension) = dhd.get(&"dimension".into())? else { return None };
    let dimension = dimension.to_string_lossy();
    let location = crate::universe::dimension_template(&dimension);
    let glyphs = GLYPH_SETS.iter().find(|set| location.is_some_and(|entry| set.dimension == entry.id))
        .unwrap_or(&GLYPH_SETS[0]);
    let unique=crate::milky_way::client_views::unique_symbols(host);
    let glyphs=if unique{glyphs}else{
        crate::dhd_ui_generated::SHARED_GLYPHS.iter().find(|s|s.dimension==glyphs.dimension).unwrap_or(glyphs)
    };
    let Tag::IntArray(symbols) = dhd.get(&"symbols".into())? else { return None };
    let Tag::Byte(connected) = dhd.get(&"connected".into())? else { return None };
    Some((menu, Status {
        theme,
        canonical:{
            let index=host.setting_choice(theme.layout.0).filter(|&v|v<2).map_or(theme.layout.3,|v|v as usize);
            (index==0)==theme.canon_when_enabled
        },
        glyphs,
        unique,
        engraving:["panel_origin","panel_symbols"].map(|k|match dhd.get(&k.into()){
            Some(Tag::String(id))=>Some(id.to_string_lossy()),_=>None
        }),
        symbols: symbols.to_vec(),
        connected: *connected != 0,
    }))
}

fn symbol_at(theme: &Theme, canonical:bool,index: usize) -> usize {
    if canonical {
        usize::from(theme.canon_symbols[index])
    } else {
        index
    }
}

fn button_hit(button: &Button, [x, y]: [f32; 2]) -> bool {
    let dx = f64::from(x - PANEL_SIZE[0] / 2.0);
    let dy = f64::from(y - PANEL_SIZE[1] / 2.0);
    let radius = dx.mul_add(dx, dy * dy);
    let [inner, outer] = button.radius_squared;
    if radius <= inner || radius >= outer {
        return false;
    }
    let angle = (dy.atan2(dx).to_degrees() + 180.0).rem_euclid(360.0);
    let low = (button.angle - button.half_angle).rem_euclid(360.0);
    let high = (button.angle + button.half_angle).rem_euclid(360.0);
    if low > high {
        angle >= low || angle <= high
    } else {
        angle > low && angle < high
    }
}

fn center_hit(theme: &Theme, [x, y]: [f32; 2]) -> bool {
    let [left, top, width, height] = theme.center_dst;
    let dx = x - left - width / 2.0;
    let dy = y - top - height / 2.0;
    dx.mul_add(dx, dy * dy) <= (width / 2.0).powi(2)
}

fn button_at(theme: &Theme,canonical:bool,point: [f32; 2]) -> Option<usize> {
    if center_hit(theme, point) {
        return Some(CENTER_SLOT);
    }
    theme.regions.iter().position(|button| button_hit(button, point))
        .map(|index| symbol_at(theme,canonical,index))
}

fn centered_text(draw: &mut dyn DrawContext, text: &str, x: f32, y: f32) {
    draw.text(text, [x - draw.text_width(text) / 2.0, y], 0xffff_ffff, true);
}

fn draw_panel(
    draw: &mut dyn DrawContext, panel: Panel, mouse: [f32; 2], status: &Status, show_glyphs: bool,
) {
    let theme = status.theme;
    let hovered = button_at(theme,panel.canonical,panel.point(mouse));
    let [_, _, width, height] = theme.center_dst;
    let center_frame = 2.0 * u8::from(status.connected) as f32
        + u8::from(hovered == Some(CENTER_SLOT)) as f32;
    draw.sprite(
        theme.center,
        [0.0, height * center_frame, width, height],
        panel.rect(theme.center_dst),
        None,
    );
    for (index, button) in theme.regions.iter().enumerate() {
        let symbol = symbol_at(theme,panel.canonical,index);
        let dst = panel.rect(button.dst);
        let engaged = status.symbols.contains(&(symbol as i32));
        draw.sprite(theme.buttons, button.src, dst, None);
        if engaged || hovered == Some(symbol) {
            let color = if engaged { theme.engaged_glyph_color } else { theme.hover_color };
            draw.sprite(theme.overlay, button.src, dst, Some(color));
        }
        let inscription=status.engraving[usize::from(symbol!=0)].as_deref()
            .or_else(||(symbol==0).then_some(status.glyphs.origin))
            .or_else(||crate::symbol_paper::symbols_pack::switchable(status.glyphs.symbols).map(|_|status.glyphs.symbols));
        if show_glyphs {
            let color = if engaged { theme.engaged_glyph_color } else { theme.normal_glyph_color };
            let glyph = panel.rect(button.glyph);
            let drawn = inscription.and_then(|id| crate::gravers::engraving::button_glyph(id, symbol, status.unique))
                .is_some_and(|(image, source)| draw.sprite(image, source, glyph, Some(color)));
            if !drawn && let Some(&source) = status.glyphs.rects.get(symbol) {
                draw.sprite(status.glyphs.atlas, source, glyph, Some(color));
            }
        } else {
            centered_text(draw, &symbol.to_string(), dst[0] + dst[2] / 2.0, dst[1] + (dst[3] - 8.0) / 2.0);
        }
    }

    if hovered == Some(CENTER_SLOT) {
        let key = if status.connected {
            "tooltip.sgjourney.disconnect_stargate"
        } else {
            "tooltip.sgjourney.engage_stargate"
        };
        let _ = draw.gui_tooltip(&[Text::translate(key, vec![])], mouse);
    }
}

#[test]
fn both_original_dhd_display_choices_invert_while_shift_is_held(){
    assert!(show_button_glyphs(true,false));
    assert!(!show_button_glyphs(true,true));
    assert!(!show_button_glyphs(false,false));
    assert!(show_button_glyphs(false,true));
    assert_ne!(BUTTON_HELP[0],BUTTON_HELP[1]);
}

#[test]
fn all_layouts_hit_the_displayed_original_slot_including_the_separate_center_control(){
    for theme in DHD_THEMES{
        for canonical in [false,true]{
            for (i,button) in theme.regions.iter().enumerate(){
                let [inner,outer]=button.radius_squared;
                let radius=((inner+outer)/2.).sqrt() as f32;
                let angle=(button.angle-180.).to_radians();
                let pos=[PANEL_SIZE[0]/2.+radius*angle.cos() as f32,PANEL_SIZE[1]/2.+radius*angle.sin() as f32];
                let expected=if canonical{usize::from(theme.canon_symbols[i])}else{i};
                assert_eq!(symbol_at(theme,canonical,i),expected);
                assert_eq!(button_at(theme,canonical,pos),Some(expected),"{} region {i}",theme.key);
            }
            let [x,y,w,h]=theme.center_dst;
            assert_eq!(button_at(theme,canonical,[x+w/2.,y+h/2.]),Some(CENTER_SLOT));
        }
    }
}
