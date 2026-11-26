//! Original GDO screen transport, item component storage and handheld radio adapter.
use mod_api::*;
use std::sync::{Arc, Mutex, OnceLock};
use crate::transceiver::Code;
include!("gdo_generated.rs");

const OWNER:&str="stargatejourney_dev";
#[derive(mod_api::PayloadCodec)]
struct View { main_hand:bool, frequency:i32, idc:String }
static OPEN_CHANNEL:OnceLock<ToClient<View>>=OnceLock::new();
struct ScreenState { main_hand:bool, code:Code, origin:[f32;2] }
static SCREEN:Mutex<Option<ScreenState>>=Mutex::new(None);
static OUTBOX:Mutex<Vec<Vec<u8>>>=Mutex::new(Vec::new());

pub(crate) fn register(r:&mut dyn Registrar){
    let key=r.item_key(ITEM);
    r.item_part(key,Handheld);
    let open=r.payload_handlers().registrar("1").play_to_client_typed(PayloadId(OPEN.into()),open);
    let _=OPEN_CHANNEL.set(open);
    r.payload_handlers().registrar("1").play_to_server(PayloadId(UPDATE.into()),Arc::new(Update));
}

pub(crate) fn components(e:&mut ComponentTypesEvent<'_>){
    for id in [IDC,FREQUENCY]{if !e.types.iter().any(|s|s==id){e.types.push(id.into());}}
}

fn read(stack:&ItemStack)->Code{
    let tags=stack.components().map(|p|p.as_nbt());
    Code{editing:false,
        freq:match tags.and_then(|d|d.get(&FREQUENCY.into())){Some(Tag::Int(v))=>*v,_=>0},
        idc:match tags.and_then(|d|d.get(&IDC.into())){Some(Tag::String(v))=>v.to_string_lossy(),_=>String::new()}}
}

struct Handheld;
#[mod_api::horizon_part]
impl ItemPart for Handheld{
    fn use_item(&self,side:HostSide<'_>,e:&mut UseItemEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(host)=side else{return None};
        let player=host.player(e.player)?;
        if player.entity().is_shift_key_down(host)?{
            let code=read(e.stack);
            let _=OPEN_CHANNEL.get()?.send(host,player,&View{main_hand:e.hand==Hand::Main,frequency:code.freq,idc:code.idc}).ok()?;
            return None
        }
        let level=player.level(host)?;
        let center=player.entity().on_block(host)?;
        crate::transceiver::handheld(level.dimension_id(),center,Code::default(),Some(e.player));
        Some(InteractionResult::Success)
    }
    fn tooltip(&self,_:&dyn ClientHost,e:&mut TooltipEvent<'_>){
        let code=read(e.stack);
        for (index,&(key,color,italic)) in TIPS.iter().enumerate(){
            let mut message=Text::translate(key,vec![]);
            message.style.color=Some(color.into());message.style.italic=Some(italic);
            if index==0{message.children.push(Text::literal(format!(": {}",code.freq)));}
            if index==1{message.children.push(Text::literal(format!(": {}",code.idc)));}
            e.lines.push((message,0xffffffff));
        }
    }
}

#[cfg(test)]
fn probe_distance(center:[i32;3],point:[i32;3])->Option<i64>{distance(center,point,RADIUS)}
pub(crate) fn distance(center:[i32;3],point:[i32;3],radius:i32)->Option<i64>{
    let [x,y,z]=center;
    let d=[i64::from(x)-i64::from(point[0]),i64::from(y)+1-i64::from(point[1]),i64::from(z)-i64::from(point[2])];
    if d.iter().any(|a|a.abs()>i64::from(radius)){return None}
    let squared=d.iter().map(|a|a*a).sum();
    (squared<=i64::from(radius).pow(2)).then_some(squared)
}

pub(crate) fn probe_response(host:&mut dyn ServerHost,level:LevelRef,uuid:u128,gate:Option<[i32;3]>,links:&crate::dhd::Connections){
    let Some(player)=host.player(uuid)else{return};
    if player.level(host)!=Some(level){return}
    let (key,color,suffix)=match gate{
        None=>(NO_GATE,"red",None),
        Some(pos)=>match links.transmission_target(level.dimension_id(),pos){
            None=>(NOT_CONNECTED,"red",None),
            Some((dimension,remote))=>{
                let percent=host.level(&dimension).and_then(|world|crate::transceiver::radio_gate(host,world,remote))
                    .and_then(|e|e.data(host)).map_or(0,|d| {let (progress,max)=crate::milky_way::iris::shielding_progress(&d);(f32::from(progress)*PERCENT/f32::from(max)).round() as i32});
                (SHIELDED,shield_color(percent),Some(format!(": {percent}%")))
            }
        }
    };
    let mut message=Text::translate(key,vec![]);
    message.style.color=Some(color.into());
    if let Some(tail)=suffix{message.children.push(Text::literal(tail));}
    let _=player.action_bar(host,message);
}

