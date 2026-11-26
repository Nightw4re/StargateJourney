//! Apply the two original block-position commands to their actual protection owner.
use crate::protected_explosions as policy;
use mod_api::{Command,CommandArgumentValue,CommandSource,Compound,Flow,RegisterCommandsEvent,RunModCommandEvent,ServerHost,Tag,Text};

struct CommandSpec {
    usage:&'static str, path:&'static [&'static str], argument:&'static str, permission:u8, value:bool,
    changed:(&'static str,&'static str), unsupported:(&'static str,&'static str),
}
include!("protected_commands_generated.rs");

pub(crate) fn register(event:&mut RegisterCommandsEvent<'_>){
    for spec in COMMANDS{event.commands.push(Command::op(spec.usage,spec.permission));}
}
fn label((key,color):(&str,&str))->Text{
    let mut text=Text::translate(key,vec![]);text.style.color=Some(color.into());text
}
pub(crate) fn run(host:&mut dyn ServerHost,event:&RunModCommandEvent<'_>)->Flow{
    let Some(spec)=COMMANDS.iter().find(|spec|event.command.literals.iter().map(String::as_str).eq(spec.path.iter().copied()))else{return Flow::Continue};
    let Some(CommandArgumentValue::BlockPos(pos))=event.command.argument(spec.argument)else{return Flow::Continue};
    let Some(level)=event.command.dimension.id(host).and_then(|id|host.level(&id))else{return Flow::Cancel};
    if !level.is_loaded(host,*pos){
        let _=host.commands().feedback(Text::translate("argument.pos.unloaded",vec![]));
        return Flow::Cancel
    }
    let Some(state)=level.block_state(host,*pos).and_then(|s|host.block_state_string(s))else{return Flow::Cancel};
    let id=state.split('[').next().unwrap_or(&state);
    let Some((gate,required))=policy::command_target(id)else{
        let _=host.commands().feedback(label(spec.unsupported));return Flow::Cancel
    };
    let CommandSource::Player{player,..}=event.source else{return Flow::Cancel};
    let origin=if gate{
        let Some(base)=crate::milky_way::iris::protection_owner(host,level,*pos,&state)else{return Flow::Cancel};
        base
    }else{*pos};
    let Some(entity)=host.block_entity(level,origin)else{return Flow::Cancel};
    let Some(nbt)=entity.data(host)else{return Flow::Cancel};
    let protected=matches!(nbt.get(&policy::protection_field().into()),Some(Tag::Byte(n)) if *n!=0);
    let permission=player.permission_level(host).unwrap_or(0);
    if !policy::may_change(protected,permission,required){
        let _=player.action_bar(host,label(DENIED));
    }else{
        let data=Compound::from([(policy::protection_field().into(),Tag::Byte(i8::from(spec.value)))]);
        if protected==spec.value || matches!(entity.merge_data(host,data),Ok(true)){
            let _=host.commands().feedback(label(spec.changed));
        }
    }
    Flow::Cancel
}
