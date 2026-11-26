//! Present Java's inherited DHD tooltip fields using Horizon's item components.
use mod_api::{ClientHost,Compound,ItemPart,Registrar,Tag,Text,TooltipEvent};
use super::{original,string};

#[derive(Clone,Copy)]
enum Field{Text,Crystal,Origin,Symbols,Energy,Ungenerated}
include!("dhd_item_hints_generated.rs");

pub(super) fn register(registrar:&mut dyn Registrar){
    for &id in BLOCKS{
        let key=registrar.item_key(id);
        registrar.item_part(key,DhdItem);
    }
}
fn has_crystal(data:&Compound)->bool{
    let Some(Tag::Compound(inv))=data.get(&CRYSTALS.into()) else{return false};
    let Some(Tag::List(items))=inv.get(&ITEMS.into())else{return false};
    let Some(Tag::Compound(first))=items.get(FIRST)else{return false};
    string(first,ID).as_deref()==Some(CONTROL) && matches!(first.get(&COUNT.into()),Some(Tag::Int(n)) if *n>MINIMUM)
}
fn energy(data:&Compound)->i64{
    match data.get(&ENERGY.into()){
        Some(Tag::Long(v))=>*v,Some(Tag::Int(v))=>i64::from(*v),Some(Tag::Short(v))=>i64::from(*v),Some(Tag::Byte(v))=>i64::from(*v),_=>0
    }
}
struct DhdItem;
#[mod_api::horizon_part]
impl ItemPart for DhdItem{
    fn tooltip(&self,host:&dyn ClientHost,event:&mut TooltipEvent<'_>){
        let empty=Compound::default();
        let data=event.stack.components().and_then(|patch|match patch.as_nbt().get(&"minecraft:block_entity_data".into()){
            Some(Tag::Compound(data))=>Some(data),_=>None
        }).unwrap_or(&empty);
        let unique=crate::milky_way::client_views::unique_symbols(host);
        for &(field,key,color,italic) in ROWS{
            let mut line=Text::translate(if matches!(field,Field::Symbols){LABELS[usize::from(!unique)]}else{key},vec![]);
            match field {
                Field::Crystal if !has_crystal(data)=>continue,
                Field::Ungenerated if !matches!(data.get(&STEP.into()),Some(Tag::Byte(n)) if PENDING.contains(n))=>continue,
                Field::Energy=>line.children.push(Text::literal(format!(": {}",crate::energy::format_energy(energy(data))))),
                Field::Origin|Field::Symbols=>{
                    let origin=matches!(field,Field::Origin);
                    let key=if origin{ORIGIN}else{SYMBOLS};
                    line.children.push(Text::literal(": "));
                    if let Some(id)=string(data,key){
                        let name=if origin{super::origin_pack::name(&id)}else{super::symbols_pack::names(&id).map(|entry|entry.0).or_else(||original::symbols(&id).map(|(_,n)|n.to_owned()))}
                            .unwrap_or_else(||ERROR.to_owned());
                        line.children.push(Text::translate(name,vec![]));
                    }
                }
                _=>{}
            }
            if italic{line.style.italic=Some(true)}
            event.lines.push((line,color));
        }
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn crystal_message_requires_original_first_entry_and_positive_count(){
        fn item(id:&str,n:i32)->Tag{Tag::Compound(Compound::from([(ID.into(),Tag::String(id.into())),(COUNT.into(),Tag::Int(n))]))}
        let check=|items|has_crystal(&Compound::from([(CRYSTALS.into(),Tag::Compound(Compound::from([(ITEMS.into(),Tag::List(items))])))]));
        assert!(check(vec![item(CONTROL,1)]));
        assert!(!check(vec![item(CONTROL,0)]));
        assert!(!check(vec![item("other",1),item(CONTROL,1)]));
    }
}