fn open(view:View,ctx:&mut dyn IPayloadContext)->Result<(),String>{
    let host=ctx.client_host().map_err(|e|format!("{e:?}"))?;
    if host.mod_screen_open(OWNER){
        crate::notebook::reset();
        crate::guidebook::reset();crate::auto_dialer::reset();
        *SCREEN.lock().unwrap()=Some(ScreenState{main_hand:view.main_hand,
            code:Code{editing:false,freq:view.frequency,idc:view.idc},origin:[0.;2]});
    }
    Ok(())
}
pub(crate) fn reset(){*SCREEN.lock().unwrap()=None;}

fn packet(main:bool,code:&Code,send:bool)->Vec<u8>{
    let mut b=vec![u8::from(main),u8::from(send)];
    b.extend(code.freq.to_be_bytes());b.extend(code.idc.as_bytes());b
}
fn decode(b:&[u8])->Option<(bool,bool,Code)>{
    if b.len()<6 || b.len()>70 || b[0]>1 || b[1]>1{return None}
    let freq=i32::from_be_bytes(b[2..6].try_into().ok()?);
    let idc=std::str::from_utf8(&b[6..]).ok()?;
    if freq<0 || idc.encode_utf16().count()>crate::transceiver::idc_limit(){return None}
    Some((b[0]==1,b[1]==1,Code{editing:false,freq,idc:idc.to_owned()}))
}
struct Update;
impl IPayloadHandler for Update{
    fn handle(&self,b:PayloadBytes,ctx:&mut dyn IPayloadContext)->Result<(),PayloadHandleError>{
        if let Some((main,send,code))=decode(&b.0) && let Ok(player)=ctx.player() && let Ok(host)=ctx.server_host(){
            save(host,player.uuid(),main,send,code);
        }
        Ok(())
    }
}
fn save(host:&mut dyn ServerHost,uuid:u128,main:bool,send:bool,code:Code)->Option<()>{
    let player=host.player(uuid)?;
    let slot=if main{i32::try_from(player.selected_slot(host)?).ok()?}else{-106};
    let place=ItemPlace::PlayerSlot{player:uuid,slot};
    if place.resource(host)?.as_stack().item().id(host)!=ITEM{return None}
    let idc=ItemComponentHandler::new(place.clone(),ComponentId::new(IDC)?);
    let freq=ItemComponentHandler::new(place,ComponentId::new(FREQUENCY)?);
    let committed:Result<(),()>=host.transaction(|host,tx|{
        (idc.write(host,tx,Some(Tag::String(code.idc.as_str().into()))) && freq.write(host,tx,Some(Tag::Int(code.freq)))).then_some(()).ok_or(())
    });
    committed.ok()?;
    if send{crate::transceiver::handheld(player.level(host)?.dimension_id(),player.entity().on_block(host)?,code,None);}
    Some(())
}

