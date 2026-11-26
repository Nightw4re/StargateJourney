//! Horizon item decoration hooks for the Java memory-crystal display.
use mod_api::{ClientHost, ItemBarEvent, ItemPart, Registrar, Tag, Text, TooltipEvent};
use crate::{crystal_memory as memory, crystal_programming_generated::HOLDER_CRYSTALS};

include!("memory_presentation_generated.rs");

#[allow(warnings)]
#[path = "memory_display_rules.rs"]
mod original;

fn bar(size: usize, capacity: usize) -> Option<(i32, u32)> {
    let size = i32::try_from(size).ok()?;
    let capacity = i32::try_from(capacity).ok()?;
    original::MemoryDisplayRules::visible(size)
        .then(|| (original::MemoryDisplayRules::width(size, capacity), COLOR))
}

pub(super) fn computer_bar(_: &dyn ClientHost, event: &mut ItemBarEvent<'_>) {
    *event.bar = super::held_data_ref(event.stack).ok().flatten().and_then(|item| {
        let Tag::String(id) = item.get(&"id".into())? else { return None };
        let capacity = crate::crystal_settings::memory_capacity(id.to_string_lossy().as_ref(), true)?;
        let component = match item.get(&"components".into()) {
            Some(Tag::Compound(parts)) => parts.get(&memory::COMPONENT.into()),
            _ => None,
        };
        bar(memory::count(component), capacity)
    });
}

pub(super) fn register(registrar: &mut dyn Registrar) {
    for &id in HOLDER_CRYSTALS {
        if memory::capacity(id).is_some() {
            let key = registrar.item_key(id);
            registrar.item_part(key, MemoryDisplay(id));
        }
    }
}

pub(super) fn computer_tooltip(host: &dyn ClientHost, event: &mut TooltipEvent<'_>) {
    let held = super::held_data_ref(event.stack).ok().flatten()
        .and_then(|data| mod_api::ItemStack::from_nbt(host, data));
    let mut label = Text::translate(HOLDING, vec![]);
    label.children.push(Text::literal(": "));
    label.children.push(match held {
        Some(stack) => Text::translate("chat.square_brackets", vec![Text::literal(host.hover_name(&stack))]),
        None => Text::literal(EMPTY),
    });
    event.lines.push((label, 0xffffffff));
    append_hints(event, COMPUTER_HINTS);
}

fn append_hints(event: &mut TooltipEvent<'_>, hints: &[(&str, u32, bool)]) {
    for &(key, shade, italic) in hints {
        let mut line = Text::translate(key, vec![]);
        line.style.italic = Some(italic);
        event.lines.push((line, shade));
    }
}

struct MemoryDisplay(&'static str);

#[mod_api::horizon_part]
impl ItemPart for MemoryDisplay {
    fn item_bar(&self, _: &dyn ClientHost, event: &mut ItemBarEvent<'_>) {
        let component = event.stack.components().and_then(|p| p.as_nbt().get(&memory::COMPONENT.into()));
        *event.bar = crate::crystal_settings::memory_capacity(self.0,true).and_then(|cap|bar(memory::count(component),cap));
    }

    fn tooltip(&self, _: &dyn ClientHost, event: &mut TooltipEvent<'_>) {
        let component = event.stack.components().and_then(|p| p.as_nbt().get(&memory::COMPONENT.into()));
        let entries = memory::entry_tags(component).unwrap_or_default();
        let size = entries.len();
        let mut label = Text::translate(CAPACITY_LABEL, vec![]);
        let Some(cap)=crate::crystal_settings::memory_capacity(self.0,true) else {return};
        label.children.push(Text::literal(format!(": {size}/{cap}")));
        event.lines.push((label, 0x5555ffff));
        for (index, tag) in entries.iter().take(VISIBLE_ENTRIES).enumerate() {
            let Tag::Compound(entry) = tag else { continue };
            let mut line = Text::literal(format!("[{index}] "));
            let key = memory::kind_key(entry);
            let mut kind = Text::translate(key, vec![]);
            kind.style.color = type_color(key);
            line.children.push(kind);
            event.lines.push((line, 0x5555ffff));
        }
        if size > OVERFLOW_MARK.0 {
            event.lines.push((Text::literal(OVERFLOW_MARK.1), 0x5555ffff));
        }
        append_hints(event, HINTS);
    }
}

