//! Radio and comparator bridge for the Java transceiver.
use mod_api::*;
use std::{collections::BTreeMap, sync::{LazyLock,Mutex}};
use crate::common_config::{OptionSpec, Values};

#[derive(Clone, Copy)]
struct RadioRanges { gdo:i32, transceiver:i32, gate:i32, jumps:i32 }

include!("transceiver_generated.rs");
static RADIO_RANGES:LazyLock<Mutex<RadioRanges>>=LazyLock::new(||Mutex::new(radio_ranges(&Values::default())));

pub(crate) fn load_config(host:&dyn Host){
    let values=Values::load(host,"stargatejourney_dev/transmission-common.tsv",OPTIONS);
    *RADIO_RANGES.lock().unwrap()=radio_ranges(&values);
}

#[allow(warnings)]
#[path = "transceiver_rules.rs"]
mod transceiver_rules;
use transceiver_rules::TransceiverRules;

type Pos=[i32;3];
type Endpoint=(String,Pos);
static KEY:std::sync::OnceLock<BlockKey>=std::sync::OnceLock::new();
static SEND:Mutex<Vec<(Endpoint, Option<Code>)>>=Mutex::new(Vec::new());
static STOP:LazyLock<Mutex<BTreeMap<Endpoint,i64>>>=LazyLock::new(Default::default);
static KEYS:Mutex<Vec<(MenuRef,i32)>>=Mutex::new(Vec::new());

#[derive(Clone,Copy)]
struct Radio;
static CONFIG:AttachmentType<Compound>=AttachmentType{namespace:"sgjourney",name:"transceiver_config",
    default:Compound::new,codec:Some(AttachmentCodec{encode:|d|Ok(d.clone()),decode:|d|Ok(d.clone())}),
    copy_on_death:false,sync:false};
impl BlockEntityPartState for Radio {
    type Data=Compound;
    const DATA:&'static AttachmentType<Compound>=&CONFIG;
}

#[derive(Default,Clone,PartialEq,Eq,Debug)]
pub(crate) struct Code{pub(crate) editing:bool,pub(crate) freq:i32,pub(crate) idc:String}
pub(crate) fn idc_limit()->usize{IDC_LIMIT as usize}
impl Code {
    fn read(h:&dyn ServerHost,e:BlockEntityRef)->Option<Self>{
        let mut n=Radio::state(h,e).ok()?;
        if !n.contains_key(&IDC.into()){n=e.data(h).unwrap_or_default();}
        Some(Self{editing:matches!(n.get(&EDIT_FREQUENCY.into()),Some(Tag::Byte(1))),
            freq:match n.get(&FREQUENCY.into()){Some(Tag::Int(v))=>*v,_=>0},
            idc:match n.get(&IDC.into()){Some(Tag::String(v))=>v.to_string().ok()?,_=>String::new()}})
    }
    pub(crate) fn edit(&mut self,key:i32){
        match key{
            0..=9 if self.editing => {
                let frequency = TransceiverRules::append_frequency(self.freq, key);
                if TransceiverRules::can_store_frequency(frequency) {
                    self.freq = frequency as i32;
                }
            }
            0..=9 if TransceiverRules::can_append_code(self.idc.encode_utf16().count() as i32) => {
                self.idc.push(char::from(b'0' + key as u8));
            }
            10 if self.editing && TransceiverRules::can_remove_frequency(self.freq) => {
                if let Ok(frequency) = TransceiverRules::remove_frequency(self.freq) {
                    self.freq = frequency;
                }
            }
            10 if !self.editing && TransceiverRules::can_remove_code(self.idc.encode_utf16().count() as i32) => {
                self.idc.pop();
            }
            11=>self.editing=!self.editing,
            _=>{}
        }
    }
    fn save(&self,h:&mut dyn ServerHost,e:BlockEntityRef)->bool{
        Radio::edit_state(h,e,|_,d|{
            d.insert(IDC.into(),Tag::String(self.idc.as_str().into()));
            d.insert(FREQUENCY.into(),Tag::Int(self.freq));
            d.insert(EDIT_FREQUENCY.into(),Tag::Byte(i8::from(self.editing)));
        }).is_ok()
    }
    fn words(&self)->Vec<i32>{
        let freq=self.freq.to_le_bytes();
        let mut out=vec![i32::from(self.editing),i32::from(i16::from_le_bytes([freq[0],freq[1]])),i32::from(i16::from_le_bytes([freq[2],freq[3]]))];
        // Menu data slots are signed shorts. The source keypad bounds Java UTF-16 units.
        let mut units = 0;
        for c in self.idc.chars() {
            let mut buf = [0u16; 2];
            let encoded = c.encode_utf16(&mut buf);
            if units + encoded.len() > idc_limit() { break; }
            out.extend(encoded.iter().map(|&unit| i32::from(unit as i16)));
            units += encoded.len();
        }
        out.resize(3 + idc_limit(), 0);
        out.push(units as i32);
        out
    }
    fn from_words(d:&[i32])->Option<Self>{
        let first=d.get(1)?.to_le_bytes();let second=d.get(2)?.to_le_bytes();
        let freq=i32::from_le_bytes([first[0],first[1],second[0],second[1]]);
        let payload = d.get(3..)?;
        let idc = if let Some(&length) = payload.get(idc_limit()) {
            let length = usize::try_from(length).ok()?;
            if length > idc_limit() { return None; }
            let units = payload[..length].iter().map(|&word| word as u16).collect::<Vec<_>>();
            String::from_utf16(&units).ok()?
        } else {
            // Accept menu snapshots from the earlier byte-per-slot layout.
            let bytes = payload.iter().copied().take_while(|&v|v!=0)
                .map(u8::try_from).collect::<Result<Vec<_>, _>>().ok()?;
            String::from_utf8(bytes).ok()?
        };
        Some(Self { editing: d[0] != 0, freq, idc })
    }
}

