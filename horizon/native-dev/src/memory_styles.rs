//! Styles for persisted entry fields available to Horizon.
use mod_api::{Compound,Tag,Text};
use crate::address::{Address,AddressKind};
use crate::crystal_memory as data;

#[derive(Clone,Copy)]
struct Ink(&'static str,u32);
include!("memory_styles_generated.rs");

fn address_ink(entry:&Compound)->Ink {
    let address=match entry.get(&data::ADDRESS_KEY.into()){
        Some(Tag::IntArray(symbols))=>Address::from_symbols(symbols).ok(),
        _=>None,
    };
    let index=match address.map(|a|a.kind()) {
        Some(AddressKind::SevenChevron)=>1,
        Some(AddressKind::EightChevron)=>2,
        Some(AddressKind::NineChevron)=>3,
        _=>0,
    };
    ADDRESS_INKS[index]
}
fn colored(mut text:Text, ink:Ink)->Text {
    text.style.color=Some(ink.0.into());
    text
}
pub(super) fn deletion(confirmation:bool, text:Text)->Text {
    colored(text, if confirmation {CONFIRM} else {CANCEL})
}
pub(super) fn title_color(entry:&Compound)->u32 {
    if !data::name(entry).is_empty(){return TITLE_NAME.1}
    entry_ink(entry,data::kind_key(entry)).map_or(0xffff_ffff,|ink|ink.1)
}
pub(super) fn type_color(entry:&Compound)->u32 {
    type_ink(data::kind_key(entry)).map_or(0xffff_ffff,|ink|ink.1)
}
pub(super) fn component(entry:&Compound,include_name:bool)->Text {
    let name=data::name(entry);
    let mut content=if include_name && data::kind_key(entry)==UNKNOWN_TYPE {
        Text::translate(UNKNOWN_KEY,vec![])
    } else {Text::literal(data::display(entry))};
    if let Some(ink)=entry_ink(entry,data::kind_key(entry)){content=colored(content,ink);}
    if include_name && !name.is_empty() {
        let mut result=Text::literal("");
        result.children.push(colored(Text::literal(format!("[{name}] ")),NAMED));
        result.children.push(content);
        result
    } else {content}
}
pub(super) fn indexed(entry:&Compound,index:usize)->Text {
    let mut result=Text::literal("");
    result.children.push(colored(Text::literal(format!("[{index}] ")),INDEX));
    result.children.push(component(entry,true));
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    fn entry(key:&str)->Compound {
        (0..16).map(|i|Compound::from([(data::KIND.into(),Tag::Int(i))]))
            .find(|e|data::kind_key(e)==key).unwrap()
    }

    #[test] fn connection_name_and_class_have_separate_styles_without_a_jvm_identity() {
        let mut value=entry("tooltip.sgjourney.stargate_connection_result");
        assert_eq!(title_color(&value),0xff0000aa);
        assert!(data::display(&value).ends_with("StargateConnection$Result"));
        assert!(!data::display(&value).contains('@'));
        value.insert(data::NAME.into(),Tag::String("Earth".into()));
        let result=indexed(&value,4);
        assert_eq!(title_color(&value),0xff55ff55);
        assert_eq!(result.children[0].style.color.as_deref(),Some("blue"));
        let inner=&result.children[1];
        assert_eq!(inner.children[0].style.color.as_deref(),Some("green"));
        assert_eq!(inner.children[1].style.color.as_deref(),Some("dark_blue"));
    }
    #[test] fn address_color_uses_the_original_effective_chevron_count() {
        let mut value=entry("tooltip.sgjourney.address");
        value.insert(data::ADDRESS_KEY.into(),Tag::IntArray(vec![1,2,3,4,5,6]));
        assert_eq!(title_color(&value),0xffffaa00);
        value.insert(data::ADDRESS_KEY.into(),Tag::IntArray(vec![1,2,3,4,5,6,7]));
        assert_eq!(title_color(&value),0xffff55ff);
    }
}
