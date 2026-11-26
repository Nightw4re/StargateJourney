//! Source-defined gate family footprints. Reuse the same checked write/rollback as the Milky Way.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{LazyLock,Mutex,OnceLock};
use mod_api::{self, BlockChangedEvent, BlockState, EntityPlaceEvent, Flow, GameMode,
    LevelHost, LevelRef, PlayerDestroyedBlockEvent, Registrar, ServerHost};
use super::{gate_assembly, facing, flags, property, replaceable, Facing, PlacementWorld, Pos};

struct Family {
    base: &'static str,
    ring: &'static str,
    parts: &'static [(&'static str, i32, i32)],
    fields: &'static [&'static str],
}
mod original { include!("gate_layouts_generated.rs"); }
use original::FAMILIES;
pub(super) use original::{BASE_FLUID,RING_FLUID,WET_REPLACEMENT,DRY_REPLACEMENT};

#[derive(Clone,Copy,Eq,Ord,PartialEq,PartialOrd)]
struct FamilyId(usize);

impl FamilyId {
    fn spec(self) -> &'static Family { &FAMILIES[self.0] }
    fn from_base(id: &str) -> Option<Self> { FAMILIES.iter().position(|family|family.base==id).map(Self) }
    fn from_ring(id: &str) -> Option<Self> { FAMILIES.iter().position(|family|family.ring==id).map(Self) }
}
type Key = (String, Pos, Facing, FamilyId);
static ITEMS:OnceLock<BTreeMap<&'static str,mod_api::ItemKey>> = OnceLock::new();
struct Harvest { location:Pos, saved:Option<mod_api::Compound> }
static HARVEST:LazyLock<Mutex<BTreeMap<(String,Pos,FamilyId),Harvest>>> = LazyLock::new(Default::default);
static PLACES: LazyLock<Mutex<BTreeSet<Key>>> = LazyLock::new(Default::default);
static CLEANUP: LazyLock<Mutex<BTreeMap<Key,bool>>> = LazyLock::new(Default::default);

pub(crate) fn clear() {
    PLACES.lock().unwrap().clear();
    CLEANUP.lock().unwrap().clear();
}

pub(crate) fn register(registrar:&mut dyn Registrar) {
    let mut items=BTreeMap::new();
    let water=registrar.fluid_key(BASE_FLUID);
    for family in FAMILIES {
        items.insert(family.base,registrar.item_key(family.base));
        let block=registrar.block_key(family.base);
        registrar.block_part(block, super::Base(water));
    }
    let _=ITEMS.set(items);
}

pub(super) fn upgrade_layout(id:&str)->Option<super::upgrade::Layout>{
    let family=FamilyId::from_base(id)?.spec();
    Some(super::upgrade::Layout{ring:family.ring,parts:family.parts,fields:family.fields})
}

pub(super) fn is_gate_block(id:&str)->bool{
    matches!(id,super::BASE|super::RING)||FamilyId::from_base(id).is_some()||FamilyId::from_ring(id).is_some()
}

fn plan(host:&dyn ServerHost, level:LevelRef, base:Pos, family:FamilyId, f:Facing)->Option<Vec<(Pos,BlockState,BlockState)>> {
    let spec=family.spec();
    let ring=spec.ring;
    spec.parts.iter().map(|&(part,x,y)|{
        let pos=f.at(base,x,y);
        let before=replaceable(host,level,pos)?;
        let wet=level.fluid_state(host,pos)?.fluid.id(host)==original::RING_FLUID;
        let new=host.block_state_id(&format!("{ring}[facing={},orientation={},stargate_part={part},waterlogged={wet}]",f.name(),f.orientation()))?;
        Some((pos,before,new))
    }).collect()
}

