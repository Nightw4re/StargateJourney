//! Redstone is sampled at the neighbor hook for each Java ring piece, before later updates can erase a pulse.
use std::collections::BTreeMap;
use std::sync::Mutex;
use mod_api::{self,BlockPart,BlockState,Compound,Host,LevelRef,LevelTicksHost,NeighborChangedEvent,Registrar,ServerHost,SoundSource,Tag};
use super::{Facing,Pos,property,facing};
use crate::address::Address;
use crate::dhd::Dialling;

struct Profile{
    base:&'static str,ring:&'static str,units:i32,count:i32,step:i32,symbol:fn(i32)->i32,
    edge:fn(i32,i32,bool,i32,usize)->Edge,release:bool,lock:Option<&'static str>,open:Option<&'static str>,close:Option<&'static str>,
}
mod source{use super::Profile;include!("manual_dial_generated.rs");}
const MODE:&str="sgjourney_manual_active";
const OPEN:&str="is_chevron_open";
const ADDRESS:&str="address";
const ENCODED:&str="encoded_symbols";
const FEEDBACK:&str="sgjourney_manual_feedback";
const ROTATION:&str="rotation";
const OLD:&str="old_rotation";
type Key=(String,Pos);
struct Sample{base:Pos,cell:Pos,gate:&'static Profile,part:String,strength:i32}
static QUEUE:Mutex<BTreeMap<String,Vec<Sample>>>=Mutex::new(BTreeMap::new());
#[derive(Default)]
struct SignalSet{parts:BTreeMap<String,i32>}
impl SignalSet{
    fn best(&self)->i32{self.parts.values().copied().max().unwrap_or(0)}
    fn update(&mut self,part:String,value:i32)->(i32,i32){
        let before=self.best();
        if value==0{self.parts.remove(&part);}else{self.parts.insert(part,value);}
        (before,self.best())
    }
}
static ACTIVE:Mutex<BTreeMap<Key,SignalSet>>=Mutex::new(BTreeMap::new());

pub(crate) fn clear(){
    crate::pda::feedback::clear();
    if let Ok(mut queue)=QUEUE.lock(){queue.clear();}
    if let Ok(mut states)=ACTIVE.lock(){states.clear();}
}
pub(crate) fn forget(world:&str,base:Pos){
    crate::pda::feedback::forget(world,base);
    if let Ok(mut active)=ACTIVE.lock(){active.remove(&(world.into(),base));}
    if let Ok(mut queue)=QUEUE.lock() && let Some(batch)=queue.get_mut(world){batch.retain(|sample|sample.base!=base);}
}
pub(super) fn register(reg:&mut dyn Registrar){
    for profile in source::PROFILES{
        for id in [profile.base,profile.ring]{let key=reg.block_key(id);reg.block_part(key,Input(profile));}
    }
}
fn anchor(state:&str,cell:Pos,profile:&Profile)->Option<(Pos,String)>{
    if state.split('[').next()?==profile.base{return Some((cell,"base".into()))}
    let part=property(state,"stargate_part")?;
    let (x,y)=if profile.base==super::BASE{
        let &(_,x,y)=super::PARTS.iter().find(|&&(p,_,_)|p==super::iris::unshielded(part))?;(x,y)
    }else{super::families::part_offset(profile.base,part)?};
    Some((facing(state)?.at(cell,-x,-y),part.to_string()))
}
struct Input(&'static Profile);
#[mod_api::horizon_part]
impl BlockPart for Input {
    fn neighbor_changed(&self,level:&mut dyn LevelTicksHost,e:&mut NeighborChangedEvent){
        if !crate::dhd::gate_policy::redstone(){return}
        let pos=[e.pos.x,e.pos.y,e.pos.z];
        let Some((base,part))=level.state_string(e.state).and_then(|state|anchor(&state,pos,self.0))else{return};
        let above=pos[1].checked_add(1).map(|y|[pos[0],y,pos[2]]);
        let powered=level.has_neighbor_signal(pos)||above.is_some_and(|p|level.has_neighbor_signal(p));
        let sample=Sample{base,part,cell:pos,gate:self.0,strength:if powered{level.best_neighbor_signal(pos)}else{0}};
        if let Ok(mut queue)=QUEUE.lock(){queue.entry(e.dimension.key().id().into()).or_default().push(sample);}
    }
}
pub(crate) fn spinning(data:&Compound)->bool{
    int(data,ROTATION).zip(int(data,OLD)).is_some_and(|(a,b)|a!=b)
}
pub(super) fn default_chevron(index:usize)->Option<i32>{source::DEFAULT_CHEVRONS.get(index).map(|&v|v as i32)}
pub(crate) fn lights(count:usize,open:bool)->u16{
    source::DEFAULT_CHEVRONS.iter().take(count).fold(u16::from(open),|bits,&index|bits | (1<<index))
}
pub(crate) fn read_rotation(base:&str,data:&Compound,degrees:Option<f32>)->Option<(i32,i32)>{
    let profile=source::PROFILES.iter().find(|p|p.base==base)?;
    let position=degrees.map(|angle|((angle*profile.units as f32/360.).round() as i32).rem_euclid(profile.units))
        .unwrap_or_else(||angle(profile,data));
    Some((position,(profile.symbol)(position)))
}
pub(crate) fn dynamic_idle(base:&str)->bool{
    source::PROFILES.iter().any(|p|p.base==base && !p.release && !super::family_portal::has_buffer(base))
}
pub(crate) fn has_manual(data:&Compound)->bool{matches!(data.get(&MODE.into()),Some(Tag::Byte(1)))}
fn int(data:&Compound,key:&str)->Option<i32>{match data.get(&key.into()){Some(Tag::Int(i))=>Some(*i),_=>None}}
fn items(data:&Compound,key:&str)->Vec<i32>{match data.get(&key.into()){Some(Tag::IntArray(v))=>v.clone(),_=>vec![]}}
fn is_open(data:&Compound)->bool{matches!(data.get(&OPEN.into()),Some(Tag::Byte(1)))}
fn changed(data:&mut Compound,key:&str,value:Tag)->bool{
    if data.get(&key.into())==Some(&value){return false} data.insert(key.into(),value);true
}
fn angle(p:&Profile,nbt:&Compound)->i32{
    int(nbt,ROTATION).or_else(||int(nbt,"Rotation")).unwrap_or_else(||super::family_portal::reset_rotation(p.base).unwrap_or(0)).rem_euclid(p.units)
}
pub(crate) fn incoming_close_sound(host:&dyn ServerHost,level:LevelRef,base:Pos)->Option<(&'static str,[f64;3])>{
    let cell=host.block_state_string(level.block_state(host,base)?)?;
    let p=source::PROFILES.iter().find(|p|p.release && Some(p.base)==cell.split('[').next())?;
    let data=host.block_entity(level,base)?.data(host)?;
    if !is_open(&data){return None}
    let address=items(&data,ADDRESS);
    let symbol=(p.symbol)(angle(p,&data));
    let n=crate::gate_variant_rules::GateVariantRules::current_chevron(symbol,address.len() as i32,address.last().copied().unwrap_or(-1)) as usize;
    let cue=super::family_portal::milky_body(&data).and_then(|body|body.film.cues[0].get(n)).copied().or(p.close)?;
    let center=super::portal_center(host,level,base,facing(&cell)?)?;
    Some((cue,center))
}
pub(crate) fn feedback(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,code:i32){
    if let Some(be)=host.block_entity(level,pos) && be.data(host).is_some_and(|data|has_manual(&data)){
        let _=be.merge_data(host,Compound::from([(FEEDBACK.into(),Tag::Int(code))]));
    }
}
pub(crate) fn read_entry(host:&dyn ServerHost,dimension:&str,pos:Option<Pos>)->Option<Vec<i32>>{
    let level=host.level(dimension)?;
    let data=host.block_entity(level,pos?)?.data(host)?;
    has_manual(&data).then(||items(&data,ADDRESS))
}
pub(crate) fn store_entry(host:&mut dyn ServerHost,level:LevelRef,source:Option<Pos>,symbols:&[i32]){
    let Some(be)=source.and_then(|pos|host.block_entity(level,pos))else{return};
    if !be.data(host).is_some_and(|n|has_manual(&n)){return}
    let _=be.merge_data(host,Compound::from([(ADDRESS.into(),Tag::IntArray(symbols.to_vec()))]));
}
pub(crate) fn update_tag(nbt:&Compound,out:&mut Compound){
    for key in [MODE,OPEN,ADDRESS,ENCODED,ROTATION,OLD]{if let Some(v)=nbt.get(&key.into()){out.insert(key.into(),v.clone());}}
}
pub(super) fn raised_symbol(data:&Compound,base:&str)->Option<i32>{
    let p=source::PROFILES.iter().find(|p|p.base==base)?;
    is_open(data).then(||(p.symbol)(angle(p,data)))
}
pub(crate) fn pose(nbt:&Compound,base:&str,partial:f32)->Option<(f32,usize,bool)>{
    if !has_manual(nbt){return None}
    let p=source::PROFILES.iter().find(|p|p.base==base)?;
    let now=angle(p,nbt);let old=int(nbt,OLD).unwrap_or(now);
    Some(((old as f32+(now-old) as f32*partial)*360./p.units as f32,items(nbt,ADDRESS).len(),is_open(nbt)))
}
pub(crate) fn tick(world:&str,pos:Pos,base:&str,data:&mut Compound,connected:bool)->bool{
    if connected{
        if !has_manual(data){return false}
        for (k,v) in [(MODE,Tag::Byte(0)),(OPEN,Tag::Byte(0)),(ADDRESS,Tag::IntArray(vec![])),(ENCODED,Tag::IntArray(vec![]))]{changed(data,k,v);}
        return true;
    }
    let strength=ACTIVE.lock().ok().and_then(|s|s.get(&(world.into(),pos)).map(SignalSet::best)).unwrap_or(0);
    let Some(p)=source::PROFILES.iter().find(|p|p.base==base)else{return false};
    if super::family_portal::has_buffer(base) &&
        super::family_portal::universe_motion::symbols(data).len()>int(data,"symbol_buffer").unwrap_or(0).max(0) as usize {return false}
    let direction=source::direction(strength);
    if direction==0 && !has_manual(data){return false}
    let old=angle(p,data);
    let step=if p.release && is_open(data){0}else{direction*p.step};
    let mut next=(old+step).rem_euclid(p.units);
    if step!=0{next-=next%p.step;}
    let old_unwrapped=if old+step<0{old+p.units}else if old+step>=p.units{old-p.units}else{old};
    let mut dirty=changed(data,MODE,Tag::Byte(1));
    dirty|=changed(data,OLD,Tag::Int(old_unwrapped));
    dirty|=changed(data,ROTATION,Tag::Int(next));
    dirty
}

#[derive(Debug,Clone,Copy,PartialEq,Eq)]
enum Edge{Nothing,Open,Encode,Close,Disconnect}
fn edge(p:&Profile,previous:i32,current:i32,connected:bool,symbol:i32,has_address:bool)->Edge{
    if previous==current{Edge::Nothing}else{(p.edge)(previous,current,connected,symbol,usize::from(has_address))}
}
fn encode(p:&Profile,address:&mut Vec<i32>,encoded:&mut Vec<i32>,physical:i32,mapped:Option<i32>,action:Edge)->(i32,Option<&'static str>,bool){
    let Some(symbol)=mapped else{return (source::SYMBOL_OUT_OF_BOUNDS,None,false)};
    if address.contains(&symbol){return (source::SYMBOL_IN_ADDRESS,if action==Edge::Close{p.close}else{None},false)}
    if !Address::from_symbols(address).is_ok_and(|a|a.can_grow()){return (source::INVALID_ADDRESS,None,false)}
    address.push(symbol);encoded.push(physical);
    let Ok(attempt)=Address::from_symbols(address)else{return (source::INVALID_ADDRESS,None,false)};
    if !attempt.can_grow(){
        if attempt.can_be_dialed(){return (source::SYMBOL_ENCODED,p.lock,true)}
        return (source::INCOMPLETE_ADDRESS,p.lock,false)
    }
    (source::SYMBOL_ENCODED,p.lock,false)
}

pub(crate) fn inputs(owner:&Dialling,host:&mut dyn ServerHost,level:LevelRef){
    let batch=QUEUE.lock().ok().and_then(|mut q|q.remove(level.dimension_id())).unwrap_or_default();
    for s in batch{
        let Some(cell)=level.block_state(host,s.cell).and_then(|st|host.block_state_string(st))else{continue};
        if !matches!(cell.split('[').next(),Some(id) if id==s.gate.base||id==s.gate.ring) || anchor(&cell,s.cell,s.gate)!=Some((s.base,s.part.clone())){continue}
        let state=level.block_state(host,s.base).and_then(|st|host.block_state_string(st));
        if !state.is_some_and(|st|st.split('[').next()==Some(s.gate.base) && property(&st,"assembled")==Some("true")){continue}
        let key=(level.dimension_id().to_string(),s.base);
        let (before,after)={let Ok(mut active)=ACTIVE.lock()else{return};
            let set=active.entry(key.clone()).or_default();let pair=set.update(s.part,s.strength);
            if set.parts.is_empty(){active.remove(&key);} pair};
        if before==after{continue}
        let Some(be)=host.block_entity(level,s.base)else{continue};
        let Some(data)=be.data(host)else{continue};
        let p=s.gate;let physical=(p.symbol)(angle(p,&data));
        let mut address=items(&data,ADDRESS);
        let chevron=crate::gate_variant_rules::GateVariantRules::current_chevron(physical,address.len() as i32,address.last().copied().unwrap_or(-1)) as usize;
        let mut encoded=items(&data,ENCODED);
        let action=edge(p,before,after,owner.connections.contains(level.dimension_id(),s.base),physical,!address.is_empty());
        if action==Edge::Nothing{continue}
        if action==Edge::Disconnect{
            let _=be.merge_data(host,Compound::from([(FEEDBACK.into(),Tag::Int(source::CONNECTION_ENDED_BY_POINT_OF_ORIGIN))]));
            crate::pda::feedback::remember(level.dimension_id(),s.base,source::CONNECTION_ENDED_BY_POINT_OF_ORIGIN,vec![]);
            owner.manual_disconnect(host,level,s.base,crate::pda::CONNECTION_ENDED_BY_POINT_OF_ORIGIN);continue
        }
        let mut delta=Compound::from([(MODE.into(),Tag::Byte(1))]);
        let mut sound=None;
        let mut fire=false;
        let mut feedback=source::SYMBOL_ENCODED;
        let mut arguments=Vec::new();
        if action==Edge::Open{
            if is_open(&data){feedback=source::CHEVRON_ALREADY_OPENED;}
            else if address.contains(&physical){feedback=source::SYMBOL_IN_ADDRESS;}
            else{delta.insert(OPEN.into(),Tag::Byte(1));sound=p.open;feedback=source::CHEVRON_OPENED;}
        }else if action==Edge::Close && !is_open(&data){feedback=source::CHEVRON_ALREADY_CLOSED;}
        else{
            delta.insert(OPEN.into(),Tag::Byte(0));
            let mapped=if (0..p.count).contains(&physical){match data.get(&"symbol_map".into()){
                Some(Tag::IntArray(map))=>map.get(physical as usize).copied(),_=>Some(physical)
            }}else{None};
            let result=encode(p,&mut address,&mut encoded,physical,mapped,action);
            (feedback,sound,fire)=result;
            if [source::SYMBOL_ENCODED,source::SYMBOL_IN_ADDRESS,source::SYMBOL_OUT_OF_BOUNDS].contains(&feedback){
                arguments.push(mod_api::Text::literal(mapped.unwrap_or(physical).to_string()));
            }else if feedback==source::INCOMPLETE_ADDRESS{
                arguments.push(crate::pda::feedback::incomplete(address.len()));
            }else if feedback==source::INVALID_ADDRESS{
                arguments.push(crate::pda::feedback::overflow(address.last()==Some(&i32::from(crate::address::POINT_OF_ORIGIN))));
            }
            let discard=fire || feedback==source::INCOMPLETE_ADDRESS || feedback==source::INVALID_ADDRESS;
            let stored=if discard{vec![]}else{address.clone()};
            delta.insert(ADDRESS.into(),Tag::IntArray(stored.clone()));
            delta.insert(ENCODED.into(),Tag::IntArray(if discard{vec![]}else{encoded}));
            if super::family_portal::has_buffer(p.base){
                delta.insert("symbol_buffer".into(),Tag::Int(stored.len() as i32));
                let mut buffer=if discard{vec![]}else{items(&data,"address_buffer")};
                if !discard && let Some(value)=mapped && !buffer.contains(&value) {buffer.push(value);}
                delta.insert("address_buffer".into(),Tag::IntArray(buffer));
            }
        }
        delta.insert(FEEDBACK.into(),Tag::Int(feedback));
        if be.merge_data(host,delta).is_err(){continue}
        crate::pda::feedback::remember(level.dimension_id(),s.base,feedback,arguments);
        if let Some(id)=sound{
            let id=if Some(id)==p.lock {super::family_portal::lock_sound(p.base,&data).unwrap_or(id)}else{id};
            let film=super::family_portal::milky_body(&data);
            let group=match action{Edge::Open=>2,Edge::Encode=>3,_=>0};
            let id=film.and_then(|b|b.film.cues[group].get(chevron)).copied().unwrap_or(id);
            let at=facing(&cell).and_then(|frame|super::portal_center(host,level,s.base,frame));
            if let Some(at)=at{let _=level.play_sound(host,id,at,SoundSource::Blocks,crate::milky_way_generated::CHEVRON_VOLUME,1.);}
        }
        if fire{owner.manual_engage(host,level,s.base,&address);}
        owner.refresh_keypads(host,level.dimension_id());
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    fn profile(id:&str)->&'static Profile{source::PROFILES.iter().find(|p|p.base==id).unwrap()}
    #[test]
    fn only_original_rotating_entities_handle_strength_and_direction(){
        assert_eq!(source::PROFILES.len(),3);
        let mw=profile(super::super::BASE);
        assert_eq!((mw.symbol)(0),0);
        assert_eq!((mw.symbol)(2),1);
        assert_eq!((mw.symbol)(155),0);
        let universe=profile("sgjourney:universe_stargate");
        assert_eq!((universe.symbol)(0),-1);
        assert_eq!((universe.symbol)(9),0);
        assert_eq!((universe.symbol)(15),1);
        assert_eq!(universe.step,2);
        assert_eq!(mw.step,1);
        assert_eq!((0..=15).map(source::direction).collect::<Vec<_>>(),[0,-1,-1,-1,-1,-1,-1,-1,1,1,1,1,1,1,1,0]);
    }
    #[test]
    fn opening_requires_all_distinct_symbols_and_endpoint_and_keeps_physical_glyphs(){
        let profile=profile(super::super::BASE);let mut address=vec![];let mut glyphs=vec![];
        for i in 1..7{
            assert_eq!(encode(profile,&mut address,&mut glyphs,i+6,Some(i),Edge::Close),(source::SYMBOL_ENCODED,profile.lock,false));
        }
        assert_eq!(encode(profile,&mut address,&mut glyphs,7,Some(1),Edge::Close),(source::SYMBOL_IN_ADDRESS,profile.close,false));
        assert_eq!(encode(profile,&mut address,&mut glyphs,-1,None,Edge::Encode),(source::SYMBOL_OUT_OF_BOUNDS,None,false));
        assert_eq!(encode(profile,&mut address,&mut glyphs,0,Some(0),Edge::Close),(source::SYMBOL_ENCODED,profile.lock,true));
        assert_eq!(glyphs,vec![7,8,9,10,11,12,0]);
        assert_eq!(encode(profile,&mut vec![],&mut vec![],0,Some(0),Edge::Encode).0,source::INCOMPLETE_ADDRESS);
    }
    #[test]
    fn maximum_across_parts_preserves_rising_and_falling_edges(){
        let mut s=SignalSet::default();
        assert_eq!(s.update("base".into(),15),(0,15));
        assert_eq!(s.update("side".into(),7),(15,15));
        assert_eq!(s.update("base".into(),0),(15,7));
        assert_eq!(s.update("side".into(),0),(7,0));
        let mw=profile(super::super::BASE);
        assert_eq!(edge(mw,0,15,false,0,false),Edge::Nothing);
        assert_eq!(edge(mw,0,15,false,2,false),Edge::Open);
        assert_eq!(edge(mw,15,15,false,2,false),Edge::Nothing);
        assert_eq!(edge(mw,15,7,false,2,false),Edge::Nothing);
        assert_eq!(edge(mw,15,0,false,2,false),Edge::Close);
        assert_eq!(edge(mw,0,15,true,0,true),Edge::Disconnect);
        let classic=profile("sgjourney:classic_stargate");
        assert_eq!(edge(classic,0,15,false,2,false),Edge::Encode);
        assert_eq!(edge(classic,15,0,false,2,false),Edge::Nothing);
        assert_eq!(edge(classic,0,15,true,2,false),Edge::Disconnect);
        assert_eq!(lights(3,true),0b1111);
    }
}
