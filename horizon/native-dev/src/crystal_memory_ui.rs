//! Original pocket computer memory screens backed by a server-owned crystal.
use super::{centered, inside, ui, words};
use crate::{crystal_computer::{MemoryAction, MemorySnapshot}, crystal_memory as data};
use mod_api::{ClientHost, Compound, DrawContext, Text};
use mod_api::client::widgets::{TextField, WidgetId, Widgets};

#[path = "crystal_memory_ui_generated.rs"]
mod layout;
#[path="memory_styles.rs"] mod styles;

#[derive(Copy, Clone, PartialEq)]
enum Page { Main, Edit(usize), Delete(usize), Create, Save }

#[derive(Copy, Clone)]
enum Click {
    Edit(usize), Create, Copy(usize), Paste(Option<usize>), Delete(usize), Move(usize, usize),
    Prev, Next, StopCopy, Back, Rename(usize), Confirm(usize), Coordinates, Transporter,
}

struct Button {
    rect: [f32;4], uv: [f32;2], action: Option<Click>, title: String, title_color:u32, tip: Text,
}

pub(super) struct Memory {
    page: Page,
    list_page: usize,
    clipboard: Option<(usize, usize)>,
    copied_value: Option<Compound>,
    revision: Option<i32>,
    buttons: Vec<Button>,
    input: Widgets,
    field: WidgetId,
    pub(super) pending: Vec<(i32, bool, MemoryAction)>,
}

impl Memory {
    pub(super) fn new(save: bool) -> Self {
        let mut input = Widgets::new();
        let limit = if save {layout::SAVE_LIMIT} else {layout::EDIT_LIMIT};
        let field = input.add_text_field(TextField::new(layout::EDIT_FIELD, limit));
        Self {page: if save {Page::Save} else {Page::Main}, list_page:0, clipboard:None, copied_value:None, revision:None, buttons:vec![],
              input, field, pending:Vec::new()}
    }

    pub(super) fn main(&self) -> bool {self.page == Page::Main}
    pub(super) fn can_select(&self) -> bool {matches!(self.page, Page::Main | Page::Save | Page::Create)}
    pub(super) fn can_go_home(&self) -> bool {matches!(self.page, Page::Save | Page::Create | Page::Edit(_))}
    pub(super) fn home(&mut self) {self.page = Page::Main; self.buttons.clear();}
    pub(super) fn changing_target(&mut self) {self.list_page = 0; self.buttons.clear();}
    pub(super) fn editing(&self) -> bool {matches!(self.page, Page::Edit(_) | Page::Save)}

    fn add(&mut self, g:[f32;7], row:usize, action:Option<Click>, title:String, tip:String) {
        let [x,y,w,h,u,v,dy]=g;
        self.buttons.push(Button {rect:[x,y+row as f32*dy,w,h],uv:[u,v],action,title,title_color:0xffff_ffff,tip:Text::literal(tip)});
    }

    fn small(&mut self, g:[f32;7], row:usize, action:Option<Click>, host:&dyn ClientHost, key:&str) {
        self.add(g,row,action,String::new(),words(host,key));
    }

    fn labeled(&mut self, g:[f32;7], action:Option<Click>, host:&dyn ClientHost, key:&str) {
        let label=words(host,key);
        self.add(g,0,action,label.clone(),label);
    }

    fn append_entry_tip(&mut self,value:Option<Text>, destructive:Option<bool>){
        if let (Some(button),Some(value))=(self.buttons.last_mut(),value){
            button.tip.children.push(Text::literal(": "));
            if let Some(confirm)=destructive {
                let prefix=styles::deletion(confirm,button.tip.clone());
                button.tip=Text::literal("");
                button.tip.children.push(prefix);
            }
            button.tip.children.push(value);
        }
    }

