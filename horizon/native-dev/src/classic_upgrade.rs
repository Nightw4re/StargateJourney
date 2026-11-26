//! Classic upgrade crystal. The ordered edit and refusal rules come from ClassicStargateBlock.
use std::collections::{BTreeMap, BTreeSet};
use mod_api::{BlockState, ClientHost, Compound, GameMode, Hand, HostBlockStates, HostSide, HostTransaction,
    Identifier, InteractionResult, ItemPart, ItemPlace, ItemStack, LevelRef, Registrar, ServerHost, Tag, Text};

use crate::dhd::Connections;
use crate::gate_registry::GateRegistry;
use super::{Facing, Pos};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Step { ClearClassic, PlaceRings, PlaceBase }
include!("classic_upgrade_generated.rs");
#[path="classic_kit.rs"] mod kit;

pub(super) type Slots = &'static [(&'static str, i32, i32)];
pub(super) struct Layout {pub(super) ring: &'static str, pub(super) parts: Slots, pub(super) fields: &'static [&'static str]}

fn layout(id:&str) -> Option<Layout> {
    if id == super::BASE {
        Some(Layout { ring:super::RING, parts:&super::PARTS[1..], fields:super::recovery::upgrade_fields() })
    } else { super::families::upgrade_layout(id) }
}

fn target(stack:&ItemStack)->Option<String>{
    match stack.components()?.as_nbt().get(&COMPONENT.into())? {
        Tag::String(value) => Some(value.to_string_lossy()), _ => None
    }
}

fn transferred(old:&Compound,source:&[&str],destination:&[&str])->Compound {
    let mut data:Compound = source.iter().filter(|key|destination.contains(key))
        .filter_map(|&key|Some((key.into(),old.get(&key.into())?.clone()))).collect();
    data.insert(UPGRADED.into(),Tag::Byte(1));
    data
}

pub(crate) fn creative_stack(host: &dyn mod_api::Host, id: &str) -> Option<ItemStack> {
    if !CREATIVE_TARGETS.contains(&id) { return None; }
    let mut stack = ItemStack::new(host.item_key(&Identifier::parse(CRYSTAL).ok()?)?,1)?;
    stack.apply_components(&Compound::from([(COMPONENT.into(),Tag::String(id.into()))])).ok()?;
    Some(stack)
}

pub(super) fn register(registrar:&mut dyn Registrar, connections:Connections, registry:GateRegistry) {
    kit::register(registrar, registry.clone());
    let key=registrar.item_key(CRYSTAL);
    registrar.item_part(key,Crystal{connections,registry});
}

struct Crystal {connections:Connections, registry:GateRegistry}

#[derive(Clone)]
struct Snapshot<S> { state:S, tag:Option<Compound> }

trait World {
    type State: Copy + Eq;
    fn snapshot(&self, at:Pos)->Option<Snapshot<Self::State>>;
    fn state(&self, at:Pos)->Option<Self::State>;
    fn set(&mut self, at:Pos, state:Self::State)->bool;
    fn patch(&mut self, at:Pos, tag:&Compound, replace:bool)->bool;
}

struct Native<'a> {host:&'a mut dyn ServerHost,level:LevelRef}
impl World for Native<'_> {
    type State=BlockState;
    fn snapshot(&self, at:Pos)->Option<Snapshot<BlockState>> {
        let state=self.level.block_state(self.host,at)?;
        let tag=if self.host.block_states().has_block_entity(state)? {
            Some(self.host.block_entity(self.level,at)?.data(self.host)?)
        } else {None};
        Some(Snapshot{state,tag})
    }
    fn state(&self, at:Pos)->Option<BlockState>{self.level.block_state(self.host,at)}
    fn set(&mut self, at:Pos, state:BlockState)->bool {
        matches!(self.level.set_block(self.host,at,state,super::flags()),Ok(true))
    }
    fn patch(&mut self, at:Pos, tag:&Compound, replace:bool)->bool {
        let Some(entity)=self.host.block_entity(self.level,at)else{return false};
        let outcome=if replace {entity.replace_data(self.host,tag.clone())} else {entity.merge_data(self.host,tag.clone())};
        if outcome.is_err(){return false}
        entity.data(self.host).is_some_and(|data| tag.iter().all(|(k,v)|
            matches!(k.to_string_lossy().as_str(),"id"|"x"|"y"|"z") || data.get(k)==Some(v)))
    }
}