pub(crate) fn register(r:&mut dyn Registrar){
    let _=TICKETS.set(r.register_ticket_controller("transceiver",true));
    let b=r.block_key(BLOCK);let _=KEY.set(b);
    let ent=r.block_entity_type(ENTITY).blocks(&[BLOCK]).build();
    // Horizon requires a positive slot count even for Java's keypad-only menu.
    r.block_container(&b, ModContainer { slots: 1, menu: Some(MENU.into()), ..Default::default() });
    r.menu_part(MENU, NoInventory);
    // Registering the entity part also attaches Radio's block hooks.
    if let Err(e)=r.block_entity_part_with_state(&ent,Radio){eprintln!("Transceiver registration: {e:?}");}
}
struct NoInventory;

#[mod_api::horizon_part]
impl MenuPart for NoInventory {
    fn menu_slot_rules(&self, _: &dyn Host, event: &mut MenuSlotRulesEvent<'_>) {
        if event.container == MenuContainer::Main {
            event.may_place = false;
        }
    }
}

fn request(dimension: &str, pos: Pos, code: Option<Code>) {
    SEND.lock().unwrap().push(((dimension.into(), pos), code));
}
fn open(h:&mut dyn ServerHost,click:&BlockClick<'_>)->Option<InteractionResult>{
    let level=h.level(h.dimension())?;let e=h.block_entity(level,click.pos)?;
    let code=Code::read(h,e)?;e.set_data_slots(h,code.words()).ok()?;
    h.player(click.player)?.open_menu(h,e).ok()?.then_some(InteractionResult::SuccessServer)
}
#[mod_api::horizon_part]
impl BlockPart for Radio{
    fn use_without_item(&self,h:&mut dyn ServerHost,e:&mut UseWithoutItemEvent<'_>)->Option<InteractionResult>{open(h,&e.click)}
    fn use_item_on(&self,h:&mut dyn ServerHost,e:&mut UseItemOnEvent<'_>)->Option<InteractionResult>{open(h,&e.click)}
    fn neighbor_changed(&self,h:&mut dyn LevelTicksHost,e:&mut NeighborChangedEvent){
        let p=[e.pos.x,e.pos.y,e.pos.z];if h.has_neighbor_signal(p){request(e.dimension.key().id(),p,None);}
    }
    fn has_analog_output(&self,_:&dyn LevelHost,e:&mut HasAnalogOutputEvent){e.output=true;}
    fn analog_output(&self,h:&dyn LevelHost,e:&mut AnalogOutputEvent){
        if let Some(s)=h.state_string(e.state){
            e.output=crate::milky_way::property(&s,"receiving").and_then(|s|POWER.iter().find(|r|r.0==s)).map_or(0,|r|r.1);
        }
    }
    fn tick_block(&self,h:&mut dyn LevelWriteHost,e:&mut TickBlockEvent)->Flow{
        let p=[e.pos.x,e.pos.y,e.pos.z];
        let scheduled = ARM.with(|arm| arm.get() == Some(p)
            && KEY.get().is_some_and(|&key| h.schedule_block_tick(p, key, RECEIVE_TICKS)));
        if !scheduled{h.set_block_property(p,"receiving",IDLE,3);}
        Flow::Cancel
    }
}
thread_local!{static ARM:std::cell::Cell<Option<Pos>>=const{std::cell::Cell::new(None)};}

fn set(h:&mut dyn ServerHost,l:LevelRef,p:Pos,key:&str,value:&str,flags:BlockUpdateFlags)->bool{
    let Some(state)=l.block_state(h,p)else{return false};
    let Some(before)=h.block_state_string(state)else{return false};
    if before.split('[').next()!=Some(BLOCK){return false}
    let Some(old)=crate::milky_way::property(&before,key)else{return false};
    if old==value{return true}
    let Some(after)=h.block_state_id(&before.replace(&format!("{key}={old}"),&format!("{key}={value}")))else{return false};
    matches!(l.set_block(h,p,after,flags),Ok(true))
}

fn receive(h:&mut dyn ServerHost,l:LevelRef,pos:Pos,message:&Code){
    let Some(code)=h.block_entity(l,pos).and_then(|e|Code::read(h,e))else{return};
    if code.freq!=message.freq{return}
    if set(h,l,pos,"receiving",if code.idc==message.idc{CORRECT}else{INCORRECT},BlockUpdateFlags::CLIENTS|BlockUpdateFlags::NEIGHBORS){
        ARM.with(|arm|{let old=arm.replace(Some(pos));l.block_tick(h,pos);arm.set(old);});
    }
}
// Java calls Level.getChunk for every chunk in the square before inspecting its block entities.
// Park a broadcast only when a missing chunk is still loading, and release only tickets acquired here.
#[derive(Clone)]
enum Probe { Shield(u128), Auto(crate::auto_dialer::Use) }
#[derive(Clone)]
struct Wave{dimension:String,center:Pos,code:Code,depth:i32,handheld:bool,probe:Option<Probe>}
pub(crate) fn handheld(dimension:&str,center:Pos,code:Code,probe:Option<u128>){
    enqueue_handheld(dimension,center,code,probe.map(Probe::Shield));
}
pub(crate) fn auto_dial(dimension:&str,center:Pos,request:crate::auto_dialer::Use){
    enqueue_handheld(dimension,center,Code::default(),Some(Probe::Auto(request)));
}
fn enqueue_handheld(dimension:&str,center:Pos,code:Code,probe:Option<Probe>){
    let wave=Wave{dimension:dimension.into(),center,code,depth:0,handheld:true,probe};
    BATCHES.lock().unwrap().push_back(Batch{waves:[wave].into(),held:Vec::new(),wait:0});
}
struct Batch{waves:std::collections::VecDeque<Wave>,held:Vec<[i32;2]>,wait:u32}
static BATCHES:Mutex<std::collections::VecDeque<Batch>>=Mutex::new(std::collections::VecDeque::new());
static TICKETS:std::sync::OnceLock<TicketController>=std::sync::OnceLock::new();

fn range(p:i32,blocks:i32)->std::ops::RangeInclusive<i32>{
    let center=p.div_euclid(16);let n=(blocks+15)/16; center-n..=center+n
}
fn release(h:&mut dyn ServerHost,b:&mut Batch){
    if let Some(w)=b.waves.front() && let Some(l)=h.level(&w.dimension) && let Some(&t)=TICKETS.get(){
        for c in b.held.drain(..){if let Some(chunk)=l.chunk_ref(h,c){chunk.set_mod_forced(h,t,TicketOwner::Block(w.center),false,false);}}
    }else{b.held.clear();}
    b.wait=0;
}
pub(crate) fn radio_gate(host:&dyn ServerHost,level:LevelRef,pos:Pos)->Option<BlockEntityRef>{
    let state=host.block_state_string(level.block_state(host,pos)?)?;
    if !crate::milky_way::supports_portal(state.split('[').next()?) { return None; }
    host.block_entity(level,pos)
}

fn broadcast(h:&mut dyn ServerHost,b:&mut Batch,dialling:&crate::dhd::Dialling)->bool{
    let links=&dialling.connections;
    let Some(w)=b.waves.front().cloned()else{return true};
    let Some(l)=h.level(&w.dimension)else{release(h,b);b.waves.pop_front();return true};
    let auto=matches!(w.probe,Some(Probe::Auto(_)));
    let ranges=*RADIO_RANGES.lock().unwrap();
    let probe_radius=if auto{crate::auto_dialer::SOURCE_RADIUS}else{ranges.gdo};
    let radius=if auto{probe_radius.div_euclid(16)*16}else if w.handheld{probe_radius}else if w.depth==0{ranges.transceiver}else{ranges.gate};
    let [x,_,z]=w.center;
    let mut all_loaded=true;
    for cx in range(x,radius){for cz in range(z,radius){
        let pos=[cx,cz];
        let Some(chunk)=l.chunk_ref(h,pos)else{all_loaded=false;continue};
        if chunk.loaded(h){continue}
        if !b.held.contains(&pos) && let Some(&t)=TICKETS.get()
            && chunk.set_mod_forced(h,t,TicketOwner::Block(w.center),true,false){b.held.push(pos);}
        all_loaded &= chunk.loaded(h);
    }}
    if !all_loaded{
        b.wait+=1;
        if b.wait<200{return false}
        eprintln!("Transceiver: chunks at {} {:?} are still unavailable",w.dimension,w.center);
        release(h,b);b.waves.pop_front();return true
    }
    if w.depth>0 && radio_gate(h,l,w.center).is_none(){
        release(h,b); b.waves.pop_front(); return true
    }
    let Some((bottom,height))=l.height(h)else{release(h,b);b.waves.pop_front();return true};
    let mut nearest:Option<(i64,Pos)>=None;
    let mut relay=Vec::new();
    for cx in range(x,radius){for cz in range(z,radius){
        let min=[16*cx,bottom,16*cz];let max=[16*cx+16,bottom+height,16*cz+16];
        for at in l.block_entities(h,min,max).unwrap_or_default(){
            if w.probe.is_some(){
                if crate::milky_way::supports_portal(&at.id) && let Some(d)=crate::gdo::distance(w.center,at.pos,probe_radius)
                    && nearest.as_ref().is_none_or(|(old,_)|d<*old){nearest=Some((d,at.pos));}
                continue
            }
            if !w.handheld && w.depth==0 && at.pos==w.center{continue}
            if at.id==ENTITY{receive(h,l,at.pos,&w.code);}
            else if w.depth<ranges.jumps && crate::milky_way::supports_portal(&at.id){
                for (dimension,center) in links.transmission_targets(l.dimension_id(),at.pos){
                    relay.push(Wave{dimension,center,code:w.code.clone(),depth:w.depth+1,handheld:false,probe:None});
                }
            }
        }
    }}
    let nearest=nearest.map(|v|v.1);
    match w.probe{Some(Probe::Shield(player))=>crate::gdo::probe_response(h,l,player,nearest,links),
        Some(Probe::Auto(request))=>crate::auto_dialer::found(h,l,nearest,request,dialling),None=>{}}
    release(h,b);b.waves.pop_front();b.waves.extend(relay);true
}
pub(crate) fn server_tick(h:&mut dyn ServerHost,dialling:&crate::dhd::Dialling){
    // Retain order across asynchronous chunk loads, without holding the queue lock during game callbacks.
    loop{
        let Some(mut b)=BATCHES.lock().unwrap().pop_front()else{return};
        let progressed=broadcast(h,&mut b,dialling);
        if !b.waves.is_empty(){BATCHES.lock().unwrap().push_front(b);}
        if !progressed{return}
    }
}
pub(crate) fn validate(e:&mut ValidateTicketsEvent<'_>){
    if TICKETS.get()==Some(&e.controller){for (owner,_) in e.validation.block_tickets(){e.validation.remove_block_tickets(owner);}}
}
pub(crate) fn tick(h:&mut dyn ServerHost,l:LevelRef){
    let Some(now)=l.game_time(h)else{return};
    let dim=l.dimension_id();
    let due:Vec<_>={let mut stops=STOP.lock().unwrap();
        let due:Vec<_>=stops.iter().filter(|((d,pos),t)|d==dim && **t<=now && l.is_loaded(h,*pos)).map(|(p,_)|p.clone()).collect();
        for key in &due{stops.remove(key);}due};
    for (_,pos) in due{set(h,l,pos,"transmitting","false",BlockUpdateFlags::CLIENTS);}
    let pending:Vec<_>={let mut q=SEND.lock().unwrap();let (yes,no)=std::mem::take(&mut *q).into_iter().partition::<Vec<_>,_>(|((d,_),_)|d==dim);*q=no;yes};
    for ((_,pos), code) in pending{
        if l.block_state(h,pos).and_then(|s|h.block_state_string(s)).and_then(|s|s.split('[').next().map(str::to_owned)).as_deref()!=Some(BLOCK){continue}
        if let Some(message)=code.or_else(|| h.block_entity(l,pos).and_then(|e|Code::read(h,e))){
            BATCHES.lock().unwrap().push_back(Batch{waves:[Wave{dimension:dim.into(),center:pos,code:message,depth:0,handheld:false,probe:None}].into(),held:Vec::new(),wait:0});
            if set(h,l,pos,"transmitting","true",BlockUpdateFlags::CLIENTS){STOP.lock().unwrap().insert((dim.into(),pos),now+i64::from(SEND_TICKS));}
        }
    }
}
pub(crate) fn unload(host: &mut dyn ServerHost, dimension: &str) {
    let mut batches = std::mem::take(&mut *BATCHES.lock().unwrap());
    for batch in &mut batches {
        if batch.waves.front().is_some_and(|wave| wave.dimension == dimension) {
            release(host, batch);
        }
        batch.waves.retain(|wave| wave.dimension != dimension);
    }
    batches.retain(|batch| !batch.waves.is_empty());
    BATCHES.lock().unwrap().extend(batches);
    SEND.lock().unwrap().retain(|((world, _), _)| world != dimension);
    // Keep expired send states until a loaded block can be reset.
    for ((world, _), expiry) in &mut *STOP.lock().unwrap() {
        if world == dimension {
            *expiry = i64::MIN;
        }
    }
}

pub(crate) fn release_tickets(h:&mut dyn ServerHost){
    let batches = std::mem::take(&mut *BATCHES.lock().unwrap());
    for mut batch in batches { release(h, &mut batch); }
}

pub(crate) fn clear(){
    BATCHES.lock().unwrap().clear();
    SEND.lock().unwrap().clear();
    STOP.lock().unwrap().clear();
    KEYS.lock().unwrap().clear();
}

fn tr(h:&dyn ClientHost,key:&str)->String{
    if !key.contains('.') {return key.into()}
    h.text_string(&Text::translate(key,vec![])).unwrap_or_else(|_|key.into())
}
fn inside([x,y]:[f32;2],[l,t,w,h]:[f32;4])->bool{x>=l&&x<l+w&&y>=t&&y<t+h}
#[mod_api::horizon_part]
impl BlockEntityPart for Radio{
    fn menu_button(&self,h:&mut dyn ServerHost,e:&mut MenuButtonEvent<'_>){
        let Some(l)=h.level(h.dimension())else{return};
        let Some(entity)=h.block_entity_identity(l,e.context.pos)else{return};
        let Some(mut code) = Code::read(h, entity) else { return };
        if e.context.id == 12 {
            request(l.dimension_id(), e.context.pos, Some(code));
        } else {
            code.edit(e.context.id);
            if code.save(h, entity) {
                let _ = entity.set_data_slots(h, code.words());
            }
        }
    }
    fn screen(&self,_:&dyn Host,_:&mut ScreenEvent<'_>)->Option<Screen>{
        Some(Screen {
            width: SIZE[0],
            height: SIZE[1],
            slots: vec![Some([-10000., -10000.])],
            inventory_x: -10000.,
            inventory_y: -10000.,
            own_labels: true,
            own_background: true,
            ..Default::default()
        })
    }
    fn screen_click(&self,_:&dyn ClientHost,e:&mut ScreenClickEvent<'_>)->Option<i32>{
        if e.right{return None}BUTTONS.iter().find(|b|inside(e.at,b.1)).map(|b|b.0)
    }
    fn screen_tooltip(&self,h:&dyn ClientHost,e:&mut ScreenTooltipEvent<'_>){
        if let Some(b)=BUTTONS.iter().find(|b|inside(e.at,b.1)){e.lines.push(tr(h,b.4));}
    }
    fn screen_draw(&self,h:&dyn ClientHost,e:&mut ScreenDrawEvent<'_>){
        let [x,y]=e.origin;let [w,t]=SIZE;
        e.draw.sprite(GUI,[0.,0.,w,t],[x,y,w,t],None);
        e.draw.text(&tr(h,"screen.sgjourney.transceiver"),[x+8.,y+6.],0xff191e2a,false);
        for &(_, [l,top,w,hgt], [u,v], name,_) in BUTTONS{
            e.draw.sprite(WIDGETS,[u,v+hgt,w,hgt],[x+l,y+top,w,hgt],None);
            let caption=tr(h,name);
            if !caption.is_empty(){e.draw.text(&caption,[x+l+(w-e.draw.text_width(&caption))/2.,y+top+(hgt-8.)/2.],0xffffffff,true);}
        }
        if let Some(code)=Code::from_words(e.data){
            let freq=tr(h,"screen.sgjourney.gdo.frequency");
            use mod_api::client::hud_layout::PoseOp;
            let mut ops=vec![GuiDraw::Push(vec![PoseOp::Translate(x,y),PoseOp::Scale(SCALE[0],SCALE[1])])];
            for ([x,y],text) in LABELS.into_iter().zip([code.idc,format!("{freq}:{}",if code.editing{" #"}else{""}),code.freq.to_string()]){
                ops.push(GuiDraw::Text{text:Text::literal(text),x,y,color:LABEL_COLOR,shadow:false});
            }
            ops.push(GuiDraw::Pop);
            let _=e.draw.gui_paint(&ops);
        }
    }
}

fn menu(h:&dyn ClientHost)->Option<MenuRef>{
    let m=h.local_player()?.container_menu(h)?;
    (m.kind(h)??==MENU).then_some(m)
}
pub(crate) fn key(h:&dyn ClientHost,e:&mut ScreenKeyPressedPreEvent<'_>)->Flow{
    let Some(m)=menu(h)else{return Flow::Continue};
    let key=e.key.strip_prefix("key.keyboard.").unwrap_or(e.key);
    let Some(&(_,id))=KEY_ACTIONS.iter().find(|(binding,_)|*binding==key) else {return Flow::Continue};
    KEYS.lock().unwrap().push((m,id));Flow::Cancel
}
pub(crate) fn client_tick(h:&mut dyn ClientHost){
    let keys=std::mem::take(&mut *KEYS.lock().unwrap());
    if keys.is_empty(){return}
    if let Some(m)=menu(h){for (window,id) in keys{if window==m{m.click_button(h,id);}}}
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keypad_and_menu_keep_leading_zeroes_and_the_full_frequency() {
        let mut code = Code::default();
        for digit in [0, 0, 1, 2] {
            code.edit(digit);
        }
        code.edit(11);
        for digit in i32::MAX.to_string().bytes() {
            code.edit(i32::from(digit - b'0'));
        }
        code.edit(9);
        assert_eq!(code.freq, i32::MAX);
        assert_eq!(code.idc, "0012");
        assert_eq!(Code::from_words(&code.words()), Some(code));
    }

    #[test]
    fn original_chunk_window_includes_both_edges_at_negative_coordinates() {
        assert_eq!(range(-1, 17).collect::<Vec<_>>(), [-3, -2, -1, 0, 1]);
        assert_eq!(range(-16, 0).collect::<Vec<_>>(), [-1]);
        assert_eq!(range(16, 16).collect::<Vec<_>>(), [0, 1, 2]);
    }
}

