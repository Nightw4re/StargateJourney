//! AbstractStargateEntity.recentFeedback lasts for the loaded block entity's lifetime.
use super::*;
use std::sync::Mutex;

type Key = (String, Pos);
type Record = (i32, Vec<Text>);
static RECENT: Mutex<BTreeMap<Key,Record>> = Mutex::new(BTreeMap::new());

fn write(records:&mut BTreeMap<Key,Record>, key:Key, code:i32, args:Vec<Text>){
    if code != FEEDBACK_IGNORED && usize::try_from(code).ok().is_some_and(|i|i<FEEDBACK_MESSAGES.len()){
        records.insert(key,(code,args));
    }
}
pub(crate) fn incomplete(len:usize)->Text{
    let key=if crate::generated::AddressRules::has_min_valid_length(len as i32){NO_ORIGIN}else{TOO_SHORT};
    Text::translate(key,vec![])
}
pub(crate) fn overflow(origin:bool)->Text{Text::translate(if origin {AFTER_ORIGIN}else{TOO_LONG},vec![])}
pub(crate) fn remember(world:&str,pos:Pos,code:i32,args:Vec<Text>){
    write(&mut RECENT.lock().unwrap(),(world.into(),pos),code,args);
}
pub(crate) fn forget(world:&str,pos:Pos){RECENT.lock().unwrap().remove(&(world.into(),pos));}
pub(crate) fn clear(){RECENT.lock().unwrap().clear();}
fn display(record:Option<&Record>)->Text{
    let (code,args)=record.cloned().unwrap_or((FEEDBACK_DEFAULT,Vec::new()));
    let (key,color)=FEEDBACK_MESSAGES[code as usize];
    tint(Text::translate(key,args),color)
}
pub(crate) fn plain_message(code:i32)->Text {
    display(Some(&(code,Vec::new())))
}
pub(super) fn read(world:&str,pos:Pos)->Text{
    display(RECENT.lock().unwrap().get(&(world.into(),pos)))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn transient_feedback_retains_args_and_ignores_none_until_entity_unload(){
        let a=("world".into(),[1,0,1]);
        let b=("other".into(),[1,0,1]);
        let mut entries=BTreeMap::new();
        write(&mut entries,a.clone(),SYMBOL_ENCODED,vec![Text::literal("3")]);
        write(&mut entries,a.clone(),FEEDBACK_IGNORED,vec![]);
        write(&mut entries,b.clone(),ENCODE_WHEN_CONNECTED,vec![]);
        assert_eq!(entries[&a].0,SYMBOL_ENCODED);
        assert_eq!(entries[&a].1.len(),1);
        assert_eq!(display(entries.get(&b)).style.color.as_deref(),Some("red"));
        entries.remove(&a);
        assert_eq!(display(entries.get(&a)).style.color,None);
        assert!(entries.contains_key(&b));
    }
}

