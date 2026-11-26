//! Java IrisInfo inventory, redstone motion and physical shielding for a live Milky Way gate.
use super::{BASE,RING,Pos,Facing,base_state,facing,property};
use mod_api::{BlockChangedEvent,BlockEntityDrawContext,BlockEntityPart,BlockEntityTickEvent,BlockEntityTicksEvent,
    BlockPart,BlockState,BlockUpdateFlags,Compound,EquipmentSlot,GameMode,Hand,Host,HostBlockStates,HostSide,HostTransaction,
    InteractionResult,ItemPart,ItemPlace,ItemStack,LevelHost,LevelRef,PlayerDestroyedBlockEvent,PlayerRef,
    Registrar,ServerHost,SoundSource,StateForPlacementEvent,Tag,Text,UseOnEvent,UseWithoutItemEvent};
use std::cell::Cell;
use std::collections::BTreeSet;
use std::sync::{LazyLock,Mutex};

#[path="iris_generated.rs"]pub(crate) mod source;
#[path="interface_screen.rs"] pub(crate) mod screen;
#[path="interface_energy.rs"] mod interface_energy;
#[path="interface_comparator.rs"] pub(crate) mod comparator;
use source::*;
#[path="iris_rules.rs"] #[allow(warnings)] mod blade_rules;
type Profile = (&'static str, &'static str, &'static str, bool, f32);
fn profile(id:&str)->Option<Profile> {
    IRIS_FAMILIES.iter().copied().find(|p| p.0==id || p.1==id || p.2==id)
}
fn gate_profile(host:&dyn ServerHost, level:LevelRef, base:Pos)->Option<Profile> {
    let state=host.block_state_string(level.block_state(host,base)?)?;
    profile(state.split('[').next()?).filter(|p|state.split('[').next()==Some(p.0))
}
const PAINTED:&str="sgjourney:iris_painted";
const DRIVER:&str="sgjourney:iris_driver";
thread_local!{static WRITING:Cell<bool>=const{Cell::new(false)};}
static REMOVED:LazyLock<Mutex<BTreeSet<(String,Pos,Facing,bool,i16,&'static str)>>>=LazyLock::new(Default::default);

pub(crate) fn register(r:&mut dyn Registrar,dialling:std::sync::Arc<crate::dhd::Dialling>){
    screen::register(r);
    for &(id,_,_) in ITEMS{let k=r.item_key(id);r.item_part(k,Upgrade);}
    interface_energy::register_items(r);
    for &(id,advanced) in INTERFACES{
        // block_entity_part also attaches the BlockPart hooks to every block in the type.
        let t=r.block_entity_type(id).blocks(&[id]).build();
        r.block_entity_capability(&mod_api::ENERGY, &t, move |host, side| {
            interface_energy::input(host, side, id).map(|buffer| Box::new(buffer) as Box<dyn mod_api::EnergyHandler>)
        });
        r.block_entity_capability(&crate::pda::READING, &t, move |host, side| {
            interface_energy::input(host, side, id).map(|buffer| Box::new(buffer) as Box<dyn crate::pda::EnergyReading>)
        });
        r.block_entity_capability(&super::power::LONG_ENERGY, &t, move |host, side| {
            interface_energy::input(host, side, id).map(|buffer| Box::new(buffer) as Box<dyn super::power::LongEnergyReceiver>)
        });
        if let Err(err)=r.block_entity_part(&t,Interface { id, advanced, dialling: dialling.clone() }){eprintln!("Iris control {id}: {err:?}")}
    }
}
fn record(n:&Compound)->Option<&Compound>{
    let Tag::Compound(inv)=n.get(&IRIS_INVENTORY.into())? else{return None};
    let Tag::List(items)=inv.get(&"Items".into())? else{return None};
    items.iter().find_map(|t|match t{Tag::Compound(c) if matches!(c.get(&"Slot".into()),Some(Tag::Int(0)|Tag::Byte(0)))=>Some(c),_=>None})
}
fn inventory(item:Option<Compound>)->Tag{
    let mut stacks=vec![];
    if let Some(mut i)=item{i.insert("Slot".into(),Tag::Int(0));stacks.push(Tag::Compound(i));}
    Tag::Compound(Compound::from([("Size".into(),Tag::Int(1)),("Items".into(),Tag::List(stacks))]))
}
fn iris_item(n:&Compound)->Option<(&'static str,i32,&'static [&'static str])>{
    let Tag::String(id)=record(n)?.get(&"id".into())? else{return None};
    ITEMS.iter().find(|e|e.0==id.to_string_lossy()).copied()
}
pub(crate) fn pda(h:&dyn ServerHost,id:&str,data:&Compound)->Option<(Text,String,Option<String>)>{
    profile(id).filter(|p|p.0==id)?;
    let Some((_,max,_))=iris_item(data)else{return Some((Text::literal("-"),"-".into(),None))};
    let stack=ItemStack::from_nbt(h,record(data)?)?;
    let components=stack.components().map(|p|p.as_nbt().clone()).unwrap_or_default();
    let id=stack.item().id(h);let (ns,path)=id.split_once(':')?;
    let name=match components.get(&"minecraft:custom_name".into()){
        Some(Tag::String(name))=>{let value=name.to_string_lossy();h.text_from_json(&value).ok().flatten().unwrap_or_else(||Text::literal(value))},
        Some(Tag::Compound(name))=>match (name.get(&"text".into()),name.get(&"translate".into())){
            (Some(Tag::String(value)),_)=>Text::literal(value.to_string_lossy()),
            (_,Some(Tag::String(key)))=>Text::translate(key.to_string_lossy(),vec![]),
            _=>Text::translate(format!("item.{ns}.{path}"),vec![])
        },
        _=>Text::translate(format!("item.{ns}.{path}"),vec![])
    };
    let name=Text::translate("chat.square_brackets",vec![name]);
    let durability=match components.get(&IRIS_DURABILITY.into()){Some(Tag::Int(v))=>*v,_=>max};
    let texture=match components.get(&IRIS_TEXTURE.into()){Some(Tag::String(s))=>Some(s.to_string_lossy()),_=>None};
    Some((name,durability.to_string(),texture))
}
fn progress(n:&Compound)->i16{match n.get(&IRIS_PROGRESS.into()){Some(Tag::Short(p))=>(*p).clamp(0,MAX),_=>0}}
pub(crate) fn shielding_progress(data:&Compound)->(i16,i16){
    (if iris_item(data).is_some(){progress(data)}else{0},MAX)
}
fn movement(n:&Compound)->i8{match n.get(&IRIS_MOTION.into()){Some(Tag::Byte(p))=>*p,_=>IDLE}}
fn patch_stack(item:Option<Compound>,p:i16)->Compound{Compound::from([
    (PAINTED.into(),Tag::Byte(1)),(IRIS_INVENTORY.into(),inventory(item)),(IRIS_PROGRESS.into(),Tag::Short(p)),
    (OLD_IRIS_PROGRESS.into(),Tag::Short(p)),(IRIS_MOTION.into(),Tag::Byte(IDLE))
])}
fn gate(host:&dyn ServerHost,level:LevelRef,pos:Pos)->Option<(Pos,Facing)>{
    let state=host.block_state_string(level.block_state(host,pos)?)?;
    let id=state.split('[').next()?;
    let family=profile(id)?;
    let base=match state.split('[').next()? {BASE=>pos,RING=>super::rubbing_base(host,level,pos,&state)?,_=>super::families::energy_base(&state,pos)?};
    let (base_block,dir,_)=base_state(host,level,base)?;
    let actual=host.block_state_string(base_block)?;
    (actual.split('[').next()==Some(family.0) && facing(&state)==Some(dir)).then_some((base,dir))
}
pub(crate) fn protection_owner(host:&dyn ServerHost,level:LevelRef,pos:Pos,state:&str)->Option<Pos>{
    let shield=shield_owner(pos,state);
    let first=shield.map_or(pos,|(p,_,_)|p);
    let candidate;
    let state=if shield.is_some(){
        candidate=host.block_state_string(level.block_state(host,first)?)?;
        candidate.as_str()
    }else{state};
    let id=state.split('[').next()?;
    let base=if crate::protected_explosions::is_gate_base(id){first}
        else if id==RING{
            let part=unshielded(property(state,"stargate_part")?);
            let &(_,dx,dy)=super::PARTS.iter().find(|&&(name,_,_)|name==part)?;
            facing(state)?.at(first,-dx,-dy)
        }else{super::families::energy_base(state,first)?};
    let target=host.block_state_string(level.block_state(host,base)?)?;
    crate::protected_explosions::is_gate_base(target.split('[').next()?).then_some(base)
}
fn shield_owner(pos:Pos,state:&str)->Option<(Pos,Facing,i16)>{
    let id=state.split('[').next()?;
    if profile(id)?.2!=id{return None}
    let d=facing(state)?;
    let part=property(state,"shielding_part")?;
    let &(_,x,y,required)=CELLS.iter().find(|c|c.0==part)?;
    Some((d.at(pos,-x,-y),d,required))
}
fn stage_for(p:i16)->(&'static str,i16){STAGES.iter().copied().rev().find(|s|s.1<=p).unwrap_or(STAGES[0])}
pub(super) fn unshielded(part:&str)->&str{
    CORNERS.iter().find(|c|c.1==part).map_or(part,|c|c.0)
}
fn paint(host:&mut dyn ServerHost,level:LevelRef,base:Pos,dir:Facing,stage:(&str,i16))->Result<(),()>{
    let family=gate_profile(host,level,base).ok_or(())?;
    paint_family(host,level,base,dir,stage,family)
}
fn paint_family(host:&mut dyn ServerHost,level:LevelRef,base:Pos,dir:Facing,stage:(&str,i16),family:Profile)->Result<(),()>{
    let flags=BlockUpdateFlags::CLIENTS|BlockUpdateFlags::NEIGHBORS;
    WRITING.with(|flag|{
        let previous=flag.replace(true);
        let result=(||{
            for &(normal,shielded,x,y) in CORNERS{
                let pos=dir.at(base,x,y);
                let before=level.block_state(host,pos).ok_or(())?;
                let state=host.block_state_string(before).ok_or(())?;
                if state.split('[').next()!=Some(family.1) || facing(&state)!=Some(dir){continue}
                let Some(part)=property(&state,"stargate_part")else{continue};
                let target=if stage.1>0{shielded}else{normal};
                if part==target || unshielded(part)!=normal{continue}
                let after=host.block_state_id(&state.replace(
                    &format!("stargate_part={part}"),&format!("stargate_part={target}"))).ok_or(())?;
                if !matches!(level.set_block(host,pos,after,flags),Ok(true)){return Err(())}
            }
            for &(part,x,y,required) in CELLS{
                let pos=dir.at(base,x,y);
                let before=level.block_state(host,pos).ok_or(())?;
                let state=host.block_state_string(before).ok_or(())?;
                let id=state.split('[').next().ok_or(())?;
                let ours=id==family.2 && shield_owner(pos,&state).is_some_and(|(owner,d,_)|owner==base&&d==dir);
                let wet=id=="minecraft:water"||property(&state,"waterlogged")==Some("true");
                let target=if stage.1<required{
                    if !ours{continue}
                    if wet{"minecraft:water".into()}else{"minecraft:air".into()}
                }else{
                    if !ours && !matches!(id,"minecraft:air"|"minecraft:water"){
                        let speed=host.block_states().destroy_speed(before).ok_or(())?;
                        if !(speed>0.&&speed<STRENGTH) || host.block_key(id).and_then(|b|host.block_in_tag(b,RESIST))==Some(true){continue}
                    }
                    format!("{}[facing={},orientation={},shielding_part={part},shielding_state={},waterlogged={wet}]",family.2,dir.name(),dir.orientation(),stage.0)
                };
                let after=host.block_state_id(&target).ok_or(())?;
                if after!=before && !matches!(level.set_block(host,pos,after,flags),Ok(true)){return Err(())}
            }
            Ok(())
        })();
        flag.set(previous);
        result
    })
}
struct Upgrade;
#[mod_api::horizon_part]
impl ItemPart for Upgrade{
    fn use_on(&self,side:HostSide<'_>,e:&mut UseOnEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(host)=side else{return None};
        let player=host.player(e.player)?;
        let level=player.level(host)?;
        let (base,d)=gate(host,level,e.pos)?;
        let be=host.block_entity(level,base)?;
        let current=be.data(host)?;
        if matches!(current.get(&"protected".into()),Some(Tag::Byte(1))) && player.permission_level(host)?<crate::protected_explosions::required_at(host,level,base,PROTECTED_PERMISSION){
            let _=player.action_bar(host,Text::translate("block.sgjourney.protected_permissions",vec![]));return Some(InteractionResult::Fail)
        }
        if record(&current).is_some(){
            let _=player.action_bar(host,Text::translate("message.sgjourney.stargate.error.already_has_iris",vec![]));return Some(InteractionResult::Fail)
        }
        let place=ItemPlace::PlayerSlot{player:e.player,slot:if e.hand==Hand::Off{-106}else{player.selected_slot(host)? as i32}};
        let held=place.resource(host)?;
        let item=held.to_stack(1)?;
        if !ITEMS.iter().any(|e|e.0==item.item().id(host)){return None}
        let patch=patch_stack(Some(item.to_nbt(host)?),MAX);
        let creative=player.game_mode(host)?==GameMode::Creative;
        let ok=host.transaction(|host,tx|{
            if !creative && place.extract(host,tx,&held,1)!=1{return Err(())}
            if !matches!(be.merge_data(host,patch),Ok(true)){return Err(())}
            paint(host,level,base,d,stage_for(MAX))
        });
        Some(if ok.is_ok(){InteractionResult::SuccessServer}else{InteractionResult::Fail})
    }
}

pub(super) fn tick(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,n:&mut Compound)->bool{
    if record(n).is_none(){return false}
    let p=progress(n);let motion=movement(n);
    if n.get(&PAINTED.into())!=Some(&Tag::Byte(1)) {
        let Some((_,dir,_))=base_state(host,level,pos) else{return false};
        if host.transaction(|host,_|paint(host,level,pos,dir,stage_for(p))).is_err(){return false}
        n.insert(PAINTED.into(),Tag::Byte(1));
        return true
    }
    if motion==OPENING_REDSTONE || motion==CLOSING_REDSTONE {
        if let Some(Tag::IntArray(a))=n.get(&DRIVER.into()){
            if let Ok(at)=<[i32;3]>::try_from(a.as_slice()){
                if !level.is_loaded(host,at){return false}
                let driver=level.block_state(host,at).and_then(|s|host.block_state_string(s));
                if !driver.is_some_and(|s|INTERFACES.iter().any(|(id,_)|s.split('[').next()==Some(id)) && property(&s,"mode")==Some("iris")){
                    n.insert(IRIS_MOTION.into(),Tag::Byte(IDLE));return true
                }
            }
        }
    }
    let step=MOTIONS.get(motion as usize).copied().unwrap_or(0);
    let after=(p+step).clamp(0,MAX);
    if after==p{
        if motion!=IDLE{n.insert(IRIS_MOTION.into(),Tag::Byte(IDLE));return true}
        if n.get(&OLD_IRIS_PROGRESS.into())!=Some(&Tag::Short(p)){n.insert(OLD_IRIS_PROGRESS.into(),Tag::Short(p));return true}
        return false
    }
    if STAGES.iter().any(|s|s.1==after){
        let Some((_,direction,_))=base_state(host,level,pos) else{return false};
        let stage=stage_for(if step<0{after.saturating_sub(1)}else{after});
        if host.transaction(|host,_|paint(host,level,pos,direction,stage)).is_err(){return false}
    }
    n.insert(IRIS_PROGRESS.into(),Tag::Short(after));n.insert(OLD_IRIS_PROGRESS.into(),Tag::Short(p));true
}

struct Interface { id: &'static str, advanced: bool, dialling:std::sync::Arc<crate::dhd::Dialling> }
#[mod_api::horizon_part]
impl BlockPart for Interface{
    fn has_analog_output(&self,_:&dyn LevelHost,e:&mut mod_api::HasAnalogOutputEvent){e.output=true;}
    fn analog_output(&self,h:&dyn LevelHost,e:&mut mod_api::AnalogOutputEvent){e.output=comparator::read(h,e);}

    fn state_for_placement(&self,h:&dyn LevelHost,e:&mut StateForPlacementEvent<'_>)->Option<Option<BlockState>>{
        let yaw=e.context.yaw.to_radians();let pitch=e.context.pitch.to_radians();
        let [x,y,z]=[-yaw.sin()*pitch.cos(),-pitch.sin(),yaw.cos()*pitch.cos()];
        let facing=if y.abs()>x.abs().max(z.abs()){if y>0.{"up"}else{"down"}}
            else if x.abs()>z.abs(){if x>0.{"east"}else{"west"}}
            else if z>0.{"south"}else{"north"};
        Some(h.state_with_property(e.state,"facing",facing))
    }
    fn use_item_on(&self,h:&mut dyn ServerHost,e:&mut mod_api::UseItemOnEvent<'_>)->Option<InteractionResult>{
        if h.player(e.click.player)?.entity().is_shift_key_down(h)?{return None}
        screen::open(h,&UseWithoutItemEvent{state:e.state,click:e.click},self.id)
    }
    fn use_without_item(&self,host:&mut dyn ServerHost,e:&mut UseWithoutItemEvent<'_>)->Option<InteractionResult>{
        let player=host.player(e.click.player)?;
        if !player.entity().is_shift_key_down(host)?{return screen::open(host,e,self.id)}
        let level=player.level(host)?;
        let state=host.block_state_string(level.block_state(host,e.click.pos)?)?;
        let value=next(property(&state,"mode")?,self.advanced);
        if !host.set_block_property_with(e.click.pos,"mode",value,3){return None}
        let mut msg=Text::translate("block.sgjourney.interface.mode",vec![]);
        msg.children.extend([Text::literal(": "),Text::translate(format!("block.sgjourney.interface.mode.{value}"),vec![])]);
        let _=player.action_bar(host,msg);Some(InteractionResult::SuccessServer)
    }
}
#[mod_api::horizon_part]
impl BlockEntityPart for Interface{
    fn on_chunk_unloaded(&self,h:HostSide<'_>,e:&mut mod_api::OnChunkUnloadedEvent<'_>){
        if let HostSide::Server(h)=h{comparator::forget(h.dimension(),e.pos);}
    }

    fn screen(&self,_:&dyn Host,_:&mut mod_api::ScreenEvent<'_>)->Option<mod_api::Screen>{Some(screen::layout())}
    fn screen_draw(&self,h:&dyn mod_api::ClientHost,e:&mut mod_api::ScreenDrawEvent<'_>){screen::draw(h,e,self.id)}
    fn screen_tooltip(&self,h:&dyn mod_api::ClientHost,e:&mut mod_api::ScreenTooltipEvent<'_>){screen::tooltip(h,e)}

    fn block_entity_ticks(&self,_:&dyn Host,e:&mut BlockEntityTicksEvent<'_>){e.ticks=true}
    fn block_entity_tick(&self,host:&mut dyn ServerHost,e:&mut BlockEntityTickEvent<'_>){
        let Some(level)=host.level(host.dimension())else{return};
        let Some(state)=level.block_state(host,e.pos).and_then(|s|host.block_state_string(s)) else{return};
        comparator::sync(host,level,e.pos,&state,&self.dialling);
        interface_energy::charge_cell(host,level,e.pos,self.id);
        interface_energy::forward(host, level, e.pos, &state, self.id);
        screen::sync(host,level,e.pos,&state,self.id,&self.dialling.connections);
        let delta=match property(&state,"facing"){Some("north")=>[0,0,-1],Some("east")=>[1,0,0],Some("south")=>[0,0,1],
            Some("west")=>[-1,0,0],Some("up")=>[0,1,0],Some("down")=>[0,-1,0],_=>return};
        let at=std::array::from_fn(|i|e.pos[i]+delta[i]);
        let Some((base,_))=gate(host,level,at) else{return};
        let Some(be)=host.block_entity(level,base)else{return};
        let Some(n)=be.data(host)else{return};
        if record(&n).is_none(){return}
        let driver=Tag::IntArray(e.pos.to_vec());
        let own=n.get(&DRIVER.into())==Some(&driver);
        let mode=if property(&state,"mode")==Some("iris"){signal(level.best_neighbor_signal(host,e.pos).unwrap_or(0))}else{IDLE};
        if (mode==IDLE && !own) || (mode==movement(&n) && (own||mode==IDLE))
            || (mode==OPENING_REDSTONE&&progress(&n)==0) || (mode==CLOSING_REDSTONE&&progress(&n)==MAX){return}
        let _=be.merge_data(host,Compound::from([(DRIVER.into(),driver),(IRIS_MOTION.into(),Tag::Byte(mode))]));
    }
}

pub(crate) fn changed(level:&dyn LevelHost,e:&BlockChangedEvent){
    if level.state_block(e.old)!=level.state_block(e.new) && level.state_block(e.old).is_some_and(|id|INTERFACES.iter().any(|p|p.0==id)){
        comparator::forget(e.dimension.key().id(),[e.pos.x,e.pos.y,e.pos.z]);
    }
    if WRITING.with(Cell::get)||level.state_block(e.old)==level.state_block(e.new){return}
    let Some(old)=level.state_string(e.old)else{return};
    let pos=[e.pos.x,e.pos.y,e.pos.z];
    let dim=e.dimension.key().id().to_string();
    let Some(family)=old.split('[').next().and_then(profile)else{return};
    if let Some((base,d,threshold))=shield_owner(pos,&old){
        REMOVED.lock().unwrap().insert((dim,base,d,false,threshold,family.0));
    }else if level.state_block(e.old)==Some(family.0){
        if let Some(d)=facing(&old){REMOVED.lock().unwrap().insert((dim,pos,d,true,0,family.0));}
    }
}
pub(crate) fn cleanup(host:&mut dyn ServerHost,level:LevelRef){
    let dim=level.dimension_id();
    let tasks={let mut q=REMOVED.lock().unwrap();let tasks=q.iter().filter(|t|t.0==dim).cloned().collect::<Vec<_>>();
        for t in &tasks{q.remove(t);}tasks};
    for (_,base,d,removed,threshold,id) in tasks{
        let Some(family)=profile(id)else{continue};
        if removed{
            if base_state(host,level,base).is_none(){let _=host.transaction(|host,_|paint_family(host,level,base,d,STAGES[0],family));}
        }else if gate_profile(host,level,base).is_some_and(|p|p.0==id) && let Some(be)=host.block_entity(level,base){
            if be.data(host).is_some_and(|n|record(&n).is_some() && progress(&n)>threshold){
                let _=host.transaction(|host,_|{
                    if !matches!(be.merge_data(host,patch_stack(None,0)),Ok(true)){return Err(())}
                    paint(host,level,base,d,STAGES[0])
                });
            }
        }
    }
}
pub(crate) fn harvest(host:&mut dyn ServerHost,e:&PlayerDestroyedBlockEvent){
    let Some(state)=host.block_state_string(e.state)else{return};
    let Some((base,dir,_))=shield_owner(e.pos,&state)else{return};
    let id=state.split('[').next().unwrap_or_default();
    let Some(player)=host.players().acting_player()else{return};
    let Some(level)=player.level(host)else{return};
    let Some(be)=host.block_entity(level,base)else{return};
    let Some(n)=be.data(host)else{return};
    let Some(st)=record(&n).and_then(|tag|ItemStack::from_nbt(host,tag))else{return};
    if !gate_profile(host,level,base).is_some_and(|family|family.2==id){return}
    let drop=player.game_mode(host)!=Some(GameMode::Creative);
    let [x,y,z]=e.pos.map(|n|f64::from(n)+0.5);
    let _=host.transaction(|host,_|{
        if !matches!(be.merge_data(host,patch_stack(None,0)),Ok(true)){return Err(())}
        paint(host,level,base,dir,STAGES[0])?;
        if drop && level.spawn_item(host,x,y,z,st,10).ok().flatten().is_none(){return Err(())}
        Ok(())
    });
}

fn intersects(center:[f64;3],motion:[f64;3],bounds:[f64;6])->bool{
    let (mut enter,mut leave)=(-1.0_f64,1.0_f64);
    for i in 0..3{
        if motion[i].abs()<1e-9 {
            if center[i]<bounds[i] || center[i]>bounds[i+3]{return false}
        }else{
            let a=(bounds[i]-center[i])/motion[i];
            let b=(bounds[i+3]-center[i])/motion[i];
            enter=enter.max(a.min(b));leave=leave.min(a.max(b));
            if enter>leave{return false}
        }
    }
    true
}

fn clips_shield(host:&dyn ServerHost,level:LevelRef,base:Pos,center:[f64;3],motion:[f64;3])->bool{
    let Some((_,dir,_))=base_state(host,level,base)else{return false};
    let Some(family)=gate_profile(host,level,base)else{return false};
    CELLS.iter().any(|&(_,x,y,_)|{
        let pos=dir.at(base,x,y);
        let Some(state)=level.block_state(host,pos)else{return false};
        if !host.block_state_string(state).is_some_and(|s|s.split('[').next()==Some(family.2)){return false}
        level.block_shape(host,state,pos,mod_api::BlockShapeKind::Collision).is_some_and(|boxes|
            boxes.into_iter().any(|shape|intersects(center,motion,std::array::from_fn(|i|shape[i]+f64::from(pos[i%3])))))
    })
}

pub(crate) fn is_closed(host:&dyn ServerHost,level:LevelRef,base:Pos)->bool{
    host.block_entity(level,base).and_then(|e|e.data(host)).is_some_and(|data|iris_item(&data).is_some() && progress(&data)==MAX)
}
pub(crate) fn blocks_travel(host:&mut dyn ServerHost,level:LevelRef,base:Pos,group:&[(mod_api::EntityRef,Option<PlayerRef>)],center:[f64;3],motion:[f64;3])->bool{
    let Some(be)=host.block_entity(level,base)else{return false};
    let Some(n)=be.data(host)else{return false};
    let Some((_,max,_))=iris_item(&n)else{return false};
    if progress(&n)!=MAX && (progress(&n)==0 || !clips_shield(host,level,base,center,motion)){return false}
    let mut strikes:i32=0;
    for &(entity,player) in group{
        if crate::transit_entities::privileged(host,player){
            if !CREATIVE_PASS && let Some(p)=player{let _=p.action_bar(host,Text::translate("message.sgjourney.stargate.error.iris",vec![]));}
            continue;
        }
        if let Some(p)=player{let _=p.award_stat(host,mod_api::StatType::Custom,crate::transit_entities::source::IRIS_HITS,1);}
        let harms=entity.kind(host).is_some_and(|k|!host.entity_type_in_tag(&k.id(host),NO_DAMAGE));
        crate::transit_entities::fatal(host,entity,crate::transit_entities::source::IRIS_DAMAGE);
        if harms{strikes=strikes.saturating_add(1);}
    }
    let _=level.play_sound(host,"sgjourney:iris_thud",base.map(|n|f64::from(n)+0.5),SoundSource::Blocks,THUD_VOLUME,1.);
    if strikes==0{return true}
    if let Some(mut item)=record(&n).and_then(|tag|ItemStack::from_nbt(host,tag)){
        let mut components=item.components().map(|p|p.as_nbt().clone()).unwrap_or_default();
        let left=match components.get(&IRIS_DURABILITY.into()){Some(Tag::Int(v))=>*v,_=>max}.saturating_sub(strikes);
        if left<=0{
            if let Some((_,d,_))=base_state(host,level,base){let _=host.transaction(|host,_|{
                if !matches!(be.merge_data(host,patch_stack(None,0)),Ok(true)){return Err(())}
                paint(host,level,base,d,STAGES[0])
            });}
        }else{
            components.insert(IRIS_DURABILITY.into(),Tag::Int(left));
            if item.set_components(components).is_ok(){if let Some(tag)=item.to_nbt(host){
                let _=be.merge_data(host,Compound::from([(IRIS_INVENTORY.into(),inventory(Some(tag)))]));
            }}
        }
    }
    true
}

pub(crate) fn draw(draw:&mut dyn BlockEntityDrawContext,n:&Compound,partial:f32)->bool{
    draw_family(draw,n,partial,BASE)
}
pub(super) fn draw_family(draw:&mut dyn BlockEntityDrawContext,n:&Compound,partial:f32,base:&str)->bool{
    let Some(family)=profile(base)else{return false};
    let Some((_,_,textures))=iris_item(n)else{return false};
    let p=progress(n) as f32;
    let old=match n.get(&OLD_IRIS_PROGRESS.into()){Some(Tag::Short(n))=>f32::from(*n),_=>p};
    let progress=old+(p-old)*partial.clamp(0.,1.);
    if !blade_rules::IrisRules::visible(family.3,progress,!textures.is_empty()){return false}
    let remaining=blade_rules::IrisRules::closing_fraction(progress,f32::from(MAX));
    draw.push();
    for texture in textures{
        draw.push();draw.translate([WIDTH/2.,LENGTH,0.]);
        draw.rotate_about([0.,1.,0.],-TWIST*remaining,[0.;3]);
        draw.rotate_about([0.,0.,1.],-family.4*remaining,[0.;3]);
        let corners=[[-WIDTH,-LENGTH,OFFSET],[0.,-LENGTH,OFFSET],[0.,0.,OFFSET],[-WIDTH,0.,OFFSET]];
        let _=draw.quad(texture,corners,[16.,0.,0.,16.],0xffffffff);
        let _=draw.quad(texture,[corners[1],corners[0],corners[3],corners[2]],[0.,0.,16.,16.],0xffffffff);
        draw.pop();draw.rotate_about([0.,0.,1.],DEGREES,[0.;3]);
    }
    draw.pop();old!=p
}


#[cfg(test)]
mod family_iris_tests {
    use super::*;
    #[test]
    fn each_upgrade_shield_matches_only_its_original_family() {
        for &family in IRIS_FAMILIES {
            assert_eq!(profile(family.1), Some(family));
            assert_eq!(profile(family.2), Some(family));
            let dir=Facing::placement(0.,0.);
            for &(part,x,y,threshold) in CELLS {
                let base=[11,8,-32];
                let pos=dir.at(base,x,y);
                let state=format!("{}[facing={},orientation={},shielding_part={part}]",family.2,dir.name(),dir.orientation());
                assert!(shield_owner(pos,&state)==Some((base,dir,threshold)));
            }
        }
        assert!(profile("sgjourney:tollan_stargate").is_none());
    }
    #[test]
    fn open_classic_blades_and_fraction_follow_java() {
        for &(_,_,_,open,_) in IRIS_FAMILIES {
            assert_eq!(blade_rules::IrisRules::visible(open,0.,true),open);
            assert!(blade_rules::IrisRules::visible(open,1.,true));
            assert!(!blade_rules::IrisRules::visible(open,1.,false));
        }
        let maximum=f32::from(MAX);
        assert_eq!(blade_rules::IrisRules::closing_fraction(maximum/2.,maximum),0.5);
        assert_eq!(blade_rules::IrisRules::closing_fraction(maximum,maximum),0.);
    }
}
