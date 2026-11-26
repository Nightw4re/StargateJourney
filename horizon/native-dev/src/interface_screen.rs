//! The InterfaceMenu slot is native; only target editing and the mode control need client input.
use super::{Pos, interface_energy, property, source::next};
use mod_api::*;
use mod_api::client::widgets::{Widgets, WidgetId, TextField};
use std::{collections::BTreeMap,sync::{Arc,LazyLock,Mutex}};
include!("interface_screen_generated.rs");
const CHANNEL:&str="sgjourney:interface_update";
type Session=(LevelRef,Pos,i32,&'static str);
static SESSIONS:LazyLock<Mutex<BTreeMap<u128,Session>>>=LazyLock::new(Default::default);
fn theme(id:&str)->Option<(&'static str,&'static str,&'static str)>{THEMES.iter().copied().find(|r|r.0==id)}
struct Slots;
#[mod_api::horizon_part]
impl MenuPart for Slots{
    fn menu_slot_rules(&self,h:&dyn Host,e:&mut MenuSlotRulesEvent<'_>){
        if e.container==MenuContainer::Main && e.slot==0{
            e.max_stack=e.max_stack.min(1);
            e.may_place &= crate::naquadah_generators::POWER_ITEM_CAPS.contains(&e.stack.item().id(h).as_str());
        }
    }
}
pub(crate) fn closed(player:u128,menu:&str){
    if THEMES.iter().any(|row|row.1==menu){SESSIONS.lock().unwrap().remove(&player);}
}
pub(crate) fn clear(){SESSIONS.lock().unwrap().clear();*VIEW.lock().unwrap()=None;}
pub(super) fn register(r:&mut dyn Registrar){
    for &(id,menu,_) in THEMES{
        let block=r.block_key(id);
        r.block_container(&block,ModContainer{slots:1,menu:Some(menu.into()),..Default::default()});
        r.menu_part(menu,Slots);
    }
    r.payload_handlers().registrar("1").play_to_server(PayloadId(CHANNEL.into()),Arc::new(Update));
}
pub(super) fn open(h:&mut dyn ServerHost,e:&UseWithoutItemEvent<'_>,id:&'static str)->Option<InteractionResult>{
    let level=h.level(h.dimension())?;
    let player=h.player(e.click.player)?;
    let result=crate::machines::open_machine_menu(h,e,1)?;
    let window=player.container_menu(h)?.container_id(h)?;
    let mut sessions=SESSIONS.lock().ok()?;
    sessions.retain(|uuid,_|h.player(*uuid).is_some());
    sessions.insert(e.click.player,(level,e.click.pos,window,id));
    Some(result)
}
fn cycle(mode:&str,advanced:bool,back:bool)->Option<&'static str>{
    if !back{return Some(next(mode,advanced))}
    MODES.iter().copied().filter(|&v|advanced||v!="shielding").find(|v|next(v,advanced)==mode)
}
struct Update;
impl IPayloadHandler for Update{
    fn handle(&self,bytes:PayloadBytes,ctx:&mut dyn IPayloadContext)->Result<(),PayloadHandleError>{
        let Some((window,target,step))=unpack(&bytes.0) else{return Ok(())};
        let Ok(p)=ctx.player() else{return Ok(())};let uuid=p.uuid();
        let Ok(h)=ctx.server_host() else{return Ok(())};
        let Some((level,pos,expected,id))=SESSIONS.lock().ok().and_then(|m|m.get(&uuid).copied()) else{return Ok(())};
        let Some(player)=h.player(uuid) else{return Ok(())};
        if window!=expected||player.level(h)!=Some(level)||player.container_menu(h).and_then(|m|m.container_id(h))!=Some(window)
            ||!player.entity().eye_position(h).is_some_and(|p|p.into_iter().zip(pos).map(|(a,b)|(a-f64::from(b)-0.5).powi(2)).sum::<f64>()<=64.){return Ok(())}
        let Some(state)=level.block_state(h,pos).and_then(|s|h.block_state_string(s))else{return Ok(())};
        if state.split('[').next()!=Some(id){return Ok(())}
        let Some(be)=h.block_entity(level,pos)else{return Ok(())};
        let advanced=super::source::INTERFACES.iter().any(|&(i,a)|i==id&&a);
        let _:Result<(),()>=h.transaction(|h,_|{
            if !interface_energy::configure(h,be,target){return Err(())}
            if step!=0{
                let new=cycle(property(&state,"mode").ok_or(())?,advanced,step<0).ok_or(())?;
                if !h.set_block_property_with(pos,"mode",new,3){return Err(())}
            }
            Ok(())
        });
        Ok(())
    }
}
fn unpack(b:&[u8])->Option<(i32,i64,i8)>{
    if b.len()!=13{return None}
    let w=i32::from_be_bytes(b[..4].try_into().ok()?);
    let t=i64::from_be_bytes(b[4..12].try_into().ok()?);
    let step=b[12] as i8;
    (t>=0&&(-1..=1).contains(&step)).then_some((w,t,step))
}
pub(crate) fn words(n:i64)->[i32;4]{let b=n.to_le_bytes();std::array::from_fn(|i|i32::from(i16::from_le_bytes([b[2*i],b[2*i+1]])))}
pub(crate) fn number(data:&[i32],i:usize)->Option<i64>{
    let mut b=[0;8];for(pair,n) in b.chunks_mut(2).zip(data.get(i*4..i*4+4)?){pair.copy_from_slice(&(*n as i16).to_le_bytes())}Some(i64::from_le_bytes(b))
}
pub(super) fn sync(h:&mut dyn ServerHost,level:LevelRef,pos:Pos,state:&str,id:&str,links:&crate::dhd::Connections){
    let open=SESSIONS.lock().is_ok_and(|mut all|{
        all.retain(|uuid,(l,p,w,_)|*l!=level||*p!=pos||h.player(*uuid).and_then(|p|p.container_menu(h)).and_then(|m|m.container_id(h))==Some(*w));
        all.values().any(|(l,p,_,_)|*l==level&&*p==pos)
    });
    if !open{return}
    let Some(be)=h.block_entity(level,pos)else{return};
    let Some(data)=be.data(h)else{return};
    let Some((energy,gate))=interface_energy::inspect(h,level,pos,state,id,&data)else{return};
    let mut values=energy.into_iter().flat_map(words).collect::<Vec<_>>();
    let times=gate.map_or([-1,-1],|p|links.interface_times(level.dimension_id(),p,level.game_time(h).unwrap_or(0)));
    for n in times{values.extend(words(i64::from(n)));}
    values.push(MODES.iter().position(|&m|Some(m)==property(state,"mode")).unwrap_or(0) as i32);
    values.push(i32::from(be.item_slot(h,0).is_ok_and(|s|s.is_some())));
    values.extend(words(crate::dhd::gate_policy::max_open_ticks()));
    if be.data_slots(h).as_ref()!=Some(&values){let _=be.set_data_slots(h,values);}
}
pub(super) fn layout()->Screen{Screen{width:SIZE[0],height:SIZE[1],slots:vec![Some(SLOT)],inventory_x:INV[0],inventory_y:INV[1],own_background:true,..Default::default()}}
struct View{pos:Pos,window:i32,origin:[f32;2],widgets:Widgets,field:WidgetId,focused:bool,queue:Vec<(i64,i8)>}
static VIEW:Mutex<Option<View>>=Mutex::new(None);
fn window(h:&dyn ClientHost)->Option<(Pos,i32)>{Some((h.screen_pos()?,h.local_player()?.container_menu(h)?.container_id(h)?))}
fn target(v:&View)->Option<i64>{let s=v.widgets.text_field(v.field)?.value();if s.is_empty(){Some(0)}else{s.parse::<i64>().ok().filter(|&n|n>=0)}}
fn label(h:&dyn ClientHost,k:&str)->String{h.text_string(&Text::translate(k,vec![])).unwrap_or_else(|_|k.into())}
#[path="time_display_rules.rs"] #[allow(warnings)] mod clock_rules;
pub(crate) fn time(n:i64)->String{
    clock_rules::TimeDisplayRules::ticks_to_string(n.clamp(i64::from(i32::MIN),i64::from(i32::MAX)) as i32).ok().and_then(|s|s.scalar_string().ok()).unwrap_or_default()
}
pub(crate) fn time_range(ticks:i64, maximum:i64)->String {
    if show_timer_max(maximum) { format!("{}/{}",time(ticks),time(maximum)) } else { time(ticks) }
}
fn hit(p:[f32;2],r:[f32;4])->bool{p[0]>=r[0]&&p[1]>=r[1]&&p[0]<r[0]+r[2]&&p[1]<r[1]+r[3]}
fn field(o:[f32;2])->[f32;4]{[o[0]+(SIZE[0]/2.).floor()-FIELD[0],o[1]+(SIZE[1]/2.).floor()-FIELD[1],FIELD[2],FIELD[3]]}
pub(super) fn draw(h:&dyn ClientHost,e:&mut ScreenDrawEvent<'_>,id:&str){
    let Some((_,_,gui))=theme(id)else{return};let [x,y]=e.origin;
    e.draw.sprite(gui,[0.,0.,SIZE[0],SIZE[1]],[x,y,SIZE[0],SIZE[1]],None);
    let (Some((pos,w)),Some(t))=(window(h),number(e.data,0))else{return};
    let mut view=VIEW.lock().unwrap();
    if !view.as_ref().is_some_and(|v|v.pos==pos&&v.window==w){
        let mut widgets=Widgets::new();let r=field(e.origin);let f=widgets.add_text_field(TextField::new(r,LIMIT));
        if let Some(ed)=widgets.text_field_mut(f){ed.set_value(&t.to_string());}
        widgets.mouse_pressed(h,[r[0]+3.,r[1]+3.],0,0);
        *view=Some(View{pos,window:w,origin:e.origin,widgets,field:f,focused:true,queue:vec![]});
    }
    let v=view.as_mut().unwrap();v.origin=e.origin;
    if let Some(ed)=v.widgets.text_field_mut(v.field){ed.rect=field(e.origin);}
    let p=h.cursor();let rel=[p[0]-x,p[1]-y];
    let _=v.widgets.draw(e.draw,h,p);
    let m=e.data.get(24).copied().unwrap_or(0) as f32;
    let [mx,my,mw,mh]=MODE;
    let hover=if hit(rel,MODE){2.}else{1.};
    e.draw.sprite(WIDGET,[mw*m,mh*hover,mw,mh],[x+mx,y+my,mw,mh],None);
    e.draw.sprite(WIDGET,[200.-mw/2.,46.+hover*20.,mw/2.,mh],[x+mx+mw/2.,y+my,mw/2.,mh],None);
    e.draw.text(&label(h,&format!("block.{}",id.replace(':',"."))),[x+8.+TITLE_INDENT,y+6.],0xff404040,false);
    if e.data.get(25)==Some(&0){e.draw.sprite(gui,[HINT[0],HINT[1],16.,16.],[x+SLOT[0],y+SLOT[1],16.,16.],None);}
    let [gx,gy,gw,gh,u,uv]=GAUGE;let cap=number(e.data,2).unwrap_or(0);
    if cap>0{let fill=(gh*number(e.data,1).unwrap_or(0) as f32/cap as f32).clamp(0.,gh).round();
        if fill>0.{e.draw.sprite(gui,[u,uv,gw,fill],[x+gx,y+gy+gh-fill,gw,fill],None);}}
    let out=number(e.data,3).unwrap_or(-1);
    let lines=[label(h,"tooltip.sgjourney.energy")+": "+&crate::energy::format_energy(out),label(h,"info.sgjourney.open_time")+":",time_range(number(e.data,4).unwrap_or(0),e.data.get(26..).and_then(|tail|number(tail,0)).unwrap_or(crate::dhd::gate_policy::DEFAULT_OPEN_TICKS)),label(h,"info.sgjourney.last_traveler_time")+":",time(number(e.data,5).unwrap_or(0))];
    for ((line,[a,b]),color) in lines.iter().zip(STATUS).zip([0xffffffff,0xff00aaaa,0xff00aaaa,0xffaa00aa,0xffaa00aa]){e.draw.text(line,[x+a,y+b],color,false);}
}
pub(super) fn tooltip(h:&dyn ClientHost,e:&mut ScreenTooltipEvent<'_>){
    if hit(e.at,MODE){if let Some(m)=e.data.get(24).and_then(|&n|MODES.get(n as usize)){e.lines.push(label(h,&format!("block.sgjourney.interface.mode.{m}")));}}
    else if hit(e.at,[SLOT[0],SLOT[1],16.,16.]){e.lines.push(label(h,"tooltip.sgjourney.interface.energy_slot.description"));}
    else if hit(e.at,[GAUGE[0],GAUGE[1],GAUGE[2],GAUGE[3]]){e.lines.push(format!("{}: {}/{}",label(h,"tooltip.sgjourney.energy_buffer"),number(e.data,1).unwrap_or(0),number(e.data,2).unwrap_or(0)));}
    else if hit(e.at,field([0.,0.])){e.lines.push(label(h,"tooltip.sgjourney.interface.energy_target.description"));}
}
pub(crate) fn mouse(h:&dyn ClientHost,e:&mut ScreenMouseButtonPressedPreEvent<'_>)->Flow{
    let mut l=VIEW.lock().unwrap();let Some(v)=l.as_mut().filter(|v|window(h)==Some((v.pos,v.window)))else{return Flow::Continue};
    let p=e.screen.mouse;let local=[p[0]-v.origin[0],p[1]-v.origin[1]];
    v.focused=hit(p,field(v.origin));
    if e.button!=0{return Flow::Continue}
    if hit(local,MODE){if let Some(t)=target(v){v.queue.push((t,if h.is_key_down("key.keyboard.left.shift")||h.is_key_down("key.keyboard.right.shift"){-1}else{1}));}return Flow::Cancel}
    v.widgets.mouse_pressed(h,p,e.button,e.modifiers);
    if v.focused{Flow::Cancel}else{Flow::Continue}
}
fn edit(h:&dyn ClientHost,f:impl FnOnce(&mut Widgets))->Flow{
    let mut l=VIEW.lock().unwrap();let Some(v)=l.as_mut().filter(|v|v.focused&&window(h)==Some((v.pos,v.window)))else{return Flow::Continue};
    let old=v.widgets.text_field(v.field).unwrap().value().to_owned();
    f(&mut v.widgets);
    if v.widgets.text_field(v.field).unwrap().value()!=old{
        if let Some(n)=target(v){v.queue.push((n,0));}else if let Some(ed)=v.widgets.text_field_mut(v.field){ed.set_value(&old);}
    }
    Flow::Cancel
}
pub(crate) fn key(h:&dyn ClientHost,e:&mut ScreenKeyPressedPreEvent<'_>)->Flow{
    if e.key=="key.keyboard.escape"{return Flow::Continue}
    edit(h,|w|{w.key_pressed(h,e.key,e.modifiers);})
}
pub(crate) fn character(h:&dyn ClientHost,e:&mut ScreenCharTypedPreEvent<'_>)->Flow{edit(h,|w|{w.char_typed(h,e.c);})}
pub(crate) fn tick(h:&mut dyn ClientHost){
    let mut guard=VIEW.lock().unwrap();
    if !guard.as_ref().is_some_and(|v|window(h)==Some((v.pos,v.window))){*guard=None;return}
    let v=guard.as_mut().unwrap();for(t,step)in v.queue.drain(..){
        let mut b=v.window.to_be_bytes().to_vec();b.extend(t.to_be_bytes());b.push(step as u8);
        let _=h.send_payload_to_server(&PayloadId(CHANNEL.into()),PayloadBytes(b));
    }
}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn exact_target_and_validation(){
        for v in [0,32768,i32::MAX as i64+1,i64::MAX]{assert_eq!(number(&words(v),0),Some(v));
            let mut b=2i32.to_be_bytes().to_vec();b.extend(v.to_be_bytes());b.push(255);assert_eq!(unpack(&b),Some((2,v,-1)));
            b[12]=2;assert_eq!(unpack(&b),None);}
    }
    #[test]fn cycle_and_timer(){
        assert_eq!(cycle("off",false,true),Some("iris"));assert_eq!(cycle("off",true,true),Some("shielding"));
        assert_eq!(time(20*3723),"1h 2m 3s");
    }
}