pub(crate) fn preflight(host:&mut dyn ServerHost,event:&mut EntityPlaceEvent)->Flow {
    let Some(state)=host.block_state_string(event.state) else {return Flow::Continue};
    let Some(family)=state.split('[').next().and_then(FamilyId::from_base) else{return Flow::Continue};
    let pos=[event.pos.x,event.pos.y,event.pos.z];
    let level=match event.placer {Some(e)=>e.level(host),None=>host.level(host.dimension())};
    let (Some(level),Some(f))=(level,facing(&state)) else {return Flow::Cancel};
    if !level.in_place(host)||plan(host,level,pos,family,f).is_none(){
        if let Some(player)=event.placer.and_then(|e|e.uuid(host)).and_then(|uuid|host.player(uuid)){
            let _=player.tell(host,mod_api::Text::translate(crate::milky_way_generated::GATE_NO_SPACE,vec![]));
        }
        return Flow::Cancel
    }
    PLACES.lock().unwrap().insert((level.dimension_id().into(),pos,f,family));
    Flow::Continue
}

pub(super) fn part_offset(base:&str,part:&str)->Option<(i32,i32)>{
    let part=super::iris::unshielded(part);
    FamilyId::from_base(base)?.spec().parts.iter().find(|&&(id,_,_)|id==part).map(|&(_,x,y)|(x,y))
}
fn owner(state:&str,pos:Pos)->Option<(Pos,Facing,FamilyId)>{
    let f=facing(state)?;
    let id=state.split('[').next()?;
    if let Some(family)=FamilyId::from_base(id) {
        return (property(state,"assembled")==Some("true")).then_some((pos,f,family));
    }
    let family=FamilyId::from_ring(id)?;
    let part=super::iris::unshielded(property(state,"stargate_part")?);
    let &(_,x,y)=family.spec().parts.iter().find(|&&(name,_,_)|name==part)?;
    Some((f.at(pos,-x,-y),f,family))
}

pub(crate) fn mining_base(state: &str) -> bool {
    let id = state.split('[').next().unwrap_or(state);
    id == super::BASE || FamilyId::from_base(id).is_some()
}

/// AbstractStargateRingBlock resolves its block entity at the inverse part offset.
pub(crate) fn mining_owner(state: &str, pos: Pos) -> Option<Pos> {
    if mining_base(state) {
        return Some(pos);
    }
    if state.split('[').next()? == super::RING {
        let name = super::iris::unshielded(property(state, "stargate_part")?);
        let &(_, x, y) = super::PARTS.iter().find(|&&(p, _, _)| p == name)?;
        return Some(facing(state)?.at(pos, -x, -y));
    }
    owner(state, pos).map(|(base, _, _)| base)
}

pub(crate) fn footprint_chunks(host:&dyn ServerHost,level:LevelRef,base:Pos)->Option<BTreeSet<[i32;2]>>{
    let state=host.block_state_string(level.block_state(host,base)?)?;
    let id=state.split('[').next()?;
    let f=facing(&state)?;
    let parts=if id==super::BASE {super::PARTS} else {FamilyId::from_base(id)?.spec().parts};
    let chunks=parts.iter().map(|&(_,x,y)| {
        let [x,_,z]=f.at(base,x,y);
        [x.div_euclid(16),z.div_euclid(16)]
    });
    Some(chunks.collect())
}

pub(super) fn energy_base(state: &str, pos: Pos) -> Option<Pos> {
    owner(state, pos).map(|(base, _, _)| base)
}

/// Validate the complete original family footprint. Unloaded cells keep a saved entry alive.
pub(crate) fn integrity(host: &dyn ServerHost, level: LevelRef, base: Pos, block: &str) -> Option<bool> {
    if block == super::BASE {
        let state=host.block_state_string(level.block_state(host,base)?)?;
        return if state.split('[').next()==Some(block) { super::integrity(host,level,base) } else { Some(false) };
    }
    let family = FamilyId::from_base(block)?;
    let state = host.block_state_string(level.block_state(host, base)?)?;
    let Some((owner_pos, f, id)) = owner(&state, base) else { return Some(false) };
    if owner_pos != base || family != id || state.split('[').next() != Some(block) { return Some(false); }
    let mut loaded = true;
    for &(name,x,y) in family.spec().parts {
        let pos = f.at(base,x,y);
        let Some(state) = level.block_state(host,pos).and_then(|s| host.block_state_string(s)) else { loaded=false; continue };
        if owner(&state,pos) != Some((base,f,family)) || property(&state,"stargate_part").map(super::iris::unshielded) != Some(name) { return Some(false); }
    }
    loaded.then_some(true)
}

