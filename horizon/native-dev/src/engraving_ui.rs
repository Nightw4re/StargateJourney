//! Client presentation of the paper slot, player inventory and original engraving controls.
use super::*;
use mod_api::{DrawContext,Flow,ScreenRenderPreEvent,ScreenMouseButtonPressedPreEvent,
    ScreenKeyPressedPreEvent,ScreenCharTypedPreEvent};
use mod_api::client::widgets::{Widgets,WidgetId,TextField};

struct View{token:i32,origin:[f32;2],paper:u8,mode:usize,widgets:Widgets,field:WidgetId,confirm:bool,pending:Option<Vec<u8>>}
static VIEW:Mutex<Option<View>>=Mutex::new(None);
fn tr(host:&dyn ClientHost,key:&str)->String{host.text_string(&Text::translate(key,vec![])).unwrap_or_else(|_|key.into())}
fn rect(o:[f32;2],r:[f32;4])->[f32;4]{[o[0]+r[0],o[1]+r[1],r[2],r[3]]}
fn inside(p:[f32;2],r:[f32;4])->bool{p[0]>=r[0]&&p[1]>=r[1]&&p[0]<r[0]+r[2]&&p[1]<r[1]+r[3]}
fn slot_rect(o:[f32;2],l:&Layout,i:usize)->[f32;4]{
    let (start,n)=if i<9{(l.hotbar,i)}else{(l.inventory,i-9)};
    rect(o,[start[0]+(n%9)as f32*18.,start[1]+(n/9)as f32*18.,16.,16.])
}
fn button(draw:&mut dyn DrawContext,r:[f32;4],caption:&str,enabled:bool){
    draw.fill(r,if enabled {0xff666666}else{0xff393939});
    draw.text(caption,[r[0]+(r[2]-draw.text_width(caption))/2.,r[1]+(r[3]-8.)/2.],
        if enabled{0xffffffff}else{0xffaaaaaa},true);
}
impl View{
    fn text(&self)->String{self.widgets.text_field(self.field).map(|f|f.value().to_string()).unwrap_or_default()}
    fn item(&self,host:&dyn ClientHost,menu:MenuRef)->Option<ItemStack>{
        if self.paper>=36{return None}
        menu.slot(host,1+self.paper as usize)?.filter(|s|s.item().id(host)==paper::OUTPUT)
    }
    fn submit(&mut self){
        let mut bytes=self.token.to_be_bytes().to_vec();
        bytes.extend([self.paper,self.mode as u8,u8::from(self.confirm)]);
        bytes.extend(self.text().as_bytes());
        self.pending=Some(bytes)
    }
}

fn mode_for(stack:Option<&ItemStack>)->usize{
    let tags=stack.and_then(ItemStack::components).map(|p|p.as_nbt());
    let has=|key:&str|tags.is_some_and(|d|matches!(d.get(&key.into()),Some(Tag::String(_))));
    let flags=(has(paper::ORIGIN),has(paper::SYMBOLS));
    MODES.iter().position(|(_,o,s)|(*o,*s)==flags).unwrap_or(0)
}

pub(crate) fn render(host:&dyn ClientHost,e:&mut ScreenRenderPreEvent<'_>)->Flow{
    let mut locked=VIEW.lock().unwrap();
    let Some((menu,token,l,original))=(if e.screen.id=="inventory"{snapshot(host)}else{None}) else{
        *locked=None;return Flow::Continue
    };
    if !locked.as_ref().is_some_and(|v|v.token==token){
        let mut widgets=Widgets::new();
        let field=widgets.add_text_field(TextField::new(l.field,l.limit.max(1)));
        let start=match l.kind{
            Kind::Symbol if selected_number(&original)>=0=>selected_number(&original).to_string(),
            Kind::Cartouche=>address(&original).iter().map(i32::to_string).collect::<Vec<_>>().join("-"),
            _=>String::new(),
        };
        if let Some(f)=widgets.text_field_mut(field){f.set_value(&start);}
        *locked=Some(View{token,origin:[0.;2],paper:255,mode:0,widgets,field,confirm:false,pending:None});
    }
    let v=locked.as_mut().unwrap();
    let [w,h]=l.size;let [sw,sh]=e.draw.size();let o=[((sw-w)/2.).floor(),((sh-h)/2.).floor()];v.origin=o;
    e.draw.draw_menu_background([0.,0.,sw,sh],true);
    e.draw.sprite(l.sprite,[0.,0.,w,h],rect(o,[0.,0.,w,h]),None);
    if v.confirm{
        let label=tr(host,"screen.sgjourney.engraving.cartouche.overwrite_address");
        e.draw.fill(rect(o,[0.,0.,w,h]),0xee202020);
        e.draw.text(&label,[o[0]+(w-e.draw.text_width(&label))/2.,o[1]+h/2.-28.],0xffffffff,true);
        button(&mut *e.draw,rect(o,[2.,h/2.,w/2.-4.,20.]),&tr(host,"gui.acknowledge"),true);
        button(&mut *e.draw,rect(o,[w/2.+2.,h/2.,w/2.-4.,20.]),&tr(host,"gui.cancel"),true);
        return Flow::Cancel
    }
    let sheet=v.item(host,menu);
    for i in 0..36{if let Some(Some(s))=menu.slot(host,i+1){
        let [x,y,_,_]=slot_rect(o,l,i);
        if i!=v.paper as usize {e.draw.gui_draw_item_with(&s,[x,y],None);}
    }}
    if let Some(s)=sheet.as_ref(){e.draw.gui_draw_item_with(s,[o[0]+l.paper[0],o[1]+l.paper[1]],None);}
    if l.field[2]>0. {
        if let Some(f)=v.widgets.text_field_mut(v.field){f.rect=rect(o,l.field);}
        let _=v.widgets.draw(&mut *e.draw,host,e.screen.mouse);
    }
    if l.cycle[2]>0.{
        let r=rect(o,l.cycle);
        let selectable=sheet.is_some()&&mode_for(sheet.as_ref())==0;
        let [_,_,cw,ch]=l.cycle;
        // SGJourneyCycleButton uses the selected ordinal as its horizontal image offset.
        e.draw.sprite("sgjourney:gui/widgets",[(10.+v.mode as f32)*cw,0.,cw,ch],r,None);
        if inside(e.screen.mouse,r){e.draw.text(&tr(host,MODES[v.mode].0),[r[0],r[1]-9.],if selectable{0xffffffff}else{0xffaaaaaa},true);}
    }
    let possible=delta(l,&original,sheet.as_ref(),v.mode,&v.text(),true).is_some();
    button(&mut *e.draw,rect(o,l.button),&tr(host,"screen.sgjourney.engraving.engrave"),possible);
    Flow::Cancel
}

