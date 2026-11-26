//! Horizon keypad transport for the source Universe and stop-motion gate address buffers.
use super::*;
use crate::milky_way::family_portal::universe_motion as motion;

const CONTROLLER:&str="sgjourney_universe_dhd";
const OPERATOR:&str="sgjourney_universe_operator";
type Key=(String,Pos);
static READY:Mutex<std::collections::BTreeSet<Key>>=Mutex::new(std::collections::BTreeSet::new());

pub(crate) fn ready(dimension:&str,pos:Pos,nbt:&Compound) {
    if motion::armed(nbt) && !motion::symbols(nbt).is_empty()
        && motion::integer(nbt,motion::ENCODED)==Some(motion::symbols(nbt).len() as i32)
        && let Ok(mut ready)=READY.lock(){ready.insert((dimension.into(),pos));}
}
pub(super) fn clear_queue(){if let Ok(mut ready)=READY.lock(){ready.clear();}}
fn entity(host:&dyn ServerHost,level:LevelRef,pos:Pos)->Option<mod_api::BlockEntityRef>{
    let id=block_at(host,level,pos)?;
    if !crate::milky_way::family_portal::has_buffer(&id){return None}
    host.block_entity(level,pos)
}
pub(super) fn read(host:&dyn ServerHost,session:&Session)->Option<Vec<i32>>{
    let level=host.level(&session.dimension)?;
    let data=entity(host,level,session.source?)?.data(host)?;
    Some(motion::symbols(&data).to_vec())
}
fn reset()->Compound{
    let mut delta=Compound::from([("address".into(),Tag::IntArray(vec![])),("encoded_symbols".into(),Tag::IntArray(vec![])),(motion::BUFFER.into(),Tag::IntArray(vec![])),(motion::ENCODED.into(),Tag::Int(0)),
                    (motion::ARMED.into(),Tag::Byte(0)),(motion::WAIT.into(),Tag::Int(1))]);
    crate::milky_way::family_portal::stop_motion::reset(&mut delta);
    delta
}
pub(super) fn erase(host:&mut dyn ServerHost,level:LevelRef,session:&Session){
    if let Some(e)=session.source.and_then(|pos|entity(host,level,pos)){let _=e.merge_data(host,reset());}
}

