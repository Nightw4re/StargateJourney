//! The PDA inspects existing records; it does not pair devices or modify their inventories.
use crate::{address::Address,dhd::Dialling,milky_way::{self,Pos},ring_route};
use mod_api::{Direction,HostSide,ItemPart,ItemInteractMobEvent,InteractionResult,LevelRef,UseOnEvent,UseItemEvent,
              Compound,Registrar,ServerHost,Tag,Text,PlayerRef,EntityRef,ENERGY};
use mod_api::text::{TextClick,TextHover};
use std::{collections::BTreeMap,sync::Arc};
struct Row {kind:&'static str,key:&'static str,color:&'static str}
#[derive(Clone,Copy)] pub(crate) enum ResetValue { Int(i32),Byte(i8),Clear }
include!("pda_generated.rs");
#[path="recent_gate_feedback.rs"] pub(crate) mod feedback;
#[path="energy_reading.rs"] mod reading;
pub(crate) use reading::{EnergyReading,READING};
enum Scan {GoauldTech, AncientTech}
#[path="pda_hosts.rs"] pub(crate) mod hosts;
struct Pda(Arc<Dialling>);
pub(crate) fn register(reg:&mut dyn Registrar,dialling:Arc<Dialling>){
    let key=reg.item_key(ITEM);reg.item_part(key,Pda(dialling));
}
fn tint(mut text:Text,color:&str)->Text{
    if !color.is_empty(){text.style.color=Some(color.to_owned());}text
}
fn translation(prefix:&str,id:&str)->Option<Text>{
    let (namespace,path)=id.split_once(':')?;
    Some(Text::translate(format!("{prefix}.{namespace}.{}",path.replace('/',".")),vec![]))
}
fn copy(text:String,key:&str,color:&str)->Text{
    let mut t=tint(Text::literal(text.clone()),color);
    t.style.click=Some(TextClick::CopyToClipboard(text));
    t.style.hover=Some(TextHover::Text(Box::new(Text::translate(key,vec![]))));
    t
}
fn coordinate([x,y,z]:Pos)->Text{tint(Text::literal(format!("[X: {x} Y: {y} Z: {z}]")),COORDINATE_COLOR)}
pub(crate) fn address(value:&Address)->Text{
    use crate::address::AddressKind::*;
    let color=match value.kind(){SevenChevron=>COLOR_7_CHEVRON,EightChevron=>COLOR_8_CHEVRON,NineChevron=>COLOR_9_CHEVRON,Invalid=>COLOR_INVALID};
    copy(value.to_string(),ADDRESS_COPY,color)
}
fn link(rows:&mut Values,yes:&'static str,no:&'static str,pos:Option<Pos>){
    if let Some(pos)=pos{rows.insert(yes,Some(coordinate(pos)));}else{rows.insert(no,None);}
}
type Values=BTreeMap<&'static str,Option<Text>>;
fn field(rows:&mut Values,key:&'static str,value:impl ToString){rows.insert(key,Some(Text::literal(value.to_string())));}
fn render(rows:&[Row],values:&Values)->Vec<Text>{
    rows.iter().filter_map(|row|{
        let value=values.get(row.kind)?;
        let mut label=tint(Text::translate(row.key,vec![]),row.color);
        if let Some(value)=value{label.children.extend([Text::literal(": "),value.clone()]);}
        Some(label)
    }).collect()
}
fn string(data:&Compound,k:&str)->Option<String>{
    match data.get(&k.into()){Some(Tag::String(s))=>Some(s.to_string_lossy()),_=>None}
}
fn int(data:&Compound,k:&str)->Option<i32>{
    match data.get(&k.into()){Some(Tag::Int(v))=>Some(*v),Some(Tag::Byte(v))=>Some(i32::from(*v)),Some(Tag::Short(v))=>Some(i32::from(*v)),_=>None}
}
fn named(rows:&mut Values,data:&Compound){
    for key in ["point_of_origin","symbols"]{if let Some(v)=string(data,key){field(rows,key,v);}}
}
fn generation(rows:&mut Values,data:&Compound,legacy_gate:bool){
    let generated=match int(data,GENERATION_STEP){Some(step)=>!WAITING.contains(&step),None=>!(legacy_gate && data.contains_key(&"add_to_network".into()))};
    field(rows,"add_to_network",generated);
}
fn list(numbers:impl IntoIterator<Item=i32>)->String{
    format!("[{}]",numbers.into_iter().map(|n|n.to_string()).collect::<Vec<_>>().join(", "))
}
fn signature(host:&mut dyn ServerHost,level:LevelRef,pos:Pos)->Option<i64>{
    // Iterate in Minecraft Direction.values() order. A block-side capability can differ from its other faces.
    for side in [Direction::Down,Direction::Up,Direction::North,Direction::South,Direction::West,Direction::East]{
        let Some(receiver)=level.capability(host,&ENERGY,pos,Some(side))else{continue};
        if let Some(base)=milky_way::power::base_at_port(host,level,pos){return milky_way::power::stored_at(host,level,base)}
        if let Some(r)=crate::ring_energy::at(host,level,pos){return r.stored(host)}
        if let Some(reader)=level.capability(host,&READING,pos,Some(side)) {
            return reader.true_amount(host);
        }
        return Some(i64::from(receiver.amount(host)));
    }
    None
}
impl Pda{
 fn gate(&self,host:&dyn ServerHost,level:LevelRef,pos:Pos,id:&str,data:&Compound)->Vec<Text>{
    let mut rows=Values::new();let mut result=Vec::new();
    if let Some((name,durability,texture))=milky_way::iris::pda(host,id,data){
        rows.insert("iris",Some(name));field(&mut rows,"iris_durability",durability);
        if let Some(v)=texture{field(&mut rows,"iris_texture",v);}
        result.extend(render(IRIS,&rows));
    }
    named(&mut rows,data);generation(&mut rows,data,true);
    rows.insert("recent_feedback",Some(feedback::read(level.dimension_id(),pos)));
    field(&mut rows,"times_opened",int(data,crate::milky_way_generated::GATE_TIMES_OPENED_TAG).unwrap_or(0));
    let link_pos=self.0.registry.linked_panel(host,level,pos);
    link(&mut rows,"dhd_connected","no_dhd_connected",link_pos);
    let delay=link_pos.map_or(0,|p|crate::dhd_crystals::effects(host,level,p,crate::milky_way_generated::DHD_LINK_DISTANCE).autoclose_ticks);
    let time=milky_way::iris::screen::time;
    field(&mut rows,"autoclose",time(i64::from(delay)));
    if let Some(now)=level.game_time(host){
        let [open,last]=self.0.connections.interface_times(level.dimension_id(),pos,now);
        field(&mut rows,"last_traveler_time",last);
        field(&mut rows,"open_time",milky_way::iris::screen::time_range(i64::from(open),crate::dhd::gate_policy::max_open_ticks()));
    }
    if let Some(id)=self.0.registry.address(level.dimension_id(),pos){
        let pref=self.0.registry.preference(&id);
        rows.insert("9_chevron_address",Some(address(&id)));
        field(&mut rows,"networks",list(pref.networks));field(&mut rows,"network_restrictions",pref.restricted);
    }
    let fallback=match data.get(&"address".into()){Some(Tag::IntArray(v))=>v.as_slice(),_=>&[]};
    if let Some(entered)=self.0.pda_address(level.dimension_id(),pos,fallback){
        rows.insert("encoded_address",Some(address(&entered)));
    }
    if int(data,"primary")==Some(1){rows.insert("is_primary",None);}
    if let Some(n)=milky_way::power::stored_at(host,level,pos){field(&mut rows,"energy",crate::energy::format_energy(n));}
    result.extend(render(GATE,&rows));result
 }
 fn block(&self,h:&mut dyn ServerHost,level:LevelRef,pos:Pos,id:&str)->Vec<Text>{
    let mut rows=Values::new();
    if let Some(base)=milky_way::power::base_at_port(h,level,pos){
        let Some(data)=h.block_entity(level,base).and_then(|e|e.data(h))else{return vec![]};
        let actual=level.block_state(h,base).and_then(|s|h.block_state_string(s)).unwrap_or_default();
        return self.gate(h,level,base,actual.split('[').next().unwrap_or_default(),&data);
    }
    let Some(data)=h.block_entity(level,pos).and_then(|b|b.data(h))else{return vec![]};
    if crate::dhd_ui_generated::DHD_THEMES.iter().any(|d|d.block==id){
        named(&mut rows,&data);
        link(&mut rows,"stargate_connected","no_stargate_connected",self.0.registry.pda_gate(h,level,pos));
        return render(DHD,&rows)
    }
    if crate::transport_rings_generated::CONTROLLERS.iter().any(|r|r.0==id){
        link(&mut rows,"transporter_connected","no_transporter_connected",ring_route::linked_platform(h,level,pos).map(|r|r.0));
        return render(PANEL,&rows)
    }
    if let Some((panel,networks,restricted))=ring_route::pda(h,level,pos){
        generation(&mut rows,&data,false);
        link(&mut rows,"transporter_controller_connected","no_transporter_controller_connected",panel);
        field(&mut rows,"network_restrictions",restricted);field(&mut rows,"networks",list(networks));
        if let Some(id)=ring_route::id_at(level.dimension_id(),pos){
            let digits=format!("-{}-",id.map(|i|i.to_string()).join("-"));
            rows.insert("transporter_id",Some(copy(digits,TRANSPORTER_COPY,TRANSPORTER_COLOR)));
        }
        return render(RINGS,&rows)
    }
    Vec::new()
 }
}

fn entity_scan(host:&mut dyn ServerHost,player:PlayerRef,entity:EntityRef){
    if let Some(name)=entity.name(host){let _=player.tell(host,tint(Text::literal(name),ENTITY_COLOR));}
    let holder=entity.uuid(host).filter(|&id|host.player(id).is_some()).map(mod_api::Holder::Player).unwrap_or(mod_api::Holder::Entity(entity.id()));
    for (scan,key,color) in SCANS {
        let positive=match scan {
            Scan::GoauldTech=>hosts::detectable(host,entity),
            Scan::AncientTech=>crate::ata::gene(host,holder.clone()).is_some_and(|gene|ACTIVE_GENES.contains(&gene.as_str())),
        };
        if positive {let _=player.tell(host,tint(Text::translate(*key,vec![]),color));}
    }
}
#[mod_api::horizon_part]
impl ItemPart for Pda{
    fn use_on(&self,side:HostSide<'_>,e:&mut UseOnEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(h)=side else{return None};
        let p=h.player(e.player)?;let l=p.level(h)?;
        let state=h.block_state_string(l.block_state(h,e.pos)?)?;let id=state.split('[').next()?;
        p.tell(h,tint(translation("block",id)?,BLOCK_COLOR));
        for row in self.block(h,l,e.pos,id){p.tell(h,row);}
        if h.block_entity(l,e.pos).is_some() || milky_way::power::base_at_port(h,l,e.pos).is_some(){
            if let Some(n)=signature(h,l,e.pos){
                let mut row=tint(Text::translate(ENERGY_LABEL,vec![]),ENERGY_COLOR);
                row.children.push(Text::literal(format!(": {}",crate::energy::format_energy(n))));p.tell(h,row);
            }
        }
        None
    }
    fn use_item(&self,side:HostSide<'_>,e:&mut UseItemEvent<'_>)->Option<InteractionResult>{
        if let HostSide::Server(h)=side && let Some(p)=h.player(e.player) && p.entity().is_shift_key_down(h)==Some(true){entity_scan(h,p,p.entity());}
        None
    }
    fn item_interact_mob(&self,side:HostSide<'_>,e:&mut ItemInteractMobEvent<'_>)->Option<InteractionResult>{
        if let HostSide::Server(h)=side && let Some(p)=h.players().acting_player()
            && let Some(v)=u32::try_from(e.entity).ok().and_then(|v|h.entity(v)) && h.living(v).is_some(){entity_scan(h,p,v);}
        None
    }
}
#[cfg(test)] mod tests{
    use super::*;
    #[test]fn connection_address_stays_clickable_and_uses_original_hint(){
        let a=Address::from_symbols(&[1,2,3,4,5,6,0]).unwrap();
        let t=address(&a);
        assert_eq!(t.style.color.as_deref(),Some(COLOR_7_CHEVRON));
        assert!(matches!(t.style.click,Some(TextClick::CopyToClipboard(ref digits)) if digits==&a.to_string()));
        assert!(matches!(t.style.hover,Some(TextHover::Text(_))));
    }
    #[test]fn reports_only_the_selected_connection_branch(){
        let mut rows=Values::new();link(&mut rows,"stargate_connected","no_stargate_connected",None);
        assert_eq!(render(DHD,&rows).len(),1);
        assert!(rows.contains_key("no_stargate_connected"));
        assert!(!rows.contains_key("stargate_connected"));
    }
}

