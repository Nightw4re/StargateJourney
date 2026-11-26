//! Server registry identity, original item component, and item interaction with the base block.
use mod_api::*;
use crate::gate_variant_rules::GateVariantRules;
include!("gate_variants_generated.rs");
pub(super) fn selected<'a>(data:&'a Compound)->String{
    match data.get(&TAG.into()){Some(Tag::String(s))=>s.to_string_lossy(),_=>EMPTY.into()}
}
pub(crate) fn uses_defaults(data:&Compound,base:&str)->bool {
    let selected=selected(data);
    !ROWS.iter().any(|row|row.0==selected && row.1==base)
}
pub(super) fn sync(data:&Compound,to:&mut Compound){
    for key in [TAG,"point_of_origin","symbols","engaged_chevrons","address_buffer","current_symbol","symbol_buffer"]{
        if let Some(v)=data.get(&key.into()){to.insert(key.into(),v.clone());}
    }
}
pub(super) fn register(r:&mut dyn Registrar){
    let key=r.item_key(ID);r.item_part(key,Crystal);
}
pub(crate) fn creative(h:&dyn ClientHost,e:&mut BuildCreativeModeTabContentsEvent<'_>){
    if e.tab!=TAB{return}
    let Some(base)=Identifier::parse(ID).ok().and_then(|id|h.item_key(&id)).and_then(|key|ItemStack::new(key,1))else{return};
    for &(variant,_,_) in ROWS{
        let mut stack=base.clone();
        if stack.apply_components(&Compound::from([(COMPONENT.into(),Tag::String(variant.into())),("minecraft:enchantment_glint_override".into(),Tag::Byte(1))])).is_ok(){
            e.items.push(stack);
        }
    }
}
fn component(s:&ItemStack)->Option<String>{
    if let Tag::String(v)=s.components()?.as_nbt().get(&COMPONENT.into())?{Some(v.to_string_lossy())}else{None}
}
struct Crystal;
#[mod_api::horizon_part]
impl ItemPart for Crystal{
    fn tooltip(&self,_:&dyn ClientHost,e:&mut TooltipEvent<'_>){
        if let Some(id)=component(e.stack){
            if let Some(row)=ROWS.iter().find(|row|row.0==id){
                let mut line=Text::translate("tooltip.sgjourney.requires",vec![]);
                line.children.extend([Text::literal(": "),Text::translate(format!("block.{}",row.1.replace(':',".")),vec![])]);
                e.lines.push((line,0xffff55ff));
            }
            let mut line=Text::translate("tooltip.sgjourney.variant",vec![]);line.children.push(Text::literal(format!(": {id}")));
            e.lines.push((line,0xff55ff55));
        }
        e.lines.push((Text::translate("tooltip.sgjourney.stargate_variant.description",vec![]),0xffaaaaaa));
    }
    fn use_on(&self,side:HostSide<'_>,e:&mut UseOnEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(h)=side else{return None};
        let p=h.player(e.player)?;let level=p.level(h)?;let state=h.block_state_string(level.block_state(h,e.pos)?)?;
        let clicked=state.split('[').next()?;
        let pos=if clicked==super::BASE || super::family_portal::profile(clicked).is_some(){e.pos}
            else{super::power::base_at_port(h,level,e.pos)?};
        let state=h.block_state_string(level.block_state(h,pos)?)?;
        let base=state.split('[').next()?;
        let be=h.block_entity(level,pos)?;let data=be.data(h)?;
        if matches!(data.get(&"protected".into()),Some(Tag::Byte(1)))&&p.permission_level(h)?<crate::protected_explosions::required(base,super::iris::source::PROTECTED_PERMISSION){
            let _=p.action_bar(h,Text::translate("block.sgjourney.protected_permissions",vec![]));return Some(InteractionResult::Fail)
        }
        let hand=ItemPlace::PlayerSlot{player:e.player,slot:if e.hand==Hand::Off{-106}else{p.selected_slot(h)? as i32}};
        let held=hand.resource(h)?;let requested=component(&held.to_stack(1)?);
        let row=requested.as_ref().and_then(|s|ROWS.iter().find(|r|r.0==s));
        let old=selected(&data);
        // The original empty branch calls ResourceLocation.equals(String), which never succeeds.
        let action=GateVariantRules::action(requested.as_ref().is_some_and(|s|s==&old),row.is_some(),row.is_none_or(|v|v.1==base));
        if action!=0{
            let _=p.action_bar(h,Text::translate(if action==1{"block.sgjourney.stargate.same_variant"}else{"block.sgjourney.stargate.incorrect_stargate_type"},vec![]));
            return Some(InteractionResult::SuccessServer)
        }
        let consume=GateVariantRules::consumes(p.game_mode(h)?==GameMode::Creative,action);
        let chosen=requested.as_deref().unwrap_or(EMPTY);
        let result=h.transaction(|h,tx|{
            if consume&&hand.extract(h,tx,&held,1)!=1{return Err(())}
            be.merge_data(h,Compound::from([(TAG.into(),Tag::String(chosen.into()))])).map_err(|_|())?;
            if super::property(&state,"skin").is_some(){
                let skin=super::family_portal::skin(base,chosen);
                if super::property(&state,"skin")!=Some(skin)&&!h.set_block_property_with(pos,"skin",skin,3){return Err(())}
            }
            Ok(())
        });
        Some(if result.is_ok(){InteractionResult::SuccessServer}else{InteractionResult::Fail})
    }
}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn source_pegasus_boot_and_chevron_positions(){
        assert_eq!(GateVariantRules::pegasus_chevron_position(0),0);
        assert_eq!(GateVariantRules::pegasus_chevron_position(8),32);
        assert_eq!(GateVariantRules::pegasus_boot_progress(11,3).unwrap(),3);
        assert!(GateVariantRules::pegasus_boot_encoded(3,4));
        assert!(!GateVariantRules::pegasus_boot_encoded(4,4));
    }
    #[test]fn only_stock_or_unknown_variants_follow_back_lighting_options(){
        for &(variant,base,_) in ROWS{
            let data=Compound::from([(TAG.into(),Tag::String(variant.into()))]);
            assert!(!uses_defaults(&data,base));
            assert!(uses_defaults(&data,"unregistered"));
        }
        assert!(uses_defaults(&Compound::default(),super::super::BASE));
    }
    #[test]fn source_registry_and_crystal_outcomes(){
        assert!(ROWS.iter().any(|&(id,base,_)|id=="sgjourney:classic_milky_way"&&base=="sgjourney:classic_stargate"));
        assert_eq!(GateVariantRules::action(true,true,true),1);
        assert_eq!(GateVariantRules::action(false,true,false),2);
        assert_eq!(GateVariantRules::action(false,false,false),0);
        assert!(!GateVariantRules::consumes(true,0));assert!(!GateVariantRules::consumes(false,1));
    }
}

#[path="gate_variant_reload.rs"]
pub(crate) mod reload;