pub(crate) fn changed(level:&dyn LevelHost,event:&BlockChangedEvent,registry:&crate::gate_registry::GateRegistry){
    if event.old==event.new || !level.state_block(event.old).is_some_and(|id| FAMILIES.iter().any(|f|f.base==id||f.ring==id)){return}
    let pos=[event.pos.x,event.pos.y,event.pos.z];
    let Some((base,f,family))=level.state_string(event.old).and_then(|s|owner(&s,pos)) else {return};
    if level.state_string(event.new).and_then(|s|owner(&s,pos))==Some((base,f,family)){return}
    super::manual::forget(event.dimension.key().id(),base);
    registry.forget(event.dimension.key().id(),base);
    CLEANUP.lock().unwrap().entry((event.dimension.key().id().into(),base,f,family)).or_insert(false);
}

pub(crate) fn harvested(host:&mut dyn ServerHost,event:&mut PlayerDestroyedBlockEvent) {
    let Some(state)=host.block_state_string(event.state) else {return};
    if state.split('[').next().and_then(FamilyId::from_ring).is_none(){return}
    let Some(player)=host.players().acting_player() else {return};
    if !matches!(player.game_mode(host),Some(GameMode::Survival|GameMode::Adventure)){return}
    let Some(level)=player.level(host) else {return};
    let Some((base,f,family))=owner(&state,event.pos) else {return};
    if level.block_state(host,base).and_then(|s|host.block_state_string(s)).and_then(|s|owner(&s,base))!=Some((base,f,family)){return}
    // The companion has an empty loot table. Harvest the owner's single block only.
    let key=(level.dimension_id().to_string(),base,family);
    let saved=host.block_entity(level,base).and_then(|e|e.data(host));
    HARVEST.lock().unwrap().insert(key.clone(),Harvest{location:event.pos,saved});
    if !matches!(level.destroy_block(host,base,true,None,false),Ok(Some(_))){
        CLEANUP.lock().unwrap().insert((level.dimension_id().into(),base,f,family),true);
    }
    HARVEST.lock().unwrap().remove(&key);
}

pub(crate) fn drops(level:&dyn LevelHost,event:&mut mod_api::BlockDropsEvent<'_>){
    let Some(family)=level.state_block(event.state).and_then(FamilyId::from_base) else{return};
    let spec=family.spec();
    let Some(item)=ITEMS.get().and_then(|items|items.get(spec.base)) else{return};
    let pos=[event.pos.x,event.pos.y,event.pos.z];
    let key=(event.dimension.key().id().to_string(),pos,family);
    let harvest=HARVEST.lock().unwrap().remove(&key);
    let location=harvest.as_ref().map_or(pos,|h|h.location);
    let saved=harvest.and_then(|h|h.saved).or_else(||event.block_entity.and_then(|e|level.block_entity_data(e)));
    let component=saved.as_ref().and_then(|tag|saved_component(spec,tag));
    for dropped in event.drops.iter_mut().filter(|drop|drop.stack.item()==*item){
        if let Some(data)=&component { let _=dropped.stack.apply_components(data); }
        dropped.position=location.map(|v|f64::from(v)+0.5);
        dropped.age=i32::from(i16::MIN);
    }
}


fn saved_component(spec:&Family, saved:&mod_api::Compound) -> Option<mod_api::Compound> {
        let mut data=mod_api::Compound::new();
        for &name in spec.fields {
            if let Some(value)=saved.get(&name.into()){data.insert(name.into(),value.clone());}
        }
        if data.is_empty(){return None}
        data.insert("id".into(),mod_api::Tag::String(spec.base.into()));
        Some(mod_api::Compound::from([("minecraft:block_entity_data".into(),mod_api::Tag::Compound(data))]))
}