    fn controls(&mut self, host:&dyn ClientHost, snap:&MemorySnapshot, target:Option<usize>, capacity:Option<usize>) {
        self.buttons.clear();
        let hand=target.unwrap_or(0);
        let entries=&snap.entries[hand];
        let free=capacity.is_some_and(|n| entries.len() < n);
        match self.page {
            Page::Main if capacity.is_some() => {
                let last=entries.len()/layout::ROWS;
                self.list_page=self.list_page.min(last);
                let state = |index| layout::RowState {
                    index, count: entries.len() as i32, page: self.list_page as i32, hand: hand as i32,
                    copied_index: self.clipboard.map_or(-1, |(_,i)|i as i32),
                    copied_hand: self.clipboard.map_or(-1, |(h,_)|h as i32),
                    pasting: self.clipboard.is_some(), free,
                };
                use layout::Control;
                let nav = state(-1);
                for row in 0..layout::ROWS {
                    let logical=self.list_page*layout::ROWS+row;
                    if logical > entries.len() {break;}
                    let index=logical.checked_sub(1);
                    let flags = layout::RowState { index: index.map_or(-1, |i| i as i32), ..nav };
                    if let Some(i)=index {
                        let entry=&entries[i];
                        let name=data::name(entry);
                        let title=if name.is_empty(){data::display(entry)}else{name};
                        self.add(layout::ENTRY,row,flags.enabled(Control::ENTRY).then_some(Click::Edit(i)),title,String::new());
                        if let Some(button)=self.buttons.last_mut(){
                            button.title_color=styles::title_color(entry);
                            button.tip=styles::indexed(entry,i);
                        }
                    } else {
                        self.add(layout::NEW,row,flags.enabled(Control::NEW).then_some(Click::Create),"+".into(),
                            words(host,if free{layout::NEW_KEY}else{layout::SAVE_MEMORY_CRYSTAL_FULL_KEY}));
                    }
                    if self.clipboard.is_some() {
                        let enabled=flags.enabled(if index.is_some() { Control::PASTE } else { Control::PASTE_NEW });
                        self.small(if index.is_some(){layout::PASTE}else{layout::PASTE_NEW},row,
                            enabled.then_some(Click::Paste(index)),host,layout::PASTE_KEY);
                    } else {
                        self.small(layout::COPY,row,index.filter(|_|flags.enabled(Control::COPY)).map(Click::Copy),host,layout::COPY_KEY);
                    }
                    self.small(layout::DELETE,row,index.filter(|_|flags.enabled(Control::DELETE)).map(Click::Delete),host,layout::DELETE_KEY);
                    self.small(layout::UP,row,index.filter(|_|flags.enabled(Control::UP)).and_then(|i|i.checked_sub(1).map(|j|Click::Move(i,j))),host,layout::UP_KEY);
                    self.small(layout::DOWN,row,index.filter(|_|flags.enabled(Control::DOWN)).map(|i|Click::Move(i,i+1)),host,layout::DOWN_KEY);
                }
                self.small(layout::PREV,0,nav.enabled(Control::PREV).then_some(Click::Prev),host,layout::PREV_KEY);
                self.small(layout::NEXT,0,nav.enabled(Control::NEXT).then_some(Click::Next),host,layout::NEXT_KEY);
                self.labeled(layout::CANCEL_COPY,nav.enabled(Control::CANCEL_COPY).then_some(Click::StopCopy),host,layout::CANCEL_COPY_KEY);
                let value=self.copied_value.as_ref().map(|entry|styles::component(entry,true));
                self.append_entry_tip(value,None);
            }
            Page::Edit(i) => {
                self.labeled(layout::RENAME,entries.get(i).map(|_|Click::Rename(i)),host,layout::RENAME_KEY);
                self.append_entry_tip(entries.get(i).map(|entry|styles::component(entry,false)),None);
                self.labeled(layout::CANCEL_EDIT,Some(Click::Back),host,layout::CANCEL_EDIT_KEY);
            }
            Page::Delete(i) => {
                self.labeled(layout::CONFIRM,entries.get(i).map(|_|Click::Confirm(i)),host,layout::CONFIRM_KEY);
                self.append_entry_tip(entries.get(i).map(|entry|styles::component(entry,true)),Some(true));
                self.labeled(layout::CANCEL_DELETE,Some(Click::Back),host,layout::CANCEL_DELETE_KEY);
                self.append_entry_tip(entries.get(i).map(|entry|styles::component(entry,true)),Some(false));
            }
            Page::Save => {
                if let Some(pos)=snap.pos {
                    let [a,b,c,d]=crate::commands_generated::RING_POS_LABELS;
                    let [x,y,z]=pos;
                    self.add(layout::COORD,0,free.then_some(Click::Coordinates),words(host,layout::COORD_KEY),format!("{a}{x}{b}{y}{c}{z}{d}"));
                }
                if let Some(id)=&snap.transporter {
                    let sep=crate::commands_generated::RING_ID_DIVIDER;
                    let glyphs=id.iter().map(i32::to_string).collect::<Vec<_>>().join(sep);
                    self.add(layout::TRANSPORT,0,free.then_some(Click::Transporter),words(host,layout::TRANSPORT_KEY),format!("{sep}{glyphs}{sep}"));
                } else if snap.gate {
                    self.add(layout::GATE,0,None,words(host,layout::GATE_KEY),words(host,layout::GATE_REASON));
                }
            }
            _ => {}
        }
    }

