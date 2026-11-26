//! Per-client gate rendering settings in Horizon's Options > Mods.
use mod_api::{BlockEntityDrawContext,ClientHost,Registrar,SettingSpec};
use crate::dial_animation;
include!("client_gate_settings_generated.rs");

pub(super) fn register(registrar:&mut dyn Registrar){
    let dhd=crate::dhd_ui_generated::DHD_THEMES.iter().map(|theme|theme.layout);
    for (key,label,values,default,hint) in std::iter::once(crate::dhd_ui_generated::BUTTON_VIEW).chain(dhd){
        let _=registrar.register_setting(SettingSpec::choice(key,label,values,default).tooltip(hint));
    }
    for (key,label,hint,default) in [SHINY,MILKYWAY,PEGASUS,ANDROMEDA,MOVIE_PRIMARY,MOVIE_LOCKING,MOVIE_MODEL,UNIQUE_SYMBOLS,UNIVERSE_FRONT] {
        let _=registrar.register_setting(SettingSpec::toggle(key,label,default).tooltip(hint));
    }
}

pub(crate) fn alternate(host:&dyn ClientHost)->bool{
    host.setting_bool(SHINY.0).unwrap_or(SHINY.3)!=SHINY.3
}
type Frames=(&'static [&'static str],f64);
pub(crate) struct Surface{
    pub(crate) stable:[Frames;2],pub(crate) unstable:[Frames;2],
    pub(crate) kawoosh:[Frames;2],pub(crate) close:[&'static [&'static str];2],pub(crate) closing:[&'static [&'static str];2],
}
impl Surface{
    fn pair(sheets:[Frames;2],tick:f64)->[&'static str;2]{
        sheets.map(|(ids,rate)|ids[((tick*rate).floor() as i64).rem_euclid(ids.len() as i64) as usize])
    }
    pub(crate) fn open(&self,draw:&mut dyn BlockEntityDrawContext,tick:i64,unstable:bool){
        let [front,back]=Self::pair(if unstable{self.unstable}else{self.stable},tick as f64+f64::from(draw.partial()));
        dial_animation::draw_portal_faces(draw,front,back);
    }
    pub(crate) fn closing(&self,draw:&mut dyn BlockEntityDrawContext,tick:usize,unstable:bool)->bool{
        let Some([front,back]) = dial_animation::closing_faces(tick,self.close,unstable.then_some(self.closing)) else { return false };
        dial_animation::draw_portal_faces(draw,front,back);
        true
    }
}

pub(crate) type Setting=(&'static str,&'static str,&'static str,bool);
pub(super) fn reversed(host:&dyn ClientHost, setting:Setting)->bool{
    host.setting_bool(setting.0).unwrap_or(setting.3)!=setting.3
}
pub(super) fn rear_milky(host:&dyn ClientHost,data:&mod_api::Compound)->bool{
    super::variants::uses_defaults(data,super::BASE) && reversed(host,MILKYWAY)
}

include!("rear_cases_generated.rs");
static CASES:std::sync::Mutex<std::collections::BTreeMap<&'static str,mod_api::ModelRef>>=std::sync::Mutex::new(std::collections::BTreeMap::new());
pub(crate) fn standalone(event:&mut mod_api::StandaloneModelsEvent<'_>){
    event.models.extend(crate::milky_way_generated::STOCK_IDLE.map(str::to_owned));
    for (_,_,_,models,_) in MODELS { event.models.extend(models.iter().map(|key|key.to_string())); }
}
pub(crate) fn baked(host:&dyn ClientHost){
    let models=MODELS.iter().flat_map(|row|row.3).chain(crate::milky_way_generated::STOCK_IDLE).filter_map(|key|{
        let id=mod_api::Identifier::parse(key).ok()?;
        Some((key,host.render_assets().model(&id).ok()?))
    }).collect();
    *CASES.lock().unwrap_or_else(|e|e.into_inner())=models;
}
pub(super) fn casing(draw:&mut dyn BlockEntityDrawContext,base:&str,facing:super::Facing,assembled:bool,reverse:bool){
    let Some(row)=MODELS.iter().find(|r|r.0==base && r.1==facing.orientation() && r.2==assembled)else{return};
    let Some(model)=CASES.lock().unwrap_or_else(|e|e.into_inner()).get(row.3[usize::from(reverse)]).copied()else{return};
    let Some((_,yaw))=row.4.iter().find(|r|r.0==facing.name())else{return};
    draw.push();
    draw.rotate_about([0.,1.,0.],*yaw,[0.5,0.5,0.5]);
    let _=draw.terrain_model(model,mod_api::TerrainModelOptions::default());
    draw.pop();
}
pub(crate) fn idle(draw:&mut dyn BlockEntityDrawContext,rear:bool)->bool{
    let id=crate::milky_way_generated::STOCK_IDLE[usize::from(rear)];
    let model=CASES.lock().unwrap_or_else(|e|e.into_inner()).get(id).copied();
    model.is_some_and(|m|draw.terrain_model(m,mod_api::TerrainModelOptions::default()).is_ok())
}

pub(super) fn movie_settings(host:&dyn ClientHost)->[bool;2]{
    [MOVIE_PRIMARY,MOVIE_LOCKING].map(|(key,_,_,default)|host.setting_bool(key).unwrap_or(default))
}

pub(super) fn universe_front(host:&dyn ClientHost)->bool{
    host.setting_bool(UNIVERSE_FRONT.0).unwrap_or(UNIVERSE_FRONT.3)
}
pub(crate) fn unique_symbols(host:&dyn ClientHost)->bool{
    host.setting_bool(UNIQUE_SYMBOLS.0).unwrap_or(UNIQUE_SYMBOLS.3)
}

pub(super) fn movie_model(host:&dyn ClientHost)->bool{
    host.setting_bool(MOVIE_MODEL.0).unwrap_or(MOVIE_MODEL.3)
}
