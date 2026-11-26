//! Adapt the generated original control and materialization pages to Horizon menus.
use super::*;
#[path = "ring_controls_generated.rs"]
pub(super) mod layout;
use layout::*;

pub(super) const OPEN_MANUAL: i32 = 7;
pub(super) const OPEN_MATERIAL: i32 = 8;
const SYMBOL: i32 = 9;
const CONFIRM: i32 = 10;
const EMPTY_ENTER: i32 = -8;
const EMPTY_REGION: i32 = -9;

pub(super) fn manual(slot:usize) -> Page {
    Page::Manual {slot,second:false,id:Id::default(),length:0}
}

pub(super) fn show(host:&dyn ServerHost,level:LevelRef,panel:Pos,page:Page,
    actions:&mut [Option<Action>;ui::COUNT], frames:&mut [i32;ui::COUNT],
    codes:&mut [i32;ui::COUNT], positions:&mut [Pos;ui::COUNT]) {
    let back = BACK_INDEX;
    let enter = ENTER_INDEX;
    actions[back] = Some(Action::Back(page));
    codes[back] = RETURN;
    match page {
        Page::Material {..} => {
            frames.fill(MATERIALIZATION);
            frames[back] = original::RETURN;
            let mut targets = crate::ring_route::materialization_targets(host,level,panel).into_iter();
            for i in (0..WIDTH_INDEX).chain([enter]) {
                if let Some((pos,id)) = targets.next() {
                    actions[i] = Some(Action::Dial(page,id));
                    positions[i] = pos;
                    codes[i] = DESTINATION;
                } else {codes[i] = EMPTY_REGION;}
            }
        }
        Page::Manual {slot,second,id,length} => {
            frames.fill(MANUAL);
            // Fit seven decimal symbols in each of the first two existing menu words.
            const { assert!(std::mem::size_of::<Id>() / 4 <= 14 && WIDTH_INDEX*2-1+OFFSET_INDEX <= 9 && OFFSET_INDEX > 0); }
            let mut packed = [0;3];
            for (i,n) in id[..length].iter().enumerate() {packed[i/7] = packed[i/7]*10 + *n;}
            for i in 0..WIDTH_INDEX {
                let symbol = layout::symbol(second,i);
                let (new_id,len) = layout::append(id,length,symbol);
                positions[i] = packed;
                if len > length {positions[i][2] = symbol;}
                codes[i] = SYMBOL;
                actions[i] = Some(Action::Open(Page::Manual {slot,second,id:new_id,length:len}));
            }
            if second {
                actions[back] = Some(Action::Open(Page::Manual{slot,second:false,id,length}));
                codes[back] = memory::PREVIOUS;
                frames[back] = memory::layout::PAGE_BACK;
                actions[enter] = (length != 0).then_some(Action::ManualEnter(page));
                positions[enter] = packed;
                frames[enter] = ENTER;
                codes[enter] = if length == 0 {EMPTY_ENTER} else {CONFIRM};
            } else {
                frames[back] = original::RETURN;
                actions[enter] = Some(Action::Open(Page::Manual{slot,second:true,id,length}));
                frames[enter] = memory::layout::PAGE_FORWARD;
                codes[enter] = memory::NEXT;
                positions[enter][0] = 1;
            }
        }
        _ => unreachable!(),
    }
}

pub(super) fn tooltip(host:&dyn ClientHost, data:&[i32]) -> Option<String> {
    let translated = |k| host.text_string(&Text::translate(k,vec![])).ok();
    match data[0] {
        OPEN_MANUAL => translated(MANUAL_LABEL),
        OPEN_MATERIAL => translated(MATERIAL_LABEL),
        EMPTY_REGION => translated(EMPTY_MATERIAL),
        EMPTY_ENTER => translated(ENTER_LABEL),
        SYMBOL | CONFIRM => {
            let mut id = String::from("-");
            for word in data[2..8].chunks_exact(2) {
                let packed = super::super::number(word);
                if packed > 0 {for c in packed.to_string().chars() {id.push(c); id.push('-');}}
            }
            Some(if data[0] == CONFIRM {format!("{}: {id}",translated(ENTER_LABEL)?)} else {id})
        }
        _ => None,
    }
}