fn press(s:&mut ScreenState,action:u8){
    let before=s.code.clone();
    s.code.edit(i32::from(action));
    if action==12 || s.code.freq!=before.freq || s.code.idc!=before.idc{
        OUTBOX.lock().unwrap().push(packet(s.main_hand,&s.code,action==12));
    }
}
pub(crate) fn client_tick(host:&mut dyn ClientHost){
    for b in std::mem::take(&mut *OUTBOX.lock().unwrap()){
        let _=host.send_payload_to_server(&PayloadId(UPDATE.into()),PayloadBytes(b));
    }
    if host.mod_screen()!=Some(OWNER){reset();}
}
fn active(h:&dyn ClientHost,id:&str)->bool{id=="mod" && h.mod_screen()==Some(OWNER)}
fn hit(origin:[f32;2],mouse:[f32;2],rect:[i32;4])->bool{
    let [x,y]=[mouse[0]-origin[0],mouse[1]-origin[1]];
    let [l,t,w,h]=rect.map(|n|n as f32);x>=l&&y>=t&&x<l+w&&y<t+h
}
pub(crate) fn mouse(h:&dyn ClientHost,e:&mut ScreenMouseButtonPressedPreEvent<'_>)->Flow{
    if !active(h,e.screen.id){return Flow::Continue}
    let mut state=SCREEN.lock().unwrap();let Some(s)=state.as_mut()else{return Flow::Continue};
    if e.button==0 && let Some(b)=BUTTONS.iter().find(|b|hit(s.origin,e.screen.mouse,b.1)){press(s,b.0);}
    Flow::Cancel
}
pub(crate) fn key(h:&dyn ClientHost,e:&mut ScreenKeyPressedPreEvent<'_>)->Flow{
    if !active(h,e.screen.id){return Flow::Continue}
    let mut state=SCREEN.lock().unwrap();let Some(s)=state.as_mut()else{return Flow::Continue};
    let key=e.key.strip_prefix("key.keyboard.").unwrap_or(e.key);
    if let Some(&(_,action))=KEYS.iter().find(|(k,_)|*k==key){press(s,action);Flow::Cancel}else{Flow::Continue}
}
fn tr(h:&dyn ClientHost,key:&str)->String{
    if !key.contains('.') {return key.into()}
    h.text_string(&Text::translate(key,vec![])).unwrap_or_else(|_|key.into())
}
pub(crate) fn render(h:&dyn ClientHost,e:&mut ScreenRenderPostEvent<'_>)->bool{
    if !active(h,e.screen.id){return false}
    let mut state=SCREEN.lock().unwrap();let Some(s)=state.as_mut()else{return false};
    let d=&mut *e.draw;let [sw,sh]=d.size();let [w,height]=SIZE.map(|n|n as f32);
    let origin=[((sw-w)/2.).trunc(),((sh-height)/2.).trunc()];
    s.origin=origin;let [left,top]=origin;
    d.sprite(GUI,[0.,0.,w,height],[left,top,w,height],None);
    let mut tip=None;
    for &(_,rect,uv,atlas,caption,tooltip) in BUTTONS{
        let hover=hit(origin,e.screen.mouse,rect);
        let [x,y,w,hgt]=rect.map(|n|n as f32);let [u,v]=uv.map(|n|n as f32);
        d.sprite(atlas,[u,v+if hover{2.*hgt}else{hgt},w,hgt],[left+x,top+y,w,hgt],None);
        let caption=tr(h,caption);
        if !caption.is_empty(){d.text(&caption,[left+x+(w-d.text_width(&caption))/2.,top+y+(hgt-8.)/2.],0xffffffff,true);}
        if hover{tip=Some(tr(h,tooltip));}
    }
    use mod_api::client::hud_layout::PoseOp;
    let freq=tr(h,LABEL_FREQUENCY);
    let mut ops=vec![GuiDraw::Push(vec![PoseOp::Translate(left,top),PoseOp::Scale(SCALE[0],SCALE[1])])];
    for ([x,y],text) in LABELS.into_iter().zip([s.code.idc.clone(),format!("{freq}:{}",if s.code.editing{" #"}else{""}),s.code.freq.to_string()]){
        ops.push(GuiDraw::Text{text:Text::literal(text),x,y,color:LABEL_COLOR,shadow:false});
    }
    ops.push(GuiDraw::Pop);let _=d.gui_paint(&ops);
    if let Some(text)=tip && !text.is_empty(){let [x,y]=e.screen.mouse;let w=d.text_width(&text);d.fill([x+6.,y-14.,w+6.,13.],0xf0100010);d.text(&text,[x+9.,y-12.],0xffffffff,true);}
    true
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn wire_preserves_leading_zero_offhand_and_full_frequency(){
        let c=Code{editing:true,freq:i32::MAX,idc:"00042".into()};
        let (main,send,decoded)=decode(&packet(false,&c,true)).unwrap();
        assert!(!main && send);assert_eq!(decoded.idc,c.idc);assert_eq!(decoded.freq,c.freq);
        assert!(decode(&[3;6]).is_none());assert!(decode(&[0;5]).is_none());
    }
    #[test]fn sphere_and_shield_bands_are_from_java(){
        assert_eq!(probe_distance([0,-1,0],[RADIUS,0,0]),Some(i64::from(RADIUS).pow(2)));
        assert_eq!(probe_distance([0,-1,0],[RADIUS,1,0]),None);
        assert_eq!(probe_distance([i32::MIN,0,0],[i32::MAX,0,0]),None);
        assert_eq!([0,1,10,50,70,90,100].map(shield_color),["dark_green","green","yellow","gold","red","dark_red","dark_red"]);
    }
}

