//! These gate families share Java's WormholeModel; the idle ring stays in the block model.
use super::*;
use crate::dial_animation::{DialAnimation, Disconnect};
use crate::milky_way_generated::{WORMHOLE_RADIUS, KAWOOSH_DURATION, FULL_LIGHT, WORMHOLE_LIGHT};

#[path="universe_motion.rs"]
pub(crate) mod universe_motion;
#[path="stop_motion.rs"]
pub(crate) mod stop_motion;
use stop_motion::StopProfile;
use universe_motion::{UniverseMotion,Action};

type Mesh=(&'static [crate::milky_way_generated::Face],&'static [crate::milky_way_generated::Face],&'static [crate::milky_way_generated::Face]);
pub(super) struct PortalSpec {
    rear:Option<(super::client_views::Setting,Mesh)>,
    glyphs:Option<FamilyGlyphs>,
    stock_glyphs:&'static [(&'static str,&'static str,&'static [&'static str])],
    stationary:bool,
    other_surface:Option<&'static super::client_views::Surface>,
    stop:Option<StopProfile>,
    universe:Option<&'static UniverseMotion>,
    pub(super) base: &'static str,
    pub(super) center: [f64;2],
    pub(super) limit: usize,
    shift: [f32;3],
    delay: i64,
    mw_delay: i64,
    phases: usize,
    skips: &'static [(usize,usize)],
    sounds: &'static [&'static str;5],
    rotation: &'static [Option<&'static str>;3],
    unstable_close:[&'static [&'static str];2],
    unstable:[(&'static [&'static str],f64);2],
    front: &'static [&'static str],
    back: &'static [&'static str],
    kawoosh: [(&'static [&'static str], f64); 2],
    front_rate: f64,
    back_rate: f64,
    closing: [&'static [&'static str];2],
    dynamic: Option<(&'static [crate::milky_way_generated::Face], &'static [crate::milky_way_generated::Face], &'static [crate::milky_way_generated::Face])>,
    live_unlit: [Option<dial_animation::LiveUnlitAtlas>; 2],
}
include!("family_portals_generated.rs");
struct FamilyGlyphs {
    pegasus_boot: Option<i32>,
    positions: &'static [[[f32;3];4]], styles: &'static [(u32,bool,bool)],
    defaults:[(&'static str,bool);2], sprite:fn(&str)->Option<&'static str>,
}
impl FamilyGlyphs {
    fn draw(&self,draw:&mut dyn mod_api::BlockEntityDrawContext,data:&Compound,active:bool,anim:Option<&DialAnimation>,angle:f32,stop_motion:bool,unique:bool,stock:Option<&str>){
        let server_id=variants::selected(data);
        let (overrides,changed_styles)=variants::reload::visuals(stock,&server_id);
        let styles=changed_styles.as_deref().unwrap_or(self.styles);
        let names:[String;2]=std::array::from_fn(|i|{
            let (base,permanent)=self.defaults[i];
            let (fallback,permanent)=overrides.as_ref().map_or((base,permanent), |ids| match &ids[i] {
                Some(id)=>(id.as_str(),true), None=>(variants::reload::UNIVERSAL[i],false),
            });
            if !permanent && let Some(mod_api::Tag::String(id))=data.get(&["point_of_origin","symbols"][i].into()){
                let name=id.to_string_lossy();if !name.is_empty(){return name}
            }
            fallback.into()
        });
        let address=if let Some(mod_api::Tag::IntArray(a))=data.get(&"encoded_symbols".into()){a.as_slice()}else{&[]};
        let pegasus=self.pegasus_boot;
        let time=draw.game_time();
        let stored=|k:&str| match data.get(&k.into()){Some(mod_api::Tag::IntArray(v))=>v.as_slice(),_=>&[]};
        let number=|k:&str| match data.get(&k.into()){Some(mod_api::Tag::Int(n))=>*n,_=>0};
        let outgoing=anim.is_some_and(|a|a.outgoing());
        let established=anim.is_some_and(|a|time>=a.ready_at());
        let buffer=stored("address_buffer");
        let lights=stored("engaged_chevrons");
        let current=number("current_symbol");
        let digit=number("symbol_buffer").max(0) as usize;
        let outgoing_address:Vec<i32>=if pegasus.is_some() && (outgoing || !buffer.is_empty()){anim.map_or_else(||address.to_vec(),|a|a.visual_symbols().iter().copied().map(i32::from).collect())}else{Vec::new()};
        let light=draw.light();
        draw.push();draw.rotate_about([0.,0.,1.],if pegasus.is_some(){0.}else{angle},[0.;3]);
        for (index,quad) in self.positions.iter().enumerate(){
            use crate::gate_variant_rules::GateVariantRules as Rules;
            let location=index as i32;
            let mut glyph=location;
            let idx=if let Some(speed)=pegasus {
                if active && !outgoing{
                    let elapsed=anim.map_or(0,|a|time.saturating_sub(a.started_at()).clamp(0,i64::from(i32::MAX)) as i32);
                    let boundary=Rules::pegasus_boot_progress(elapsed,speed).unwrap_or(0).saturating_add(1);
                    if established{6}else if index==0{7}else if Rules::pegasus_boot_encoded(location,boundary){5}else{7}
                }else if outgoing || !buffer.is_empty(){
                    let ordinal=outgoing_address.iter().filter(|&&n|n!=0).enumerate().find(|(i,_)|{
                        lights.get(*i).copied().or_else(||manual::default_chevron(*i))
                            .is_some_and(|c|Rules::pegasus_chevron_position(c)==location)
                    });
                    if let Some((_,&locked))=ordinal{
                        glyph=locked;
                        if !active && current==location && digit<buffer.len(){8}else if active{3}else{1}
                    }else if !active && current==location && digit<buffer.len(){
                        glyph=buffer[digit];8
                    }else if index==0 && outgoing_address.contains(&0){
                        if active{3}else{1}
                    }else if active{4}else{2}
                }else{0}
            }else{
                let encoded=if active{anim.is_some_and(|a|a.visual_symbols().contains(&(glyph as u8)))}else{address.contains(&glyph)};
                Rules::glyph_style(active,outgoing,established,!address.is_empty() || stop_motion && (current!=0 || !buffer.is_empty()),encoded) as usize
            };
            let idx=if stop_motion && self.pegasus_boot.is_none() && !active && digit<buffer.len() && current==location{7}
            else if !stop_motion && self.styles.len()==8 && manual::raised_symbol(data,super::BASE)
                .is_some_and(|symbol|crate::gate_variant_rules::GateVariantRules::encoding_glyph(true,symbol,glyph)){7}else{idx};
            let (tint,glow,visible)=styles[idx];
            if !visible{continue}
            let Some(sprite)=crate::gravers::engraving::gate_glyph(&names[0],&names[1],glyph,unique).and_then(self.sprite)else{continue};
            // Pegasus's idle, booting and normal incoming bulk passes always use MAX_LIGHT.
            let bright=glow || pegasus.is_some() && index!=0 && (!outgoing && (buffer.is_empty() || active));
            if bright{draw.set_light(FULL_LIGHT);}
            let _=draw.quad(sprite,*quad,[0.,0.,16.,16.],tint);
            if bright{draw.set_light(light);}
        }
        draw.pop();
    }
}
#[derive(Clone,Copy)]
pub(crate) struct FrameSheet{pub(crate) sprites:&'static [&'static str],pub(crate) rate:f64}
impl FrameSheet{
    pub(crate) fn sprite(self,tick:f64)->&'static str{self.sprites[((tick*self.rate).floor() as i64).rem_euclid(self.sprites.len() as i64) as usize]}
}
pub(crate) struct Vortex{
    points:&'static [&'static [[f32;3]]],depths:&'static [&'static [[f32;2]]],thresholds:&'static [i16],
    distortion:f32,interval:f32,clip:f32,sheets:[FrameSheet;2],
}
impl Vortex{
    pub(crate) fn draw(&self,draw:&mut dyn mod_api::BlockEntityDrawContext,tick:i64,opened:i64,iris:i16){
        if opened<=0{return}
        let stage=(opened as usize).min(self.depths.len()-1);
        let sides=self.points[0].len();let bands=self.points.len()-1;
        let texture_tick=tick as f64+f64::from(draw.partial());
        let [front,back]=self.sheets.map(|s|s.sprite(texture_tick));
        let vertex=|layer:usize,j:usize|{
            let [x,y,offset]=self.points[layer][j%sides];
            let [mul,add]=self.depths[stage][layer];
            let z=(offset*tick as f32*self.interval).sin()*self.distortion*mul+add;
            let shielded=layer>0 && iris>=self.thresholds[layer-1];
            [x,y,if shielded{z.min(self.clip)}else{z}]
        };
        for i in 0..bands{for j in 0..sides{
            let a=vertex(i+1,j);let b=vertex(i+1,j+1);let c=vertex(i,j+1);let d=vertex(i,j);
            let (x,y)=(16.*j as f32/sides as f32,16.*i as f32/bands as f32);
            let (x1,y1)=(16.*(j+1) as f32/sides as f32,16.*(i+1) as f32/bands as f32);
            let _=draw.quad(front,[a,b,c,d],[x,y,x1,y1],0xffffff);
            let _=draw.quad(back,[d,c,b,a],[x1,y,x,y1],0xffffff);
        }}
    }
}
pub(crate) struct Film{
    pub(crate) vortex:&'static Vortex,
    pub(crate) stable:[FrameSheet;2],pub(crate) unstable:[FrameSheet;2],pub(crate) kawoosh:[FrameSheet;2],
    pub(crate) events:&'static [&'static str;5],pub(crate) rotation:&'static [Option<&'static str>;3],pub(crate) cues:[[&'static str;9];4],
}
pub(crate) struct GateBody{
    pub(crate) film:&'static Film,
    pub(crate) other:&'static Film,
    pub(crate) shell:&'static [crate::milky_way_generated::Face],
    pub(crate) ring:&'static [crate::milky_way_generated::Face],
    pub(crate) recovery:&'static [crate::milky_way_generated::Face],
}
pub(crate) fn milky_body(data:&Compound)->Option<&'static GateBody>{
    milky_glyphs::body(&variants::selected(data))
}
pub(crate) fn baked_film(id:&str)->Option<&'static GateBody>{milky_glyphs::body(id)}
pub(crate) fn film_surface(data:&Compound)->Option<&'static GateBody>{
    use variants::reload::surface::{self,Target};
    let selected=variants::selected(data);
    match surface::target(&selected) {
        Some(Target::Stock)=>None,
        Some(Target::Film(donor))=>baked_film(donor),
        None=>baked_film(&selected),
    }
}
#[derive(Clone,Copy)]
pub(crate) struct MovieChevrons {
    mesh:&'static [&'static [crate::milky_way_generated::Face];16],
    locking:bool,
}
pub(crate) struct MoviePose {
    shape:MovieChevrons,options:[bool;2],connected:bool,raised:bool,at_end:bool,last_selected:Option<i32>,complete:bool,
}
impl MoviePose {
    pub(crate) fn faces(&self,index:usize,encoded:bool)->(&'static [crate::milky_way_generated::Face],bool){
        use crate::gate_variant_rules::GateVariantRules as Rules;
        let primary=index==0;
        let raised=if primary{
            Rules::primary_chevron_open(self.shape.locking,self.options[0],self.connected,self.raised)
        }else{
            self.shape.locking&&Rules::movie_side_open(self.connected,encoded,self.raised,self.at_end,self.last_selected==Some(index as i32))
        };
        let lowered=if primary{raised}else{self.shape.locking&&Rules::movie_side_lowered(raised,self.options[1],encoded)};
        let lit=if primary&&self.shape.locking&&!self.connected{self.complete}else{encoded};
        let selector=(usize::from(primary)<<3)|(usize::from(raised)<<2)|(usize::from(lowered)<<1)|usize::from(lit);
        (self.shape.mesh[selector],lit)
    }
}
pub(crate) fn has_locking_mesh(id:&str)->bool{milky_glyphs::locking_mesh(id).is_some()}
fn chosen_shape(server:&str,rear:bool,setting:bool,overrides:Option<[Option<bool>;2]>)->Option<MovieChevrons>{
    let (original,geometry)=milky_glyphs::model_choice(server,rear)?;
    let [primary,locking]=overrides.unwrap_or(original).map(|flag|flag.unwrap_or(setting));
    let shape=geometry[usize::from(primary)];
    // With both switches off, the original renderer uses normal chevrons.
    // A pre-baked alternate back casing can still move under the manual encode.
    if !primary && !locking && milky_glyphs::movie(server).is_none(){return None}
    Some(MovieChevrons{locking,..*shape})
}
fn effective_lock(host:&dyn ClientHost,data:&Compound,rear:bool)->Option<MovieChevrons>{
    let server=variants::selected(data);
    chosen_shape(&server,rear,super::client_views::movie_model(host),variants::reload::model_flags(&server))
}
pub(super) fn movie_selectable(host:&dyn ClientHost,data:&Compound,rear:bool)->bool{
    effective_lock(host,data,rear).is_some()
}
pub(crate) fn movie_pose(host:&dyn ClientHost,data:&Compound,rear:bool,connected:bool,lights:u16)->Option<MoviePose>{
    let shape=effective_lock(host,data,rear)?;
    let symbols=match data.get(&"address".into()){Some(mod_api::Tag::IntArray(a))=>a.as_slice(),_=>&[]};
    let physical=manual::raised_symbol(data,super::BASE);
    let complete=symbols.contains(&0)||symbols.len()>=crate::milky_way_generated::CHEVRON_COUNT;
    let count=(lights & !1).count_ones() as usize;
    let next=if physical.is_some()&&physical==symbols.last().copied(){count}else{count+1};
    let last_selected=next.checked_sub(1).and_then(|index|{
        if let Some(mod_api::Tag::IntArray(order))=data.get(&"engaged_chevrons".into()){order.get(index).copied()}
        else{manual::default_chevron(index)}
    });
    Some(MoviePose{shape,options:super::client_views::movie_settings(host),connected,raised:physical.is_some(),at_end:physical==Some(0)||complete,last_selected,complete})
}
mod milky_glyphs{use super::FamilyGlyphs;include!("milky_variants_generated.rs");}
pub(super) fn switchable_milky_symbols(data:&Compound)->bool{
    let profile=milky_glyphs::select(&variants::selected(data));
    let (fallback,permanent)=profile.defaults[1];
    if !permanent && let Some(mod_api::Tag::String(id))=data.get(&"symbols".into()){
        let id=id.to_string_lossy();
        if !id.is_empty(){return crate::gravers::engraving::switchable(&id)}
    }
    crate::gravers::engraving::switchable(fallback)
}
pub(crate) fn draw_milky_glyphs(host:&dyn ClientHost,draw:&mut dyn mod_api::BlockEntityDrawContext,data:&Compound,connected:bool,angle:f32){
    let id=variants::selected(data);
    let spec=milky_glyphs::select(&id);
    let anim=DialAnimation::from_nbt(data);
    spec.draw(draw,data,connected,anim.as_ref(),angle,false,super::client_views::unique_symbols(host),None);
}
fn alternate(base:&str,variant:&str)->Option<&'static PortalSpec>{
    ALTERNATES.iter().find(|(id,p)|*id==variant&&p.base==base).map(|(_,p)|p)
}
pub(super) fn skin<'a>(base:&str,variant:&'a str)->&'a str{
    alternate(base,variant).and_then(|_|variant.split_once(':')).map_or("stock",|(_,v)|v)
}
pub(super) fn lock_sound(base:&str,nbt:&Compound)->Option<&'static str>{
    alternate(base,&variants::selected(nbt)).map(|p|p.sounds[3])
}
pub(super) fn stock_glyph_profile(id:&str)->Option<(&'static str,&'static str,&'static [&'static str])>{
    PROFILES.iter().flat_map(|spec|spec.stock_glyphs.iter().copied()).find(|row|row.0==id)
}
pub(super) fn profile(id:&str)->Option<&'static PortalSpec> {
    PROFILES.iter().find(|p|p.base==id)
}
pub(crate) fn reset_rotation(base:&str)->Option<i32>{profile(base)?.universe.map(|p|p.reset)}
pub(crate) fn has_buffer(base:&str)->bool{profile(base).is_some_and(|p|p.universe.is_some()||p.stop.is_some())}
pub(crate) fn buffer_action(length:usize,origin:bool,valid:bool,encoded:usize,armed:bool)->Option<Action>{
    PROFILES.iter().find_map(|p|p.universe).map(|u|(u.center)(length,origin,valid,encoded,armed))
}
pub(crate) fn stop_buffer(base:&str)->bool{profile(base).is_some_and(|p|p.stop.is_some())}
pub(crate) fn map_buffer_symbol(base:&str,nbt:&Compound,button:i32)->Option<i32>{
    let p=profile(base)?;let count=p.stop.map(|s|s.count).or_else(||p.universe.map(|u|u.count))?;
    if !(0..count).contains(&button){return None}
    if let Some(mod_api::Tag::IntArray(map))=nbt.get(&"symbol_map".into()){
        map.get(button as usize).copied()
    }else{Some(button)}
}
pub(crate) fn delay(receiver:&str) -> i64 {
    profile(receiver).map_or_else(||PROFILES[0].mw_delay,|p|p.delay)
}
pub(crate) fn incoming_locks(elapsed:f32,delay:i64,length:usize)->usize {
    let original=&PROFILES[0];
    let phase=((elapsed.max(0.) * original.phases as f32 / delay as f32).floor() as usize).min(original.phases);
    (1..=phase).filter(|step|!original.skips.iter().any(|&(skip,min)|skip==*step && length<min)).count().min(length)
}
fn tick_universe(spec:&PortalSpec,now:Option<i64>,data:&mut Compound,active:bool)->bool{
    spec.universe.zip(now).is_some_and(|(u,time)|u.tick(data,time,active,spec.delay/spec.phases as i64))
}
fn idle_lights(nbt:&Compound)->u16{
    let Some(mod_api::Tag::IntArray(sequence))=nbt.get(&"address".into())else{return 0};
    let Ok(address)=crate::address::Address::from_symbols(sequence)else{return 0};
    let order=match nbt.get(&"engaged_chevrons".into()){Some(mod_api::Tag::IntArray(a))=>Some(a.as_slice()),_=>None};
    (0..address.regular_symbol_count()).fold(u16::from(address.has_point_of_origin_or_max_length()),|mask,i|{
        let pos=order.and_then(|a|a.get(i).copied()).or_else(||manual::default_chevron(i));
        if let Some(n @ 1..=8)=pos{mask|1<<n}else{mask}
    })
}
pub(super) fn register(registrar:&mut dyn Registrar,connections:Connections,registry:GateRegistry,audio:GateAudio) {
    for spec in PROFILES {
        let kind=registrar.block_entity_type(spec.base).blocks(&[spec.base]).build();
        if let Err(error)=registrar.block_entity_part(&kind, Receiver{spec,connections:connections.clone(),registry:registry.clone(),audio:audio.clone()}) {
            eprintln!("[StargateJourney] {} portal registration failed: {error:?}",spec.base);
        }
    }
}
struct Receiver { spec:&'static PortalSpec, connections:Connections, registry:GateRegistry, audio:GateAudio }
#[mod_api::horizon_part]
impl BlockPart for Receiver {}
#[mod_api::horizon_part]
impl BlockEntityPart for Receiver {
    fn on_chunk_unloaded(&self,side:mod_api::HostSide<'_>,event:&mut mod_api::OnChunkUnloadedEvent<'_>){
        if let mod_api::HostSide::Server(host)=side{manual::forget(host.dimension(),event.pos);}
    }
    fn block_entity_client_ticks(&self,_:&dyn ClientHost,event:&mut BlockEntityClientTicksEvent<'_>){ event.ticks=true; }
    fn block_entity_client_tick(&self,host:&mut dyn ClientHost,event:&mut BlockEntityClientTickEvent<'_>){
        let spec=alternate(self.spec.base,&variants::selected(&event.entity.nbt)).unwrap_or(self.spec);
        let Some(state)=host.block_state_string(event.state)else{return};
        let Some(f)=super::facing(&state)else{return};
        stability::tick(host,event.block_entity,event.pos,property(&state,"connected")==Some("true"),power::below_stable_energy(&event.entity.nbt));
        self.audio.tick(host,event.block_entity,event.pos,&event.entity.nbt,property(&state,"connected")==Some("true"),
                        f.center_with(event.pos,spec.center),Some((spec.sounds,spec.rotation,spec.closing.len(),spec.universe.map(|s|s.audio))));
    }
    fn block_entity_update_tag(&self,event:&mut BlockEntityUpdateTagEvent<'_>)->Option<Compound> {
        let mut tag=dial_animation::update_tag(&event.entity.nbt).unwrap_or_default();
        variants::sync(&event.entity.nbt,&mut tag);
        manual::update_tag(&event.entity.nbt,&mut tag);
        power::sync_stability(&event.entity.nbt,&mut tag);
        if self.spec.stationary{for key in ["current_symbol","engaged_chevrons"]{if let Some(v)=event.entity.nbt.get(&key.into()){tag.insert(key.into(),v.clone());}}}
        if self.spec.universe.is_some() || self.spec.stationary{universe_motion::synchronize(&event.entity.nbt,&mut tag);}
        (!tag.is_empty()).then_some(tag)
    }
    fn block_entity_ticks(&self,_:&dyn Host,event:&mut BlockEntityTicksEvent<'_>){ event.ticks=event.block==self.spec.base; }
    fn block_entity_tick(&self,host:&mut dyn ServerHost,event:&mut BlockEntityTickEvent<'_>) {
        let Some(level)=host.level(host.dimension()) else{return};
        if !ALTERNATES.is_empty() && ALTERNATES.iter().any(|(_,p)|p.base==self.spec.base){
            let value=variants::selected(&event.entity.nbt);let skin=skin(self.spec.base,&value);
            if level.block_state(host,event.pos).and_then(|s|host.block_state_string(s)).is_some_and(|s|property(&s,"skin").is_some_and(|v|v!=skin)){
                let _=host.set_block_property_with(event.pos,"skin",skin,3);
            }
        }
        if connected(host,level,event.pos) && !self.connections.contains(level.dimension_id(),event.pos) {
            let _=set_connected(host,level,event.pos,false);
        }
        if super::iris::tick(host,level,event.pos,&mut event.entity.nbt){
            *event.reply=BlockEntityTickReply::Changed;
        }
        if manual::tick(level.dimension_id(),event.pos,self.spec.base,&mut event.entity.nbt,connected(host,level,event.pos)){
            *event.reply=BlockEntityTickReply::Changed;
        }
        let encoded_before=universe_motion::integer(&event.entity.nbt,universe_motion::ENCODED).unwrap_or(0);
        let active=connected(host,level,event.pos);
        let changed=self.spec.stop.is_some_and(|s|s.tick(&mut event.entity.nbt,active));
        if changed || tick_universe(self.spec,level.game_time(host),&mut event.entity.nbt,active) {

            if universe_motion::integer(&event.entity.nbt,universe_motion::ENCODED).is_some_and(|n|n>encoded_before)
                && let Some(frame)=level.block_state(host,event.pos).and_then(|state|host.block_state_string(state)).and_then(|s|super::facing(&s)){
                let _=level.play_sound(host,self.spec.sounds[3],frame.center_with(event.pos,self.spec.center),
                    mod_api::SoundSource::Blocks,crate::milky_way_generated::CHEVRON_VOLUME,1.);
            }
            *event.reply=BlockEntityTickReply::Changed;
        }
        let settled=self.spec.stop.is_some() && !changed;
        // Java arms on the last encode and calls engageStargate on the following tick.
        if self.spec.universe.is_some() || settled{crate::dhd::universe_keypad::ready(level.dimension_id(),event.pos,&event.entity.nbt);}
        if self.registry.remember(host,level,event.pos,&mut event.entity.nbt){*event.reply=BlockEntityTickReply::Changed;}
    }
    fn block_entity_render_bounding_box(&self,_:&dyn ClientHost,event:&mut BlockEntityRenderBoundingBoxEvent<'_>) {
        let reach=(dial_animation::kawoosh_reach()+WORMHOLE_RADIUS+4.).ceil();
        *event.bounds=[-reach,-reach,-reach,reach,reach,reach];
    }
    fn block_entity_submit(&self,host:&dyn ClientHost,event:&mut BlockEntitySubmitEvent<'_>) {
        let spec=alternate(self.spec.base,&variants::selected(&event.entity.nbt)).unwrap_or(self.spec);
        let Some(state)=host.block_state_string(event.state)else{return};
        let Some(facing)=super::facing(&state)else{return};
        let assembled=property(&state,"assembled")==Some("true");
        let reverse=spec.rear.is_some_and(|(opt,_)|super::client_views::reversed(host,opt));
        if spec.rear.is_some(){
            super::client_views::casing(event.draw,spec.base,facing,assembled,reverse);
        }
        if !assembled{return}
        let draw=&mut *event.draw;
        let tick=draw.game_time();
        let active=property(&state,"connected")==Some("true");
        let anim=DialAnimation::from_nbt(&event.entity.nbt);
        let opening=anim.as_ref().filter(|a|a.shows_kawoosh()).map(DialAnimation::kawoosh_at);
        let closing=Disconnect::from_nbt(&event.entity.nbt).and_then(|d|
            d.show_horizon.then(||tick.checked_sub(d.started)?.try_into().ok()).flatten()
        ).filter(|&i: &usize| i < spec.closing[0].len());
        if event.entity.nbt.contains_key(&super::iris::source::IRIS_INVENTORY.into()) {
            draw.push();
            draw.translate(facing.center_with([0;3],spec.center).map(|x|x as f32));
            draw.rotate_about([0.,1.,0.],facing.model_rotation(),[0.;3]);
            draw.rotate_about([1.,0.,0.],facing.tilt(),[0.;3]);
            let partial=draw.partial();
            super::iris::draw_family(draw,&event.entity.nbt,partial,spec.base);
            draw.pop();
        }
        let classic=manual::dynamic_idle(spec.base);
        let mut at=facing.center_with([0;3],spec.center).map(|v|v as f32);
        let shift=match facing.orientation(){"upward"=>spec.shift[1],"downward"=>spec.shift[2],_=>spec.shift[0]};
        let axis=match facing.name(){"north"=>[0.,0.,-1.],"south"=>[0.,0.,1.],"west"=>[-1.,0.,0.],_=>[1.,0.,0.]};
        for i in 0..3 {at[i]+=axis[i]*shift;}
        draw.push();
        draw.translate(at);
        draw.rotate_about([0.,1.,0.],facing.model_rotation(),[0.;3]);
        draw.rotate_about([1.,0.,0.],facing.tilt(),[0.;3]);
        if let Some(universe)=spec.universe {
            universe.draw(draw,&event.entity.nbt,active,super::client_views::unique_symbols(host),super::client_views::universe_front(host));
            if !active && closing.is_none(){draw.pop();return}
        }
        if let Some((ring,chevron,lit))=if reverse{spec.rear.map(|(_,mesh)|mesh)}else{spec.dynamic}{
            let data=&event.entity.nbt;
            let angle=if classic && !active{manual::pose(data,spec.base,draw.partial()).map_or(0.,|p|p.0)}
                else if spec.stationary{0.}else{dial_animation::ring_angle(draw,anim.as_ref())};
            let lights=if active{dial_animation::lit_mask(draw,anim.as_ref())}else{idle_lights(data)};
            dial_animation::draw_parts(draw,angle,lights,ring,chevron,lit,spec.live_unlit[usize::from(reverse)]);
            if let Some(glyphs)=&spec.glyphs{
                let stock=spec.stock_glyphs.get(usize::from(reverse)).map(|p|p.0);
                glyphs.draw(draw,data,active,anim.as_ref(),angle,spec.stationary,super::client_views::unique_symbols(host),stock);
            }
            if !active && closing.is_none(){draw.pop();return}
        }
        if active && opening.is_some_and(|t|tick<t){draw.pop();return}
        let other=if super::client_views::alternate(host){spec.other_surface}else{None};
        let previous=draw.light();
        draw.set_light(WORMHOLE_LIGHT);
        if let Some(i)=closing.filter(|_|!active) {
            let unstable=stability::active(host,event.pos);
            if let Some(s)=other { s.closing(draw,i,unstable); }
            else if let Some([front,back])=dial_animation::closing_faces(i,spec.closing,unstable.then_some(spec.unstable_close)){
                dial_animation::draw_portal_faces(draw,front,back);
            }
        } else if let Some(t)=opening.filter(|&t| tick.saturating_sub(t)<KAWOOSH_DURATION) {
            let elapsed=tick.saturating_sub(t) as f32+draw.partial();
            dial_animation::draw_opening(draw, elapsed, other.map_or(spec.kawoosh, |s| s.kawoosh));
        } else {
            let time=anim.as_ref().map_or(tick,|a|tick.saturating_sub(a.started_at()));
            let [(fs,fr),(bs,br)]=if stability::active(host,event.pos){spec.unstable}
                else{[(spec.front,spec.front_rate),(spec.back,spec.back_rate)]};
            if let Some(s)=other{s.open(draw,time,stability::active(host,event.pos))}else{dial_animation::draw_portal_faces(draw,frame(fs,fr,time),frame(bs,br,time));}
        }
        draw.set_light(previous);
        draw.pop();
    }
}
fn frame(frames:&'static [&str],rate:f64,tick:i64)->&'static str {
    frames[((tick as f64*rate).floor() as i64).rem_euclid(frames.len() as i64) as usize]
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn promo_movie_locking_preserves_primary_and_raises_selected_secondary(){
        use crate::gate_variant_rules::GateVariantRules as Rules;
        let data=Compound::from([(variants::TAG.into(),mod_api::Tag::String("sgjourney:milky_way_promo".into()))]);
        assert!(milky_glyphs::movie(&variants::selected(&data)).is_some());
        assert!(!Rules::primary_chevron_open(true,false,true,true));
        assert!(Rules::movie_side_open(true,true,false,false,false));
        assert!(Rules::movie_side_open(false,false,true,false,true));
        assert!(!Rules::movie_side_open(false,false,true,true,true));
        assert!(Rules::movie_side_lowered(false,true,true));
    }

    #[test]
    fn transported_center_follows_original_entity_in_all_orientations(){
        let p=[15,68,16];
        for yaw in [0.,90.,180.,270.] {
            for pitch in [-90.,0.,90.] {
                let f=Facing::placement(yaw,pitch);
                let at=f.at(p,0,3);
                let c=f.center_with(p,profile("sgjourney:tollan_stargate").unwrap().center);
                assert_eq!(c,[f64::from(at[0])+0.5,f64::from(at[1])+if pitch==0.{0.}else{5./32.},f64::from(at[2])+0.5]);
            }
        }
    }
    #[test]
    fn both_sides_keep_the_original_dialed_gates_delay_after_nbt_sync(){
        let start=34_200;
        let symbols=&[1,2,3,4,5,6,0];
        for (target,ticks) in [("sgjourney:tollan_stargate",72),(super::super::BASE,108)]{
            assert_eq!(delay(target),ticks);
            for outgoing in [true,false] {
                let a=DialAnimation::new(start,symbols,outgoing).with_receiver_delay(Some(delay(target)));
                let synced=DialAnimation::from_nbt(&a.to_nbt()).unwrap();
                assert_eq!(synced.ready_at(),start+ticks+KAWOOSH_DURATION);
            }
        }
    }
    #[test]
    fn every_registered_family_has_portal_data_and_connects_in_both_roles() {
        assert_eq!(PROFILES.len(),5);
        let mut bases:Vec<_>=PROFILES.iter().map(|p|p.base).collect();
        bases.push(super::super::BASE);
        for p in PROFILES {
            assert!(p.limit>0 && p.delay>0 && !p.front.is_empty() && !p.back.is_empty() && !p.closing.is_empty());
            assert!(p.sounds.iter().all(|sound|!sound.is_empty()));
        }
        for &source in &bases {
            for &target in &bases {
                assert!(super::super::supports_portal(source) && super::super::supports_portal(target));
                let start=20;
                for outgoing in [false,true] {
                    let animation=DialAnimation::new(start,&[1,2,3,4,5,6,0],outgoing).with_receiver_delay(Some(delay(target)));
                    assert_eq!(animation.ready_at(),start+delay(target)+KAWOOSH_DURATION);
                }
            }
        }
        assert!(!super::super::supports_portal("sgjourney:unknown_stargate"));
        assert!(profile("sgjourney:classic_stargate").unwrap().dynamic.is_some());
    }

    #[test]
    fn incoming_skips_fourth_and_fifth_positions_for_short_addresses() {
        for len in [7,8,9] {
            let at=|step|incoming_locks((step*8) as f32,72,len);
            assert_eq!(at(0),0);
            assert_eq!(at(3),3);
            assert_eq!(at(4),3+usize::from(len>=8));
            assert_eq!(at(5),3+usize::from(len>=8)+usize::from(len>=9));
            assert_eq!(at(9),len);
        }
    }
    #[test]
    fn persisted_chevrons_follow_original_physical_order_and_point_of_origin(){
        let mut data=Compound::from([("address".into(),mod_api::Tag::IntArray(vec![5,8])),
            ("engaged_chevrons".into(),mod_api::Tag::IntArray(vec![7,3,1,2,4,5,6,8]))]);
        assert_eq!(idle_lights(&data),1<<7|1<<3);
        data.insert("address".into(),mod_api::Tag::IntArray(vec![5,8,0]));
        assert_eq!(idle_lights(&data),1|1<<7|1<<3);
        assert!(profile("sgjourney:pegasus_stargate").unwrap().stationary);
        assert!(profile("sgjourney:andromeda_stargate").unwrap().stationary);
        assert!(!profile("sgjourney:classic_stargate").unwrap().stationary);
    }
    #[test]
    fn independent_movie_options_select_the_original_primary_and_side_meshes(){
        let shape=milky_glyphs::movie("sgjourney:milky_way_movie").unwrap();
        for primary in [false,true] {
            for alternate in [false,true] {
                let pose=MoviePose{shape:*shape,options:[primary,alternate],connected:true,raised:false,
                    at_end:false,last_selected:None,complete:false};
                let (front,lit)=pose.faces(0,true);
                assert!(lit);
                assert!(std::ptr::eq(front,shape.mesh[if primary{15}else{9}]));
                let pose=MoviePose{connected:false,..pose};
                let (side,lit)=pose.faces(2,true);
                assert!(lit);
                assert!(std::ptr::eq(side,shape.mesh[if alternate{3}else{1}]));
            }
        }
    }
    #[test]
    fn original_film_uses_silent_primary_and_full_back_vortex(){
        let body=milky_glyphs::body("sgjourney:milky_way_movie").unwrap();
        assert!(milky_glyphs::body("sgjourney:milky_way_promo").is_none());
        let f=body.film;
        assert_eq!(f.cues[0][0],"sgjourney:empty");
        assert_eq!(f.cues[0][1],"sgjourney:movie_chevron_engage");
        assert_eq!(f.cues[3][1],"sgjourney:milky_way_chevron_encode");
        assert_ne!(f.stable[0].sprite(0.),f.unstable[0].sprite(0.));
        assert_eq!(f.vortex.sheets[0].sprite(0.),f.vortex.sheets[0].sprite(160.));
        assert_eq!(f.vortex.points[0].len(),36);
        assert!(f.vortex.depths.last().unwrap().last().unwrap()[1]< -1.);
        let rule=crate::gate_variant_rules::GateVariantRules::current_chevron;
        assert_eq!((rule(0,6,2),rule(4,6,4),rule(3,6,4)),(0,6,7));
    }
    #[test]
    fn animated_front_and_back_use_distinct_original_frames(){
        let original=profile("sgjourney:tollan_stargate").unwrap();
        assert_ne!(frame(original.front,1.,0),frame(original.back,1.,0));
        assert_ne!(frame(original.front,1.,0),frame(original.front,1.,1));
        assert_eq!(frame(original.front,1.,32),frame(original.front,1.,0));
    }
}


#[cfg(test)]mod locking_pack_tests{
    use super::*;
    #[test]fn missing_primary_and_locking_each_follow_the_actual_client_default(){
        for rear in [false,true]{
            assert!(chosen_shape("",rear,false,None).is_none());
            let movie=chosen_shape("",rear,true,None).unwrap();
            assert!(movie.locking);
            assert!(movie.mesh[8].len()>movie.mesh[0].len());
        }
        let id="sgjourney:milky_way_sg-1";
        assert!(chosen_shape(id,false,true,None).is_none());
        let locked=chosen_shape(id,false,true,Some([Some(false),None])).unwrap();
        let primary=chosen_shape(id,false,true,Some([None,Some(false)])).unwrap();
        assert!(locked.locking && !primary.locking);
        assert!(!std::ptr::eq(locked.mesh,primary.mesh));
        assert!(chosen_shape(id,false,false,Some([None,None])).is_none());
    }
    #[test]fn toggling_locking_preserves_original_material_and_primary_shape(){
        for id in ["sgjourney:milky_way_movie","sgjourney:milky_way_promo","sgjourney:milky_way_sg-1"]{
            let a=chosen_shape(id,false,false,Some([Some(true),Some(true)])).unwrap();
            let b=chosen_shape(id,false,false,Some([Some(true),Some(false)])).unwrap();
            assert!(a.locking && !b.locking);
            assert!(std::ptr::eq(a.mesh,b.mesh));
            let pose=|shape|MoviePose{shape,options:[true,true],connected:false,raised:true,at_end:false,last_selected:Some(1),complete:false};
            assert_ne!(pose(a).faces(1,true).0,pose(b).faces(1,true).0);
        }
        assert!(chosen_shape("sgjourney:milky_way_sg-1",false,false,None).is_none());
    }
}