struct Edit<S> { base:Pos, clear:Vec<Pos>, rings:Vec<(Pos,S)>, new_base:S, air:S, saved:Compound }
struct Rollback<S> { before:BTreeMap<Pos,Snapshot<S>>, last:BTreeMap<Pos,S>, touched:Vec<Pos> }
impl<S:Copy+Eq> Rollback<S> {
    fn restore(&self,w:&mut impl World<State=S>)->bool {
        let mut visited=BTreeSet::new();
        let mut restored=true;
        for &at in self.touched.iter().rev() {
            if !visited.insert(at){continue}
            let before=&self.before[&at];
            // A callback can replace a cell before control returns. Never overwrite an unrelated replacement.
            if w.state(at)!=self.last.get(&at).copied(){restored=false;continue}
            if w.state(at)!=Some(before.state){w.set(at,before.state);}
            if w.state(at)!=Some(before.state){restored=false;continue}
            if let Some(tag)=&before.tag{restored &= w.patch(at,tag,true);}
        }
        restored
    }
}
impl<S:Copy+Eq> Edit<S> {
    fn execute(&self,w:&mut impl World<State=S>)->Option<Rollback<S>> {
        let mut writes=Vec::new();
        for step in upgrade_steps(){
            match step {
                Step::ClearClassic=>writes.extend(self.clear.iter().map(|&pos|(pos,self.air))),
                Step::PlaceRings=>writes.extend_from_slice(&self.rings),
                Step::PlaceBase=>writes.push((self.base,self.new_base)),
            }
        }
        self.execute_writes(w, writes)
    }
    fn execute_writes(&self,w:&mut impl World<State=S>,writes:Vec<(Pos,S)>)->Option<Rollback<S>> {
        let mut before=BTreeMap::new();
        for &(at,_) in &writes {
            if let std::collections::btree_map::Entry::Vacant(cell)=before.entry(at) {
                cell.insert(w.snapshot(at)?);
            }
        }
        let last=before.iter().map(|(&at,s)|(at,s.state)).collect();
        let mut undo=Rollback{before,last,touched:Vec::new()};
        let success=writes.into_iter().all(|(at,next)|{
            let previous=undo.last[&at];
            if w.state(at)!=Some(previous){return false}
            if previous==next{return true}
            let accepted=w.set(at,next);
            if w.state(at)!=Some(next){return false}
            undo.touched.push(at);
            undo.last.insert(at,next);
            accepted
        }) && undo.last.iter().all(|(&at,&expected)|w.state(at)==Some(expected))
          && w.patch(self.base,&self.saved,false);
        if success{return Some(undo)}
        if !undo.restore(w){eprintln!("Stargate Journey: another world change interrupted the Classic upgrade rollback");}
        None
    }
}

#[mod_api::horizon_part]
impl ItemPart for Crystal {
    fn tooltip(&self,_:&dyn ClientHost,e:&mut mod_api::TooltipEvent<'_>){
        if let Some(id)=target(e.stack){
            let mut line=Text::translate(TYPE_HINT,vec![]);
            line.children.push(Text::literal(format!(": {id}")));
            e.lines.push((line,0xff55ff55));
        }
        let mut description=Text::translate(DESCRIPTION,vec![]);
        description.style.italic=Some(true);
        e.lines.push((description,0xffaaaaaa));
    }