pub(super) fn click(owner:&Dialling,host:&mut dyn ServerHost,level:LevelRef,player:u128,session:&Session,button:i32)->bool{
    let Some(pos)=session.source else{return false};
    let Some(e)=entity(host,level,pos)else{return false};
    if owner.connections.contains(&session.dimension,pos){return false}
    if !dhd_source_ready(host,level,pos){return false}
    let Some(data)=e.data(host)else{return true};
    let buffered=motion::symbols(&data);
    let center=DhdRules::is_center_button(button);
    if center && buffered.is_empty() && owner.pending_dials.lock().is_ok_and(|p|p.contains_key(&PendingKey::Player(player))){return false}
    let address=Address::from_symbols(buffered);
    let mut encoded=None;
    let mut delta=Compound::new();
    let mut fire=false;
    if center{
        let Some(action)=crate::milky_way::family_portal::buffer_action(buffered.len(),buffered.contains(&i32::from(POINT_OF_ORIGIN)),
            address.is_ok_and(|a|a.can_be_dialed()),motion::integer(&data,motion::ENCODED).unwrap_or(0).max(0) as usize,motion::armed(&data)) else{return false};
        if matches!(action,motion::Action::Abort|motion::Action::Incomplete){
            delta=reset();
            crate::pda::feedback::remember(level.dimension_id(),pos,crate::pda::INCOMPLETE_ADDRESS,vec![Text::translate(crate::pda::ABORTED,vec![])]);
            history::record(host,level,session.dhd,buffered,history::INCOMPLETE_ADDRESS);
            tell(host,player,"DHD: incomplete address. Dialing aborted.");
        }else if action==motion::Action::Engage {
            fire=true;
            delta=reset();
        }else{
            delta.insert(motion::ARMED.into(),Tag::Byte(1));
            delta.insert(CONTROLLER.into(),Tag::IntArray(session.dhd.to_vec()));
            delta.insert(OPERATOR.into(),Tag::String(player.to_string().as_str().into()));
        }
    }else if !address.is_ok_and(|a|a.can_grow()){
        if motion::armed(&data){return true}
        delta=reset();
        crate::pda::feedback::remember(level.dimension_id(),pos,crate::pda::INVALID_ADDRESS,vec![crate::pda::feedback::overflow(buffered.last()==Some(&i32::from(POINT_OF_ORIGIN)))]);
        tell(host,player,"DHD: the address is complete and has been reset.");
    }else {
        let Some(base)=block_at(host,level,pos)else{return true};
        let Some(symbol)=crate::milky_way::family_portal::map_buffer_symbol(&base,&data,button)else{
            crate::pda::feedback::remember(level.dimension_id(),pos,crate::pda::SYMBOL_OUT_OF_BOUNDS,vec![Text::literal(button.to_string())]);
            tell(host,player,"DHD: symbol is outside this gate's symbol map.");
            return true;
        };
        if buffered.contains(&symbol){crate::pda::feedback::remember(level.dimension_id(),pos,crate::pda::SYMBOL_IN_ADDRESS,vec![Text::literal(symbol.to_string())]);tell(host,player,"DHD: duplicate symbol.");return true}
        let mut symbols=buffered.to_vec();symbols.push(symbol);
        if Address::from_symbols(&symbols).is_err(){return true}
        if crate::milky_way::family_portal::stop_buffer(&base){
            let mut physical=match data.get(&"encoded_symbols".into()){Some(Tag::IntArray(a))=>a.clone(),_=>vec![]};
            if !data.contains_key(&"current_symbol".into()){delta.insert("current_symbol".into(),Tag::Int(0));}
            if !physical.contains(&button){physical.push(button);}
            delta.insert("encoded_symbols".into(),Tag::IntArray(physical));
        }
        encoded=Some(symbol);
        delta.insert(motion::BUFFER.into(),Tag::IntArray(symbols));
        delta.insert(motion::ARMED.into(),Tag::Byte(0));
    }
    if e.merge_data(host,delta).is_ok(){
        if let Some(symbol)=encoded{crate::pda::feedback::remember(level.dimension_id(),pos,crate::pda::SYMBOL_ENCODED,vec![Text::literal(symbol.to_string())]);}
        if fire{let mut request=session.clone();request.symbols=buffered.to_vec();owner.engage(host,level,player,&request);}
        owner.refresh_keypads(host,&session.dimension);
    }
    true
}

pub(super) fn tick(owner:&Dialling,host:&mut dyn ServerHost,level:LevelRef){
    let Ok(mut guard)=READY.lock()else{return};
    let pending:Vec<_>=guard.extract_if(..,|(world,_)|world==level.dimension_id()).collect();
    drop(guard);
    for (dimension,pos) in pending{
        let Some(e)=entity(host,level,pos)else{continue};
        let Some(data)=e.data(host)else{continue};
        let symbols=motion::symbols(&data).to_vec();
        if !motion::armed(&data)||symbols.is_empty()||motion::integer(&data,motion::ENCODED)!=Some(symbols.len() as i32){continue}
        let mut request=None;
        if let (Some(Tag::IntArray(coords)),Some(Tag::String(uuid)))=(data.get(&CONTROLLER.into()),data.get(&OPERATOR.into()))
            && let (Ok(dhd),Ok(player))=(<Pos>::try_from(coords.as_slice()),uuid.to_string_lossy().parse::<u128>())
            && let Some(id)=block_at(host,level,dhd)
            && let Some(theme)=DHD_THEMES.iter().find(|theme|theme.block==id) {
            request=Some((player,Session{engraving:[None,None],window:0,dimension:dimension.clone(),dhd,source:Some(pos),
                link_range:DHD_LINK_DISTANCE,theme,connected:false,symbols}));
        }
        if !matches!(e.merge_data(host,reset()),Ok(true)){continue}
        if let Some((player,request))=request
            && !owner.connections.contains(&dimension,pos){
            owner.engage(host,level,player,&request);
        }
        owner.refresh_keypads(host,&dimension);
    }
}
