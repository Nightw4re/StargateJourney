//! Handheld editing screen and instant-dial input from AutoDialerItem and AutoDialerScreen.
use std::sync::{Arc,Mutex,OnceLock};
use mod_api::*;
use mod_api::client::widgets::{Button,Outcome,TextField,WidgetId,Widgets};
use crate::address::{Address,AddressError};
include!("auto_dialer_generated.rs");
const OWNER:&str="stargatejourney_dev";

#[derive(Clone)]
pub(crate) struct Use {pub player:u128,pub symbols:Vec<i32>,pub kawoosh:bool}
pub(crate) fn found(host:&mut dyn ServerHost,level:LevelRef,gate:Option<[i32;3]>,request:Use,dialling:&crate::dhd::Dialling){
    let Some(p)=host.player(request.player)else{return};
    let Some(gate)=gate.filter(|_|p.level(host)==Some(level))else{return};
    if dialling.connections.contains(level.dimension_id(),gate){
        dialling.manual_disconnect(host,level,gate,crate::pda::CONNECTION_ENDED_BY_DISCONNECT);return
    }
    if request.symbols.is_empty(){
        let mut message=Text::translate(NO_ADDRESS,vec![]);message.style.color=Some("red".into());
        let _=p.action_bar(host,message);return
    }
    dialling.auto_dial(host,level,request.player,gate,&request.symbols,request.kawoosh);
}
#[derive(mod_api::PayloadCodec)]
struct View{main:bool,symbols:Vec<i32>,kawoosh:bool}
static OPEN_CHANNEL:OnceLock<ToClient<View>>=OnceLock::new();
fn values(stack:&ItemStack)->(Vec<i32>,bool){
    let n=stack.components().map(|p|p.as_nbt());
    let kawoosh=!matches!(n.and_then(|n|n.get(&DO_KAWOOSH.into())),Some(Tag::Byte(0)));
    let addr=n.and_then(|n|n.get(&ADDRESS_IMMUTABLE.into())).and_then(|v|{
        let Tag::Compound(v)=v else{return None};
        match v.get(&SYMBOLS.into())?{
            Tag::List(a)=>a.iter().map(|v|match v{Tag::Int(n)=>Some(*n),_=>None}).collect(),
            Tag::IntArray(a)=>Some(a.clone()),_=>None
        }
    }).unwrap_or_default();
    (addr,kawoosh)
}
struct Device;
pub(crate) fn register(reg:&mut dyn Registrar){
    let k=reg.item_key(ITEM);reg.item_part(k,Device);
    let _=OPEN_CHANNEL.set(reg.payload_handlers().registrar("1").play_to_client_typed(PayloadId(OPEN.into()),open));
    reg.payload_handlers().registrar("1").play_to_server(PayloadId(UPDATE.into()),Arc::new(Update));
}
pub(crate) fn components(e:&mut ComponentTypesEvent<'_>){
    for id in [DO_KAWOOSH,ADDRESS_IMMUTABLE]{if !e.types.iter().any(|s|s==id){e.types.push(id.into());}}
}
#[mod_api::horizon_part]
impl ItemPart for Device{
    fn use_item(&self,side:HostSide<'_>,e:&mut UseItemEvent<'_>)->Option<InteractionResult>{
        let HostSide::Server(host)=side else{return None};
        let p=host.player(e.player)?;
        let (symbols,kawoosh)=values(e.stack);
        if p.entity().is_shift_key_down(host)?{
            let _=OPEN_CHANNEL.get()?.send(host,p,&View{main:e.hand==Hand::Main,symbols,kawoosh});
        }else{
            crate::transceiver::auto_dial(p.level(host)?.dimension_id(),p.entity().on_block(host)?,
                Use{player:e.player,symbols,kawoosh});
        }
        Some(InteractionResult::Success)
    }
    fn tooltip(&self,_:&dyn ClientHost,e:&mut TooltipEvent<'_>){
        let (symbols,kawoosh)=values(e.stack);
        let address=Address::from_symbols(&symbols).map(|a|a.to_string()).unwrap_or_default();
        for (index,&key) in TIPS.iter().enumerate(){
            let mut t=Text::translate(key,vec![]);
            if index<2{t.children.push(Text::literal(format!(": {}",if index==0{address.clone()}else{kawoosh.to_string()})));}
            t.style.color=Some(match index{0=>"yellow",1=>"dark_blue",2|3=>"gray",_=>"dark_gray"}.into());
            if index==2||index==3{t.style.italic=Some(true);}
            e.lines.push((t,0xffffffff));
        }
    }
}
struct Panel{main:bool,kawoosh:bool,widgets:Widgets,field:WidgetId,done:WidgetId,toggle:WidgetId,origin:[f32;2]}
static PANEL:Mutex<Option<Panel>>=Mutex::new(None);
static SAVE:Mutex<Option<Vec<u8>>>=Mutex::new(None);
pub(crate) fn reset(){*PANEL.lock().unwrap()=None;}
fn open(view:View,ctx:&mut dyn IPayloadContext)->Result<(),String>{
    let host=ctx.client_host().map_err(|e|format!("{e:?}"))?;
    if host.mod_screen_open(OWNER){
        crate::notebook::reset();
        crate::gdo::reset();crate::guidebook::reset();
        let mut widgets=Widgets::new();
        let done=widgets.add_button(Button::new(DONE,Text::translate("gui.done",vec![])));
        let toggle=widgets.add_button(Button::new(TOGGLE,Text::translate(KAWOOSH,vec![])));
        let field=widgets.add_text_field(TextField::new(FIELD,MAX_TEXT as usize));
        if let Some(a)=Address::from_symbols(&view.symbols).ok().filter(|a|!a.is_empty())
            && let Some(edit)=widgets.text_field_mut(field){edit.set_value(&a.to_string());}
        widgets.set_focus(host,Some(field));
        *PANEL.lock().unwrap()=Some(Panel{main:view.main,kawoosh:view.kawoosh,widgets,field,done,toggle,origin:[0.;2]});
    }
    Ok(())
}
fn normalized(value:&str)->Option<String>{
    value.chars().map(|c|{
        if c=='-'||c.is_ascii_digit(){return Some(c)}
        let n=u32::from(c);
        let index=DECIMAL_ZERO.partition_point(|&lo|lo<=n).checked_sub(1)?;
        let digit=n-DECIMAL_ZERO[index];
        (digit<10).then(||char::from(b'0'+digit as u8))
    }).collect()
}
impl Panel{
    fn text(&self)->String{self.widgets.text_field(self.field).map_or_else(String::new,|e|e.value().to_owned())}
    fn outcome(&mut self,action:Outcome){
        if let Outcome::Pressed(id)=action{
            if id==self.toggle{self.kawoosh=!self.kawoosh;}
            if id==self.done && let Ok(addr)=Address::parse(&normalized(&self.text()).unwrap_or_default()){
                *SAVE.lock().unwrap()=Some(encoded(self.main,&addr,self.kawoosh));
            }
        }
    }
    fn validate_input(&mut self,before:&str){
        if normalized(&self.text()).is_none() && let Some(e)=self.widgets.text_field_mut(self.field){e.set_value(before);}
    }
}
fn encoded(main:bool,addr:&Address,kawoosh:bool)->Vec<u8>{
    let mut b=vec![u8::from(main),u8::from(kawoosh)];
    b.extend(addr.with_point_of_origin().symbols());b
}
fn decoded(b:&[u8])->Option<(bool,bool,Address)>{
    let (&main,rest)=b.split_first()?;let (&kawoosh,symbols)=rest.split_first()?;
    if main>1||kawoosh>1||symbols.len()>crate::address::MAX_ADDRESS_LENGTH{return None}
    let a=Address::from_symbols(&symbols.iter().map(|&n|i32::from(n)).collect::<Vec<_>>()).ok()?;
    Some((main!=0,kawoosh!=0,a))
}
struct Update;
impl IPayloadHandler for Update{
    fn handle(&self,b:PayloadBytes,ctx:&mut dyn IPayloadContext)->Result<(),PayloadHandleError>{
        if let Some((main,kawoosh,address))=decoded(&b.0) && let Ok(player)=ctx.player() && let Ok(h)=ctx.server_host(){
            save(h,player.uuid(),main,&address,kawoosh);
        }
        Ok(())
    }
}
fn save(h:&mut dyn ServerHost,id:u128,main:bool,a:&Address,kawoosh:bool)->Option<()>{
    let p=h.player(id)?;
    let slot=if main{i32::try_from(p.selected_slot(h)?).ok()?}else{-106};
    let place=ItemPlace::PlayerSlot{player:id,slot};
    if place.resource(h)?.as_stack().item().id(h)!=ITEM{return None}
    let address=ItemComponentHandler::new(place.clone(),ComponentId::new(ADDRESS_IMMUTABLE)?);
    let setting=ItemComponentHandler::new(place,ComponentId::new(DO_KAWOOSH)?);
    let value=Tag::Compound(Compound::from([(SYMBOLS.into(),Tag::List(a.symbols().iter().map(|&n|Tag::Int(i32::from(n))).collect()))]));
    let commit:Result<(),()>=h.transaction(|h,tx|(address.write(h,tx,Some(value))&&setting.write(h,tx,Some(Tag::Byte(i8::from(kawoosh))))).then_some(()).ok_or(()));
    commit.ok()
}
pub(crate) fn tick(h:&mut dyn ClientHost){
    if let Some(b)=SAVE.lock().unwrap().take(){
        let _=h.send_payload_to_server(&PayloadId(UPDATE.into()),PayloadBytes(b));
        if h.mod_screen()==Some(OWNER){h.mod_screen_close(OWNER);}
        reset();
    }
    if h.mod_screen()!=Some(OWNER){reset();}
}
fn active(h:&dyn ClientHost,screen:&str)->bool{screen=="mod"&&h.mod_screen()==Some(OWNER)}
fn at(origin:[f32;2],[x,y,w,h]:[f32;4])->[f32;4]{[origin[0]+x,origin[1]+y,w,h]}
fn hit([x,y,w,h]:[f32;4],m:[f32;2])->bool{m[0]>=x&&m[1]>=y&&m[0]<x+w&&m[1]<y+h}
fn tr(h:&dyn ClientHost,key:&str)->String{h.text_string(&Text::translate(key,vec![])).unwrap_or_else(|_|key.into())}
pub(crate) fn mouse(h:&dyn ClientHost,e:&mut ScreenMouseButtonPressedPreEvent<'_>)->Flow{
    if !active(h,e.screen.id){return Flow::Continue}
    let mut panel=PANEL.lock().unwrap();let Some(p)=panel.as_mut()else{return Flow::Continue};
    let action=p.widgets.mouse_pressed(h,e.screen.mouse,e.button,e.modifiers);p.outcome(action);
    Flow::Cancel
}
pub(crate) fn key(h:&dyn ClientHost,e:&mut ScreenKeyPressedPreEvent<'_>)->Flow{
    if !active(h,e.screen.id)||e.key=="key.keyboard.escape"{return Flow::Continue}
    let mut panel=PANEL.lock().unwrap();let Some(p)=panel.as_mut()else{return Flow::Continue};
    let before=p.text();let action=p.widgets.key_pressed(h,e.key,e.modifiers);p.outcome(action);p.validate_input(&before);Flow::Cancel
}
pub(crate) fn character(h:&dyn ClientHost,e:&mut ScreenCharTypedPreEvent<'_>)->Flow{
    if !active(h,e.screen.id){return Flow::Continue}
    let mut panel=PANEL.lock().unwrap();let Some(p)=panel.as_mut()else{return Flow::Continue};
    let before=p.text();p.widgets.char_typed(h,e.c);p.validate_input(&before);Flow::Cancel
}
fn error_key(error:AddressError)->&'static str{
    ERROR_KEYS[match error{AddressError::TooLong{..}=>0,AddressError::DuplicateSymbol{..}=>1,
        AddressError::PointOfOriginNotLast=>3,_=>2}]
}
pub(crate) fn render(h:&dyn ClientHost,e:&mut ScreenRenderPostEvent<'_>)->bool{
    if !active(h,e.screen.id){return false}
    let mut panel=PANEL.lock().unwrap();let Some(p)=panel.as_mut()else{return false};
    let d=&mut *e.draw;let [sw,sh]=d.size();let [w,height]=SIZE;
    p.origin=[((sw-w)/2.).trunc(),((sh-height)/2.).trunc()];
    let [x,y]=p.origin;
    d.sprite(GUI,[0.,0.,w,height],[x,y,w,height],None);
    d.text(&tr(h,TITLE),[x+LABEL[0],y+LABEL[1]],0xff404040,false);
    let valid=Address::parse(&normalized(&p.text()).unwrap_or_default());
    if let Some(button)=p.widgets.button_mut(p.done){button.rect=at(p.origin,DONE);button.active=valid.is_ok();}
    if let Some(button)=p.widgets.button_mut(p.toggle){
        button.rect=at(p.origin,TOGGLE);
        button.label=Text::literal(format!("{}: {}",tr(h,KAWOOSH),tr(h,if p.kawoosh{"options.on"}else{"options.off"})));
    }
    let tooltip=if hit(at(p.origin,TOGGLE),e.screen.mouse){Some(if p.kawoosh{KAWOOSH_ON}else{KAWOOSH_OFF})}
        else if hit(at(p.origin,DONE),e.screen.mouse){valid.err().map(error_key)}else{None};
    if let Some(field)=p.widgets.text_field_mut(p.field){field.rect=at(p.origin,FIELD);}
    let _=p.widgets.draw(d,h,e.screen.mouse);
    if let Some(key)=tooltip{let text=tr(h,key);let [mx,my]=e.screen.mouse;d.fill([mx+5.,my-14.,d.text_width(&text)+6.,13.],0xf0100010);d.text(&text,[mx+8.,my-12.],0xffffffff,true);}
    true
}
#[cfg(test)]mod tests{
    use super::*;
    #[test]fn save_uses_original_origin_policy_and_rejects_corrupt_arrays(){
        let a=Address::parse("1-2-3-4-5-6").unwrap();
        let packet=encoded(false,&a,false);
        let (hand,kawoosh,round)=decoded(&packet).unwrap();
        assert!(!hand&&!kawoosh);assert_eq!(round.symbols(),&[1,2,3,4,5,6,0]);
        assert!(decoded(&[1,1,2,2]).is_none());assert!(decoded(&[2,1]).is_none());
    }
    #[test]fn java_char_filter_accepts_bmp_decimal_but_not_supplementary_digits(){
        assert_eq!(normalized("١-２-३").as_deref(),Some("1-2-3"));
        assert_eq!(normalized("𝟡"),None);assert_eq!(normalized("Ⅳ"),None);
    }
    #[test]fn original_topup_reserves_two_hundred_ticks(){assert_eq!(reserve(500,3),1100);}
}