    fn use_on(&self,side:HostSide<'_>,e:&mut mod_api::UseOnEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(host)=side else{return None};
        let player=host.player(e.player)?;
        let level=player.level(host)?;
        let base=super::power::base_at_port(host,level,e.pos)?;
        let current=host.block_state_string(level.block_state(host,base)?)?;
        if current.split('[').next()!=Some(CLASSIC){return None}
        let hand=ItemPlace::PlayerSlot{player:e.player,slot:if e.hand==Hand::Off{-106}else{player.selected_slot(host)? as i32}};
        let held=hand.resource(host)?;
        let held_stack=held.to_stack(1)?;
        if held_stack.item().id(host)!=CRYSTAL { return Some(InteractionResult::Fail) }
        let requested=target(&held_stack);
        let next=requested.as_deref().and_then(layout);
        let connected=self.connections.contains(level.dimension_id(),base)||super::property(&current,"connected")==Some("true");
        if let Some(message)=refusal(crate::dhd::gate_policy::upgrade(),next.is_some(),connected){
            let _=player.action_bar(host,Text::translate(message,vec![]));
            return Some(InteractionResult::SuccessServer)
        }
        let direction=Facing::from_state(&current)?;
        let next=next?;
        let id=requested?;
        let old=layout(CLASSIC)?;
        let data=host.block_entity(level,base)?.data(host)?;
        let saved=transferred(&data,old.fields,next.fields);
        let mut rings=Vec::with_capacity(next.parts.len());
        for &(part,x,y) in next.parts {
            let at=direction.at(base,x,y);
            let state=level.block_state(host,at)?;
            let name=host.block_state_string(state)?;
            let name=name.split('[').next()?;
            if !can_replace(false,host.block_states().replaceable(state)?,super::families::is_gate_block(name)){
                let _=player.action_bar(host,Text::translate(NO_SPACE,vec![]));
                return Some(InteractionResult::SuccessServer)
            }
            let target=if id==super::BASE{super::companion_state(host,direction,part,false)?}else{
                host.block_state_id(&format!("{}[facing={},orientation={},stargate_part={part},waterlogged=false]",
                                             next.ring,direction.name(),direction.orientation()))?
            };
            rings.push((at,target));
        }
        let properties=format!("facing={},orientation={},assembled=true,connected=false",direction.name(),direction.orientation());
        let mut new_base=host.block_state_id(&format!("{id}[{properties}]"))?;
        if super::property(&host.block_state_string(new_base)?,"skin").is_some() {
            let variant=super::variants::selected(&saved);
            let skin=super::family_portal::skin(&id,&variant);
            new_base=host.block_state_id(&format!("{id}[{properties},skin={skin}]"))?;
        }
        let clear=std::iter::once(base).chain(old.parts.iter().map(|&(_,x,y)|direction.at(base,x,y))).collect();
        let edit=Edit{base,clear,rings,new_base,air:host.block_state_id("minecraft:air")?,saved};
        let creative=player.game_mode(host)?==GameMode::Creative;
        let undo=edit.execute(&mut Native{host,level});
        let accepted=undo.is_some() && (!consumes(creative) || host.transaction(|h,tx|{
            (hand.extract(h,tx,&held,1)==1).then_some(()).ok_or(())
        }).is_ok());
        if !accepted && let Some(undo)=undo && !undo.restore(&mut Native{host,level}) {
            eprintln!("Stargate Journey: unable to restore interrupted gate upgrade");
        }
        // Both a restored and a replaced gate must be discoverable after block-change callbacks.
        self.registry.observe_family(host,level,base);
        Some(if accepted {InteractionResult::SuccessServer}else{InteractionResult::Fail})
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    type Cell=Snapshot<u8>;
    const BASE_CELL:Pos=[0,0,0];
    const SHARED:Pos=[1,0,0];
    const NEW:Pos=[2,0,0];
    fn tag(key:&str,value:i32)->Compound{Compound::from([(key.into(),Tag::Int(value))])}

    struct Fake{cells:BTreeMap<Pos,Cell>,writes:Vec<(Pos,u8)>,fail_new_once:bool}
    impl World for Fake{
        type State=u8;
        fn snapshot(&self,at:Pos)->Option<Cell>{self.cells.get(&at).cloned()}
        fn state(&self,at:Pos)->Option<u8>{self.cells.get(&at).map(|c|c.state)}
        fn set(&mut self,at:Pos,state:u8)->bool{
            if at==NEW && self.fail_new_once {self.fail_new_once=false;return false}
            self.writes.push((at,state));
            self.cells.insert(at,Cell{state,tag: (state==1||state==5).then(Compound::new)});
            true
        }
        fn patch(&mut self,at:Pos,tag:&Compound,replace:bool)->bool{
            let Some(data)=self.cells.get_mut(&at).and_then(|c|c.tag.as_mut())else{return false};
            if replace{*data=tag.clone()}else{data.extend(tag.clone())}
            true
        }
    }
    fn world()->Fake{
        Fake{cells:BTreeMap::from([(BASE_CELL,Cell{state:1,tag:Some(tag("energy",512))}),
            (SHARED,Cell{state:2,tag:None}),(NEW,Cell{state:0,tag:None})]),writes:vec![],fail_new_once:false}
    }
    fn edit()->Edit<u8>{Edit{base:BASE_CELL,clear:vec![BASE_CELL,SHARED],rings:vec![(SHARED,4),(NEW,4)],
        new_base:5,air:0,saved:tag("energy",512)}}

    #[test]fn failures_preserve_all_original_cells_and_saved_base(){
        let mut w=world();w.fail_new_once=true;
        assert!(edit().execute(&mut w).is_none());
        assert_eq!(w.cells[&BASE_CELL].tag,Some(tag("energy",512)));
        assert_eq!([BASE_CELL,SHARED,NEW].map(|at|w.state(at)),[Some(1),Some(2),Some(0)]);
    }
    #[test]fn ring_before_base_and_failed_payment_can_restore_even_same_position(){
        let mut w=world();let undo=edit().execute(&mut w).unwrap();
        assert_eq!(w.writes,vec![(BASE_CELL,0),(SHARED,0),(SHARED,4),(NEW,4),(BASE_CELL,5)]);
        assert_eq!(w.cells[&BASE_CELL].tag,Some(tag("energy",512)));
        w.patch(BASE_CELL,&tag("upgraded",1),false);
        assert!(undo.restore(&mut w));
        assert_eq!(w.cells[&BASE_CELL].tag,Some(tag("energy",512)));
    }
    #[test]fn only_serialized_fields_are_migrated_and_original_refusals_have_priority(){
        let mut old=tag("energy",200);old.extend(tag("connection",3));
        let data=transferred(&old,&["energy","rotation","connection"],&["energy","rotation"]);
        assert_eq!(data.get(&"energy".into()),Some(&Tag::Int(200)));
        assert_eq!(data.get(&UPGRADED.into()),Some(&Tag::Byte(1)));
        assert!(!data.contains_key(&"connection".into()));
        assert_eq!(refusal(false,false,true),Some("block.sgjourney.stargate.classic.upgrading_disabled"));
        assert_eq!(refusal(true,false,true),Some("block.sgjourney.stargate.classic.invalid_upgrade"));
        assert_eq!(refusal(true,true,true),Some("block.sgjourney.stargate.classic.connected_during_upgrade"));
        assert_eq!(refusal(true,true,false),None);
        assert!(!can_replace(false,false,false));
        assert!(can_replace(false,false,true));
    }
}
