//! Actual commands, arguments and feedback styles are staged from CommandInit.java.
use crate::{address::{Address,AddressKind},dhd::Dialling};
use mod_api::*;

#[derive(Clone,Copy)]
enum Action { SetPrimary, UnsetPrimary, GetPrimary, Disconnect }
struct Spec{
    usage:&'static str, path:&'static [&'static str], permission:u8,
    dim:&'static str,address:&'static str,flag:&'static str,action:Action,messages:&'static [(&'static str,&'static str)],
}
include!("gate_admin_generated.rs");

struct NineChevron;
impl CommandArgumentType for NineChevron{
    fn kind(&self)->CommandArgumentKind{CommandArgumentKind::Word}
    fn parse(&self,input:&str)->Result<String,CommandArgumentError>{
        Address::parse(input).ok().filter(|a|a.kind()==AddressKind::NineChevron)
            .map(|a|a.to_string()).ok_or_else(||CommandArgumentError::new(Text::translate(ARG_ERROR,vec![])))
    }
    fn suggest(&self,_:Option<&CommandSender>,_:&str)->Vec<CommandSuggestion>{vec![]}
}
pub(super) fn dimension_permission(head:&str)->Option<u8>{
    SPECS.iter().find(|s|!s.dim.is_empty() && head.split_ascii_whitespace().eq(s.path.iter().copied()))
        .map(|s|s.permission)
}

pub(crate) fn register_types(r:&mut dyn Registrar){
    r.register_command_argument(ADDRESS_NINE,NineChevron);
}
pub(crate) fn register(e:&mut RegisterCommandsEvent<'_>){
    for spec in SPECS{e.commands.push(Command::op(spec.usage,spec.permission));}
}
pub(crate) fn run(h:&mut dyn ServerHost,e:&RunModCommandEvent<'_>,dial:&Dialling)->Flow{
    let Some(spec)=SPECS.iter().find(|s|e.command.literals.iter().map(String::as_str).eq(s.path.iter().copied()))else{return Flow::Continue};
    if matches!(spec.action,Action::Disconnect) {
        let Some(CommandArgumentValue::Custom{kind,value,..})=e.command.argument(spec.address)else{return Flow::Cancel};
        let Some(CommandArgumentValue::Boolean(bypass))=e.command.argument(spec.flag)else{return Flow::Cancel};
        if kind!=ADDRESS_NINE{return Flow::Cancel}
        let Ok(address)=Address::parse(value)else{return Flow::Cancel};
        let outcome=dial.disconnect_for_command(h,&address,*bypass);
        let (key,color)=spec.messages[usize::from(outcome.is_none())];
        let mut text=Text::translate(key,vec![]);
        text.style.color=Some(color.into());
        if let Some(code)=outcome{
            text.children.extend([Text::literal(": "),crate::pda::feedback::plain_message(code)]);
        }
        let _=h.commands().feedback(text);
        return Flow::Cancel
    }
    let Some(CommandArgumentValue::String(id))=e.command.argument(spec.dim)else{return Flow::Cancel};
    if !crate::dimension_commands::effective_dimensions(h).contains(id){
        let _=h.commands().feedback(Text::translate("argument.dimension.invalid",vec![Text::literal(id.clone())]));
        return Flow::Cancel
    }
    let region=crate::universe::route_dimension(id);
    let supplied=if matches!(spec.action,Action::SetPrimary){
        let Some(CommandArgumentValue::Custom{kind,value,..})=e.command.argument(spec.address)else{return Flow::Cancel};
        if kind!=ADDRESS_NINE{return Flow::Cancel}
        let Ok(a)=Address::parse(value)else{return Flow::Cancel};
        Some(a)
    }else{None};
    let mut address=None;
    let n=match spec.action{
        Action::Disconnect=>unreachable!(),
        Action::SetPrimary|Action::UnsetPrimary=>{
            let Some(region)=region else{return Flow::Cancel};
            if !dial.registry.set_primary_for_command(h,&region.id,supplied){return Flow::Cancel}
            0
        }
        Action::GetPrimary=>{
            address=region.and_then(|r|dial.registry.primary_address(&r.id));
            usize::from(address.is_none())
        }
    };
    let (label,color)=spec.messages[n];
    let mut msg=Text::translate(label,vec![]);
    msg.style.color=Some(color.into());
    if let Some(a)=address{msg.children.extend([Text::literal(": "),crate::pda::address(&a)]);}
    let _=h.commands().feedback(msg);
    Flow::Cancel
}