    pub(super) fn render(&mut self, host:&dyn ClientHost, draw:&mut dyn DrawContext, origin:[f32;2], mouse:[f32;2],
                         snap:&MemorySnapshot, target:Option<usize>, capacity:Option<usize>) {
        if self.revision.is_some_and(|r|r != snap.revision) {
            if matches!(self.page, Page::Edit(_) | Page::Delete(_)) { self.home(); }
        }
        self.revision = Some(snap.revision);
        self.controls(host,snap,target,capacity);
        let [x,y]=origin;
        let mut tooltip=None;
        for b in &self.buttons {
            let [bx,by,w,h]=b.rect;
            let rect=[x+bx,y+by,w,h];
            let hover=inside(rect,mouse);
            let frame=ui::FRAMES[if b.action.is_none(){0}else if hover{1}else{2}];
            draw.sprite(ui::WIDGETS,[b.uv[0],b.uv[1]+frame*h,w,h],rect,None);
            if !b.title.is_empty() && draw.push_clip(rect).is_ok() {
                let x=rect[0]+((w-draw.text_width(&b.title))/2.).max(2.);
                draw.text(&b.title,[x,rect[1]+(h-8.)/2.],b.title_color,true);
                let _=draw.pop_clip();
            }
            if hover {tooltip=Some(b.tip.clone());}
        }
        let mut label=|point:[f32;2], text:String, center:bool| {
            let at=[x+point[0],y+point[1]];
            if center {centered(draw,&text,at)} else {draw.text(&text,at,0xffff_ffff,true);}
        };
        match self.page {
            Page::Save => {
                label(layout::SAVE_SAVE_TO_SELECTED_CRYSTAL,words(host,layout::SAVE_SAVE_TO_SELECTED_CRYSTAL_KEY),true);
                label(layout::SAVE_ENTRY_NAME,words(host,layout::SAVE_ENTRY_NAME_KEY),false);
                if let Some(hand)=target {
                    if capacity.is_none() {
                        label(layout::SAVE_NOT_MEMORY_CRYSTAL,words(host,layout::SAVE_NOT_MEMORY_CRYSTAL_KEY),true);
                    } else if capacity.is_some_and(|cap|cap<=snap.entries[hand].len()) {
                        label(layout::SAVE_MEMORY_CRYSTAL_FULL,words(host,layout::SAVE_MEMORY_CRYSTAL_FULL_KEY),true);
                    }
                }
            }
            Page::Edit(i) => {
                label(layout::EDIT_EDIT_ENTRY,words(host,layout::EDIT_EDIT_ENTRY_KEY),true);
                label(layout::EDIT_ENTRY_NAME,format!("{}:",words(host,layout::EDIT_ENTRY_NAME_KEY)),false);
                if let Some(entry)=target.and_then(|h|snap.entries[h].get(i)) {
                    label(layout::EDIT_TIMESTAMP,format!("{}: {}",words(host,layout::EDIT_TIMESTAMP_KEY),data::timestamp(entry)),false);
                    let [dx,dy]=layout::EDIT_ENTRY_TYPE;
                    let type_label=format!("{}: {}",words(host,layout::EDIT_ENTRY_TYPE_KEY),words(host,data::kind_key(entry)));
                    draw.text(&type_label,[x+dx,y+dy],styles::type_color(entry),true);
                }
            }
            Page::Create=>label(layout::CREATE_PLACEHOLDER,layout::CREATE_PLACEHOLDER_KEY.to_owned(),true),
            _=>{}
        }
        if self.editing() {
            let [fx,fy,w,h]=if self.page==Page::Save {layout::SAVE_FIELD}else{layout::EDIT_FIELD};
            if let Some(f)=self.input.text_field_mut(self.field){f.rect=[x+fx,y+fy,w,h];}
            let _=self.input.draw(draw,host,mouse);
        }
        if let Some(tip)=tooltip {let _=draw.gui_tooltip(&[tip],mouse);}
    }