pub(crate) fn mouse(host:&dyn ClientHost,e:&mut ScreenMouseButtonPressedPreEvent<'_>)->Flow{
    if e.screen.id!="inventory"{return Flow::Continue}
    let Some((menu,token,l,original))=snapshot(host) else{return Flow::Continue};
    let mut guard=VIEW.lock().unwrap();
    let Some(v)=guard.as_mut().filter(|v|v.token==token) else{return Flow::Cancel};
    if e.button!=0{return Flow::Cancel}
    let p=e.screen.mouse;let o=v.origin;let [w,h]=l.size;
    if v.confirm{
        if inside(p,rect(o,[2.,h/2.,w/2.-4.,20.])){v.submit();}
        else if inside(p,rect(o,[w/2.+2.,h/2.,w/2.-4.,20.])){v.confirm=false;}
        return Flow::Cancel
    }
    for i in 0..36{
        if inside(p,slot_rect(o,l,i)){
            if menu.slot(host,i+1).flatten().is_some_and(|s|s.item().id(host)==paper::OUTPUT){
                v.paper=i as u8;v.mode=mode_for(v.item(host,menu).as_ref());
            }
            return Flow::Cancel
        }
    }
    if inside(p,rect(o,[l.paper[0],l.paper[1],16.,16.])){v.paper=255;v.mode=0;}
    else if inside(p,rect(o,l.cycle)) && v.item(host,menu).is_some_and(|s|mode_for(Some(&s))==0){v.mode=(v.mode+1)%MODES.len();}
    else if inside(p,rect(o,l.button)){
        let sheet=v.item(host,menu);
        if let Some(patch)=delta(l,&original,sheet.as_ref(),v.mode,&v.text(),true){
            if l.kind==Kind::Cartouche && has_dimension(&original) && patch.contains_key(&paper::ADDRESS_TAG.into()){
                v.confirm=true;
            }else{v.submit();}
        }
    }else if l.field[2]>0.{v.widgets.mouse_pressed(host,p,e.button,e.modifiers);}
    Flow::Cancel
}
pub(crate) fn key(host:&dyn ClientHost,e:&mut ScreenKeyPressedPreEvent<'_>)->Flow{
    if e.screen.id!="inventory"||snapshot(host).is_none(){return Flow::Continue}
    if e.key=="key.keyboard.escape"{return Flow::Continue}
    if let Some(v)=VIEW.lock().unwrap().as_mut(){v.widgets.key_pressed(host,e.key,e.modifiers);}
    Flow::Cancel
}
pub(crate) fn character(host:&dyn ClientHost,e:&mut ScreenCharTypedPreEvent<'_>)->Flow{
    if e.screen.id!="inventory"||snapshot(host).is_none(){return Flow::Continue}
    if let Some(v)=VIEW.lock().unwrap().as_mut(){v.widgets.char_typed(host,e.c);}
    Flow::Cancel
}
pub(crate) fn tick(host:&mut dyn ClientHost){
    let send=VIEW.lock().unwrap().as_mut().and_then(|v|v.pending.take().map(|b|(v.token,b)));
    if let Some((token,b))=send{
        if snapshot(host).is_some_and(|(_,t,_,_)|t==token){
            let _=host.send_payload_to_server(&PayloadId(CHANNEL.into()),PayloadBytes(b));
        }
    }
}

