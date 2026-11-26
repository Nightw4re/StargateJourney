//! Java's pocket computer frequency page drawn on its server-owned menu.
use std::sync::Mutex;
use mod_api::{ClientHost, DrawContext, Flow, ScreenCharTypedPreEvent, ScreenKeyPressedPreEvent,
    ScreenMouseButtonPressedPreEvent, ScreenRenderPreEvent, Text};
use mod_api::client::widgets::{TextField, WidgetId, Widgets};
use crate::{crystal_computer as computer, crystal_programming_generated as rules};

#[path = "crystal_computer_ui_generated.rs"]
mod ui;

#[path = "crystal_memory_ui.rs"]
mod memory;

type Crystals = [Option<(String, Option<i32>)>; 2];
static PANEL: Mutex<Option<Panel>> = Mutex::new(None);

struct Panel {
    token: i32,
    origin: [f32; 2],
    selected: Option<usize>,
    crystals: Crystals,
    widgets: Widgets,
    field: WidgetId,
    pending: Option<(bool, String)>,
    memory: memory::Memory,
}

impl Panel {
    fn new(token: i32, crystals: Crystals, save: bool) -> Self {
        let mut widgets = Widgets::new();
        let field = widgets.add_text_field(TextField::new(ui::EDIT, rules::MAX_INPUT_LENGTH));
        Self { token, origin: [0.; 2], selected: None, crystals, widgets, field, pending: None, memory: memory::Memory::new(save) }
    }

    fn writable(&self) -> bool {
        self.memory.main() && self.selected.and_then(|i| self.crystals[i].as_ref())
            .is_some_and(|(id, _)| rules::writable_crystal(id))
    }

    fn select(&mut self, host: &dyn ClientHost, index: usize) {
        if let Some((_, freq)) = self.crystals[index].as_ref() {
            self.selected = Some(index);
            self.memory.changing_target();
            if let Some(field) = self.widgets.text_field_mut(self.field) {
                field.set_value(&freq.map(|n| n.to_string()).unwrap_or_default());
            }
            self.widgets.set_focus(host, None);
        }
    }

    fn text(&self) -> String {
        self.widgets.text_field(self.field).map(|f| f.value().to_owned()).unwrap_or_default()
    }

    fn filter(&mut self, previous: &str) {
        if rules::parse_frequency(&self.text()).is_err() {
            if let Some(field) = self.widgets.text_field_mut(self.field) { field.set_value(previous); }
        }
    }
}

fn inside([x,y,w,h]: [f32;4], point: [f32;2]) -> bool {
    x <= point[0] && point[0] < x+w && y <= point[1] && point[1] < y+h
}

fn centered(draw: &mut dyn DrawContext, value: &str, [x,y]: [f32;2]) {
    draw.text(value, [x - draw.text_width(value)/2., y], 0xffff_ffff, true);
}

fn words(host: &dyn ClientHost, key: &str) -> String {
    host.text_string(&Text::translate(key, vec![])).unwrap_or_else(|_| key.to_owned())
}

pub(super) fn render(host: &dyn ClientHost, e: &mut ScreenRenderPreEvent<'_>) -> Flow {
    let mut state = PANEL.lock().unwrap();
    if e.screen.id != "inventory" || e.screen.title.is_none() {
        *state = None;
        return Flow::Continue;
    }
    let Some((_,token,crystals)) = computer::client_snapshot(host) else {
        *state = None;
        return Flow::Continue;
    };
    let memory = computer::client_memory(host);
    if !state.as_ref().is_some_and(|p| p.token == token) {
        let mut opened = Panel::new(token, crystals.clone(), memory.as_ref().is_some_and(|m| m.pos.is_some()));
        if let Some(index) = ui::INITIAL_SELECTION { opened.select(host,index); }
        *state = Some(opened);
    }
    let p = state.as_mut().unwrap();
    if crystals != p.crystals {
        p.crystals = crystals;
        p.selected = None;
        p.widgets.set_focus(host, None);
    }
    let [w,h] = ui::SIZE;
    let [sw,sh] = e.draw.size();
    let x = ((sw-w)/2.).floor();
    let y = ((sh-h)/2.).floor();
    p.origin = [x,y];
    e.draw.draw_menu_background([0.,0.,sw,sh], true);
    e.draw.sprite(ui::GUI,[0.,0.,w,h],[x,y,w,h],None);
    let editable = p.writable();
    let mut tooltip = None;
    for (idx, [bx,by,bw,bh,u,v]) in [ui::INSTALLED, ui::HELD, ui::MAIN, ui::SAVE].into_iter().enumerate() {
        if idx == 3 && !editable { continue; }
        let dest = [x+bx,y+by,bw,bh];
        let active = if idx < 2 { p.memory.can_select() && p.crystals[idx].is_some() && p.selected != Some(idx) } else { idx == 3 || p.memory.can_go_home() };
        let frame = if !active { ui::FRAMES[0] } else if inside(dest,e.screen.mouse) { ui::FRAMES[1] } else { ui::FRAMES[2] };
        e.draw.sprite(ui::WIDGETS,[u,v+frame*bh,bw,bh],dest,None);
        if inside(dest,e.screen.mouse) {
            let key = [ui::INSTALLED_KEY,ui::HELD_KEY,ui::MAIN_KEY,ui::SAVE_KEY][idx];
            tooltip = Some(if idx >= 2 {
                Text::translate(key, vec![])
            } else if let Some((id,_)) = &p.crystals[idx] {
                let name = Text::translate(format!("item.{}",id.replace(':',".")),vec![]);
                Text::translate(key,vec![name])
            } else {
                Text::translate([ui::INSTALLED_MISSING_KEY,ui::HELD_MISSING_KEY][idx],vec![])
            });
        }
        if idx == 3 { centered(&mut *e.draw, &words(host,ui::SAVE_KEY), [dest[0]+bw/2.,dest[1]+(bh-8.)/2.]); }
    }
    if p.memory.main() {
        if let Some((id,_)) = p.selected.and_then(|i| p.crystals[i].as_ref()) {
            let key = format!("item.{}",id.replace(':',"."));
            centered(&mut *e.draw,&words(host,&key),[x+ui::TITLE[0],y+ui::TITLE[1]]);
        } else {
            centered(&mut *e.draw,&words(host,ui::EMPTY_KEY),[x+ui::EMPTY[0],y+ui::EMPTY[1]]);
        }
    }
    if editable {
        e.draw.text(&format!("{}:",words(host,ui::FREQUENCY_KEY)),[x+ui::FREQUENCY[0],y+ui::FREQUENCY[1]],0xffff_ffff,true);
        if let Some(field) = p.widgets.text_field_mut(p.field) {
            let [fx,fy,fw,fh] = ui::EDIT;
            field.rect = [x+fx,y+fy,fw,fh];
        }
        let _ = p.widgets.draw(&mut *e.draw,host,e.screen.mouse);
    }
    if let Some(snapshot) = memory {
        let capacity = p.selected.and_then(|i| p.crystals[i].as_ref()).and_then(|(id,_)| crate::crystal_settings::memory_capacity(id, true));
        p.memory.render(host, &mut *e.draw, p.origin, e.screen.mouse, &snapshot, p.selected, capacity);
    }
    if let Some(text) = tooltip { let _ = e.draw.gui_tooltip(&[text], e.screen.mouse); }
    Flow::Cancel
}