    pub(super) fn click(&mut self, host:&dyn ClientHost, at:[f32;2], mouse:[f32;2], modifiers:u32, target:Option<usize>, snap:&MemorySnapshot) {
        if self.revision != Some(snap.revision) { return; }
        let hit=self.buttons.iter().find(|b|inside(b.rect,at));
        if hit.is_none() && self.editing() {self.input.mouse_pressed(host,mouse,0,modifiers);return;}
        let Some(action)=hit.and_then(|b|b.action) else{return;};
        let hand=target.unwrap_or(0);
        let text=||self.input.text_field(self.field).map(|f|f.value().to_owned()).unwrap_or_default();
        let mutation=match action {
            Click::Edit(i)=>{
                if let Some(entry)=snap.entries[hand].get(i) {
                    self.page=Page::Edit(i);
                    self.input=Widgets::new();
                    self.field=self.input.add_text_field(TextField::new(layout::EDIT_FIELD,layout::EDIT_LIMIT));
                    if let Some(f)=self.input.text_field_mut(self.field){f.set_value(&data::name(entry));}
                }
                None
            }
            Click::Create=>{self.page=Page::Create;None}
            Click::Back=>{self.home();None}
            Click::Delete(i)=>{self.page=Page::Delete(i);None}
            Click::Prev=>{self.list_page=self.list_page.saturating_sub(1);None}
            Click::Next=>{self.list_page+=1;None}
            Click::StopCopy=>{self.clipboard=None;self.copied_value=None;Some(MemoryAction::StopCopy)}
            Click::Copy(i)=>{self.clipboard=Some((hand,i));self.copied_value=snap.entries[hand].get(i).cloned();Some(MemoryAction::Copy(i))}
            Click::Paste(index)=>{self.copied_value=None;self.clipboard.take().map(|(from,i)|MemoryAction::Paste{source_hand:from==1,source:i,target:index})}
            Click::Move(i,j)=>Some(MemoryAction::Move(i,j)),
            Click::Confirm(i)=>Some(MemoryAction::Delete(i)),
            Click::Rename(i)=>Some(MemoryAction::Rename(i,text())),
            Click::Coordinates=>Some(MemoryAction::Coordinates(text())),
            Click::Transporter=>Some(MemoryAction::Transporter(text())),
        };
        if let Some(action)=mutation {
            self.pending.push((snap.revision,hand==1,action));
            if self.page!=Page::Save {self.home();}
        }
        self.buttons.clear();
    }

    pub(super) fn key(&mut self, host:&dyn ClientHost, key:&str, modifiers:u32) {
        self.input.key_pressed(host,key,modifiers);
    }
    pub(super) fn character(&mut self, host:&dyn ClientHost,c:char){self.input.char_typed(host,c);}
}