fn remove(host:&mut dyn ServerHost,level:LevelRef,base:Pos,f:Facing,family:FamilyId,keep:bool)->bool {
    let Some(current)=level.block_state(host,base) else {return false};
    let Some(air)=host.block_state_id(original::DRY_REPLACEMENT)else{return false};
    let mut remaining=Vec::new();
    for &(part,x,y) in family.spec().parts {
        let pos=f.at(base,x,y);
        if !level.is_loaded(host,pos){return false}
        let Some(text)=level.block_state(host,pos).and_then(|s|host.block_state_string(s))else{return false};
        if owner(&text,pos)==Some((base,f,family)) && property(&text,"stargate_part").map(super::iris::unshielded)==Some(part){
            remaining.push((pos,property(&text,"waterlogged")==Some("true")));
        }
    }
    let assembled=host.block_state_string(current).and_then(|s|owner(&s,base))==Some((base,f,family));
    if assembled && remaining.len()==family.spec().parts.len(){return true}
    if assembled {
        let replacement=if keep{super::base_flag(host,current,"connected",false).and_then(|s|super::base_flag(host,s,"assembled",false))}else{Some(air)};
        let Some(replacement)=replacement else{return false};
        if !matches!(level.set_block(host,base,replacement,flags()),Ok(true)){return false}
    }
    for (pos,wet) in remaining{
        let replacement=if wet{host.block_state_id(original::WET_REPLACEMENT)}else{Some(air)};
        let Some(replacement)=replacement else{return false};
        if !matches!(level.set_block(host,pos,replacement,flags()),Ok(true)){return false}
    }
    true
}

pub(crate) fn tick(host:&mut dyn ServerHost,level:LevelRef,registry:&crate::gate_registry::GateRegistry){
    if !level.in_place(host){return}
    let dim=level.dimension_id();
    let placements:Vec<_>=PLACES.lock().unwrap().extract_if(..,|k|k.0==dim).collect();
    for (_,base,f,family) in placements{
        let Some(before)=level.block_state(host,base)else{continue};
        let Some(state)=host.block_state_string(before)else{continue};
        if state.split('[').next()!=Some(family.spec().base)||facing(&state)!=Some(f)||property(&state,"assembled")!=Some("false"){continue}
        if let (Some(parts),Some(after))=(plan(host,level,base,family,f),super::base_flag(host,before,"assembled",true)){
            if gate_assembly::apply(&mut PlacementWorld{host,level},parts,(base,before,after)).is_some() {
                registry.observe_family(host,level,base);
            }
        }
    }
    let cleanups:Vec<_>=CLEANUP.lock().unwrap().extract_if(..,|k,_|k.0==dim).collect();
    for (key,keep) in cleanups{
        if !remove(host,level,key.1,key.2,key.3,keep){
            CLEANUP.lock().unwrap().entry(key).and_modify(|v|*v|=keep).or_insert(keep);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn engraved_selection_survives_harvest_without_runtime_session_coordinates() {
        use mod_api::{Compound,Tag};
        let classic=FamilyId::from_base("sgjourney:classic_stargate").unwrap().spec();
        let original=Compound::from([("symbols".into(),Tag::String("sgjourney:custom".into())),
            ("x".into(),Tag::Int(42)),("sgjourney:menu_token".into(),Tag::Int(9))]);
        let patch=saved_component(classic,&original).unwrap();
        let Some(Tag::Compound(data))=patch.get(&"minecraft:block_entity_data".into()) else{panic!("missing saved gate component")};
        assert_eq!(data.get(&"symbols".into()),original.get(&"symbols".into()));
        assert_eq!(data.len(),2);
        assert_eq!(data.get(&"id".into()),Some(&Tag::String(classic.base.into())));
    }

    #[test]
    fn all_original_gate_parts_resolve_to_their_own_family() {
        for (idx,spec) in FAMILIES.iter().enumerate(){
            let family=FamilyId(idx);
            let ring=spec.ring;
            for yaw in [0.,90.,180.,270.] {
                for pitch in [-90.,0.,90.] {
                    let f=Facing::placement(yaw,pitch);
                    let base=[-2,69,18];
                    for &(name,x,y) in spec.parts {
                        let state=format!("{ring}[facing={},orientation={},stargate_part={name},waterlogged=false]",f.name(),f.orientation());
                        assert!(owner(&state,f.at(base,x,y))==Some((base,f,family)));
                    }
                }
            }
            assert_eq!(spec.parts.len(), if spec.base=="sgjourney:tollan_stargate" {21} else {23});
        }
    }
}