fn with_panel(host: &dyn ClientHost, screen: &str, update: impl FnOnce(&mut Panel) -> Flow) -> Flow {
    if screen != "inventory" { return Flow::Continue; }
    let Some((_,token,_)) = computer::client_snapshot(host) else { return Flow::Continue };
    let mut state = PANEL.lock().unwrap();
    match state.as_mut().filter(|p| p.token == token) {
        Some(panel) => update(panel),
        None => Flow::Cancel,
    }
}

pub(super) fn mouse_pressed(host: &dyn ClientHost, e: &mut ScreenMouseButtonPressedPreEvent<'_>) -> Flow {
    with_panel(host,e.screen.id,|p| {
        if e.button == 0 {
            let point = [e.screen.mouse[0]-p.origin[0], e.screen.mouse[1]-p.origin[1]];
            for (idx,[x,y,w,h,_,_]) in [ui::INSTALLED,ui::HELD,ui::MAIN,ui::SAVE].into_iter().enumerate() {
                if idx == 3 && !p.writable() { continue; }
                if !inside([x,y,w,h],point) { continue; }
                if idx < 2 {
                    if p.memory.can_select() && p.selected != Some(idx) { p.select(host,idx); }
                } else if idx == 2 {
                    if p.memory.can_go_home() { p.memory.home(); }
                } else if p.writable() {
                    p.pending = Some((p.selected == Some(1),p.text()));
                }
                return Flow::Cancel;
            }
            if p.writable() {
                p.widgets.mouse_pressed(host,e.screen.mouse,e.button,e.modifiers);
            } else if let Some(snapshot) = computer::client_memory(host) {
                p.memory.click(host,point,e.screen.mouse,e.modifiers,p.selected,&snapshot);
            }
        }
        Flow::Cancel
    })
}

pub(super) fn key_pressed(host: &dyn ClientHost, e: &mut ScreenKeyPressedPreEvent<'_>) -> Flow {
    with_panel(host,e.screen.id,|p| {
        if e.key == "key.keyboard.escape" { return Flow::Continue; }
        if p.writable() {
            let previous = p.text();
            p.widgets.key_pressed(host,e.key,e.modifiers);
            p.filter(&previous);
        } else if p.memory.editing() {
            p.memory.key(host,e.key,e.modifiers);
        }
        Flow::Cancel
    })
}

pub(super) fn char_typed(host: &dyn ClientHost, e: &mut ScreenCharTypedPreEvent<'_>) -> Flow {
    with_panel(host,e.screen.id,|p| {
        if p.writable() {
            let previous = p.text();
            p.widgets.char_typed(host,e.c);
            p.filter(&previous);
        } else if p.memory.editing() {
            p.memory.character(host,e.c);
        }
        Flow::Cancel
    })
}

pub(super) fn tick(host: &mut dyn ClientHost) {
    let memory_requests = PANEL.lock().unwrap().as_mut().map(|p| (p.token, std::mem::take(&mut p.memory.pending)));
    if let Some((token, requests)) = memory_requests {
        if computer::client_snapshot(host).is_some_and(|(_,id,_)| id == token) {
            for (revision, in_hand, action) in requests {
                computer::submit_memory(host, token, revision, in_hand, action);
            }
        }
    }
    let request = PANEL.lock().unwrap().as_mut().and_then(|p| p.pending.take().map(|args|(p.token,args)));
    if let Some((token,(in_hand,text))) = request {
        if computer::client_snapshot(host).is_some_and(|(_,id,_)| id == token) {
            computer::submit(host,token,in_hand,&text);
        }
    }
}
