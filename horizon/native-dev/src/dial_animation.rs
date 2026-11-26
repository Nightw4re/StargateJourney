use std::f32::consts::{PI, TAU};

use mod_api::{BlockEntityDrawContext, Compound, Tag};

use crate::milky_way_generated::{
    CHEVRON_ANGLE, CHEVRON_COUNT, CHEVRON_FACES, CHEVRON_ORDERS, CHEVRON_WAIT, DHD_SYMBOL_COUNT,
    DISCONNECT_FRAMES, DISCONNECT_BACK, FULL_LIGHT, WORMHOLE_LIGHT, Face, KAWOOSH_AMPLITUDE, KAWOOSH_DURATION, KAWOOSH,
    KAWOOSH_RINGS, KAWOOSH_SIDES, LIT_CHEVRON_FACES, RING_FACES, RING_ROTATION_UNITS, RING_STEP,
    SHELL_FACES, WORMHOLE_RADIUS, WORMHOLE_SOUND_LEAD,
};

const ANIMATION_TAG: &str = "sgjourney_dial_animation";
const DISCONNECT_TAG: &str = "sgjourney_disconnect_animation";
const RING_AXIS: [f32; 3] = [0., 0., 1.];
const FULL_SPRITE: [f32; 4] = [0., 0., 16., 16.];
const WHITE: u32 = 0xFFFFFF;
const PREFIX: &str = "java_locked_prefix";

pub(crate) fn has_native_record(nbt: &Compound) -> bool {
    [ANIMATION_TAG, DISCONNECT_TAG].iter().any(|key|nbt.contains_key(&(*key).into()))
}

pub(crate) fn clear_native_record(nbt: &mut Compound) {
    for key in [ANIMATION_TAG, DISCONNECT_TAG] {
        nbt.remove(&key.into());
    }
}

pub(crate) fn update_tag(nbt: &Compound) -> Option<Compound> {
    let mut tag = Compound::new();
    for key in [ANIMATION_TAG, DISCONNECT_TAG] {
        if let Some(value) = nbt.get(&key.into()) {
            tag.insert(key.into(), value.clone());
        }
    }
    // Old native tokens saved the complete display address; the Java entity kept its physical prefix.
    if let Some(Tag::Compound(data)) = tag.get_mut(&ANIMATION_TAG.into())
        && data.contains_key(&"java_opened_at".into()) && !data.contains_key(&PREFIX.into())
        && let Some(length)=DialAnimation::from_nbt(nbt).and_then(|a|a.restored_prefix)
    {
        data.insert(PREFIX.into(),Tag::Byte(length as i8));
    }
    (!tag.is_empty()).then_some(tag)
}

pub(crate) struct Disconnect {
    pub(crate) started: i64,
    pub(crate) show_horizon: bool,
}

impl Disconnect {
    pub(crate) fn from_nbt(nbt: &Compound) -> Option<Self> {
        let Tag::Compound(data) = nbt.get(&DISCONNECT_TAG.into())? else { return None };
        let Tag::Long(started) = data.get(&"started".into())? else { return None };
        let Tag::Byte(show_horizon) = data.get(&"show_horizon".into())? else { return None };
        Some(Self { started: *started, show_horizon: *show_horizon != 0 })
    }

    pub(crate) fn active_at(&self, tick: i64) -> bool {
        self.frame_index(tick).is_some()
    }

    fn frame_index(&self, tick: i64) -> Option<usize> {
        let elapsed = usize::try_from(tick.checked_sub(self.started)?).ok()?;
        (elapsed < DISCONNECT_FRAMES.len()).then_some(elapsed)
    }
}

pub(crate) fn disconnect_tag(started: Option<i64>, show_horizon: bool) -> Compound {
    let closing = started.map_or(Tag::Byte(0), |started| Tag::Compound(Compound::from([
        ("started".into(), Tag::Long(started)),
        ("show_horizon".into(), Tag::Byte(show_horizon as i8)),
    ])));
    Compound::from([(ANIMATION_TAG.into(), Tag::Byte(0)), (DISCONNECT_TAG.into(), closing)])
}

pub(crate) struct DialAnimation {
    started: i64,
    symbols: Vec<u8>,
    outgoing: bool,
    receiver_delay: Option<i64>,
    handheld: Option<bool>,
    sender_encoded: bool,
    restored_open: Option<i64>,
    restored_prefix: Option<usize>,
    imported_opening: Option<(i64, i64)>,
}

impl DialAnimation {
    pub(crate) fn new(started: i64, symbols: &[u8], outgoing: bool) -> Self {
        Self { started, symbols: symbols.to_vec(), outgoing, receiver_delay:None, handheld:None, sender_encoded:false, restored_open:None, restored_prefix:None, imported_opening:None }
    }

    pub(crate) fn from_nbt(nbt: &Compound) -> Option<Self> {
        let Tag::Compound(data) = nbt.get(&ANIMATION_TAG.into())? else { return None };
        let Tag::Long(started) = data.get(&"started".into())? else { return None };
        let Tag::Byte(outgoing) = data.get(&"outgoing".into())? else { return None };
        let Tag::List(symbols) = data.get(&"symbols".into())? else { return None };
        if !(7..=CHEVRON_COUNT).contains(&symbols.len()) {
            return None;
        }
        let symbols = symbols.iter().map(|tag| {
            let Tag::Int(value) = tag else { return None };
            let symbol = u8::try_from(*value).ok()?;
            (symbol <= crate::address::MAX_SYMBOL).then_some(symbol)
        }).collect::<Option<Vec<_>>>()?;
        let receiver_delay=match data.get(&"receiver_delay".into()) {Some(Tag::Long(t)) if *t>0=>Some(*t),_=>None};
        let handheld=match data.get(&"auto_dialer".into()){Some(Tag::Byte(b))=>Some(*b!=0),_=>None};
        let sender_encoded=matches!(data.get(&"sender_encoded".into()),Some(Tag::Byte(n)) if *n!=0);
        let restored_open=match data.get(&"java_opened_at".into()){Some(Tag::Long(n)) if n>=started=>Some(*n),_=>None};
        let imported_opening = match (data.get(&"java_travel_after".into()), data.get(&"java_kawoosh_started".into())) {
            (Some(Tag::Long(travel)), Some(Tag::Long(kawoosh))) if travel >= started && kawoosh >= started =>
                Some((*travel, *kawoosh)),
            (None, None) => None,
            _ => return None,
        };
        let settled_receiver=restored_open.is_some() && *outgoing==0 && imported_opening.is_none();
        let restored_prefix=match data.get(&PREFIX.into()) {
            Some(Tag::Byte(length)) if settled_receiver && *length>=0 && (*length as usize)<symbols.len()=>Some(*length as usize),
            Some(_)=>return None,
            None if settled_receiver=>match nbt.get(&crate::milky_way_generated::GATE_ENCODED_TAG.into()) {
                Some(Tag::IntArray(raw)) if raw.len()<symbols.len()
                    && raw.iter().copied().eq(symbols.iter().take(raw.len()).copied().map(i32::from))=>Some(raw.len()),
                _=>None,
            },
            None=>None,
        };
        Some(Self { started: *started, symbols, outgoing: *outgoing != 0, receiver_delay,
                    handheld, sender_encoded, restored_open, restored_prefix, imported_opening })
    }

    pub(crate) fn to_nbt(&self) -> Compound {
        let mut data = Compound::from([
            ("started".into(), Tag::Long(self.started)),
            ("outgoing".into(), Tag::Byte(self.outgoing as i8)),
            ("symbols".into(), Tag::List(self.symbols.iter().map(|&s| Tag::Int(i32::from(s))).collect())),
        ]);
        if let Some(opened)=self.restored_open{data.insert("java_opened_at".into(),Tag::Long(opened));}
        if let Some((travel, kawoosh)) = self.imported_opening {
            data.insert("java_travel_after".into(), Tag::Long(travel));
            data.insert("java_kawoosh_started".into(), Tag::Long(kawoosh));
        }
        if let Some(n)=self.restored_prefix{data.insert(PREFIX.into(),Tag::Byte(n as i8));}
        if self.sender_encoded{data.insert("sender_encoded".into(),Tag::Byte(1));}
        if let Some(value)=self.handheld{data.insert("auto_dialer".into(),Tag::Byte(value as i8));}
        if let Some(t)=self.receiver_delay {data.insert("receiver_delay".into(),Tag::Long(t));}
        Compound::from([(ANIMATION_TAG.into(), Tag::Compound(data)), (DISCONNECT_TAG.into(), Tag::Byte(0))])
    }

    pub(crate) fn already_open(mut self, opened:i64)->Self{self.restored_open=Some(opened);self}

    pub(crate) fn with_settled_prefix(mut self, length:usize) -> Option<Self> {
        if self.restored_open.is_none() || self.outgoing || length>=self.symbols.len(){return None}
        self.restored_prefix=Some(length);
        Some(self)
    }
    pub(crate) fn visual_symbols(&self)->&[u8]{
        &self.symbols[..self.restored_prefix.unwrap_or(self.symbols.len())]
    }

    pub(crate) fn with_imported_opening(mut self, travel_after: i64, kawoosh_started: i64) -> Self {
        self.imported_opening = Some((travel_after, kawoosh_started));
        self
    }

    pub(crate) fn kawoosh_at(&self) -> i64 {
        self.imported_opening.map_or_else(|| self.ready_at().saturating_sub(KAWOOSH_DURATION), |(_, start)| start)
    }

    pub(crate) fn with_receiver_delay(mut self, delay: Option<i64>) -> Self {
        self.receiver_delay=delay;
        self
    }
    pub(crate) fn with_handheld(mut self,kawoosh:Option<bool>)->Self{self.handheld=kawoosh;
        if kawoosh==Some(false){self.receiver_delay=Some(crate::auto_dialer::FAST_RECEIVER_DELAY);}
        self}
    pub(crate) fn with_locked_sender(mut self,locked:bool)->Self{self.sender_encoded=locked;self}
    pub(crate) fn instant_outgoing(&self)->bool{(self.sender_encoded||self.handheld.is_some())&&self.outgoing}
    pub(crate) fn shows_kawoosh(&self)->bool{self.handheld!=Some(false)}
    fn dial_ticks(&self) -> i64 { self.steps().map(|step| step.spin_ticks + CHEVRON_WAIT).sum() }
    pub(crate) fn ready_at(&self) -> i64 {
        if let Some(opened)=self.restored_open{return opened}
        if let Some((travel, _)) = self.imported_opening { return travel; }
        if !self.shows_kawoosh(){return self.started}
        let dial_ticks=self.receiver_delay.unwrap_or_else(||self.dial_ticks());
        self.started.saturating_add(dial_ticks).saturating_add(KAWOOSH_DURATION)
    }

    pub(crate) fn started_at(&self) -> i64 {
        self.started
    }

    pub(crate) fn rotation_degrees(&self,tick:i64)->f32{
        self.pose(tick.saturating_sub(self.started) as f32).rotation
    }
    pub(crate) fn symbols(&self)->&[u8]{&self.symbols}

    pub(crate) fn outgoing(&self) -> bool {
        self.outgoing
    }

    pub(crate) fn opening_sound_at(&self) -> i64 {
        self.kawoosh_at().saturating_sub(WORMHOLE_SOUND_LEAD).max(self.started)
    }

    pub(crate) fn audio_frame(&self, tick: i64) -> AudioFrame {
        if tick < self.started {
            return AudioFrame::default();
        }
        let pose = self.pose(tick.saturating_sub(self.started) as f32);
        AudioFrame { spin: pose.spin, locks: pose.lit.count_ones() }
    }

    fn steps(&self) -> impl Iterator<Item = Step> + '_ {
        let order = CHEVRON_ORDERS[self.symbols.len() - 7];
        self.symbols.iter().zip(order).scan(0, |angle, (&symbol, &chevron)| {
            let target = i64::from(symbol) * RING_ROTATION_UNITS / DHD_SYMBOL_COUNT as i64;
            let half = RING_ROTATION_UNITS / 2;
            let delta = (target - *angle + half).rem_euclid(RING_ROTATION_UNITS) - half;
            let spin_ticks = (delta.abs() + RING_STEP - 1) / RING_STEP;
            let step = Step { start: *angle, delta, spin_ticks, chevron };
            *angle = target;
            Some(step)
        })
    }

    fn pose(&self, elapsed: f32) -> Pose {
        if self.restored_open.is_some(){
            let mut pose=self.spin_pose(f32::MAX);
            if let Some(count)=self.restored_prefix {
                pose.lit=CHEVRON_ORDERS[self.symbols.len()-7].iter().take(count).fold(0,|mask,n|mask | (1<<n));
            }
            return pose;
        }
        let mut pose=if self.shows_kawoosh(){self.spin_pose(elapsed)}else{Pose{open:true,..Default::default()}};
        if self.instant_outgoing(){
            pose.spin=None;pose.rotation=0.;
            pose.lit=CHEVRON_ORDERS[self.symbols.len()-7].iter().take(self.symbols.len()).fold(0,|bits,n|bits|(1<<n));
        }
        if !self.outgoing && let Some(delay)=self.receiver_delay {
            let encoding_elapsed = self.imported_opening.map_or(elapsed, |(_, cutoff)|
                elapsed.min(cutoff.saturating_sub(self.started) as f32));
            let count=crate::milky_way::family_portal::incoming_locks(encoding_elapsed,delay,self.symbols.len());
            pose.lit=CHEVRON_ORDERS[self.symbols.len()-7].iter().take(count).fold(0u16,|bits,n|bits | (1<<n));
        }
        if self.shows_kawoosh() && let Some((_, start)) = self.imported_opening {
            let since_kawoosh = elapsed - start.saturating_sub(self.started) as f32;
            pose.kawoosh = (0. ..KAWOOSH_DURATION as f32).contains(&since_kawoosh).then_some(since_kawoosh);
            pose.open = since_kawoosh >= KAWOOSH_DURATION as f32;
            pose.animating = !pose.open;
        }
        pose
    }

    fn spin_pose(&self, elapsed: f32) -> Pose {
        let mut time = elapsed.max(0.);
        if let Some(delay)=self.receiver_delay {
            let old=self.dial_ticks() as f32;
            let split=delay as f32;
            time=if time<split {time*old/split} else {old+(time-split)};
        }
        let mut pose = Pose::default();
        for (index, step) in self.steps().enumerate() {
            let spin = step.spin_ticks as f32;
            let progress = if spin == 0. { 1. } else { (time / spin).min(1.) };
            if self.outgoing {
                let units = step.start as f32 + step.delta as f32 * progress;
                pose.rotation = units * 360. / RING_ROTATION_UNITS as f32;
                pose.spin = (time < spin).then_some(index);
            }
            if time >= spin {
                pose.lit |= 1 << step.chevron;
            }
            let total = (step.spin_ticks + CHEVRON_WAIT) as f32;
            if time < total {
                pose.animating = true;
                return pose;
            }
            time -= total;
        }
        if time < KAWOOSH_DURATION as f32 {
            pose.kawoosh = Some(time);
            pose.animating = true;
        } else {
            pose.open = true;
        }
        pose
    }
}

struct Step {
    start: i64,
    delta: i64,
    spin_ticks: i64,
    chevron: usize,
}

#[derive(Default)]
pub(crate) struct AudioFrame {
    pub(crate) spin: Option<usize>,
    pub(crate) locks: u32,
}

#[derive(Default)]
struct Pose {
    lit: u16,
    rotation: f32,
    kawoosh: Option<f32>,
    open: bool,
    animating: bool,
    spin: Option<usize>,
}

pub(crate) fn ring_angle(draw:&dyn BlockEntityDrawContext,anim:Option<&DialAnimation>)->f32{
    anim.map_or(0.,|a|a.pose(draw.game_time().saturating_sub(a.started) as f32+draw.partial()).rotation)
}
pub(crate) fn lit_mask(draw:&dyn BlockEntityDrawContext,anim:Option<&DialAnimation>)->u16{
    anim.map_or((1<<CHEVRON_COUNT)-1,|a|a.pose(draw.game_time().saturating_sub(a.started) as f32+draw.partial()).lit)
}
pub(crate) type LiveUnlitAtlas = (&'static str, &'static [Option<[f32; 4]>]);

pub(crate) fn draw_parts(draw:&mut dyn BlockEntityDrawContext,rotation:f32,lights:u16,ring:&[Face],chevron:&[Face],lit:&[Face],live_unlit:Option<LiveUnlitAtlas>){
    draw.push();
    draw.rotate_about(RING_AXIS,rotation,[0.;3]);
    faces(draw,ring);
    draw.pop();
    let light=draw.light();
    for index in 0..CHEVRON_COUNT{
        draw.push();
        draw.rotate_about(RING_AXIS,-(index as f32)*CHEVRON_ANGLE,[0.;3]);
        if lights & (1<<index)!=0{
            draw.set_light(FULL_LIGHT); faces(draw,lit); draw.set_light(light);
        }else if let Some((atlas, quads)) = live_unlit {
            for (index, &(sprite, corners, tint)) in chevron.iter().enumerate() {
                if quads.get(index).copied().flatten()
                    .is_some_and(|uv| draw.quad(atlas, corners, uv, tint)) {
                    continue;
                }
                let _ = draw.quad(sprite, corners, FULL_SPRITE, tint);
            }
        }else{faces(draw,chevron);}
        draw.pop();
    }
}

pub(crate) fn draw_gate(host:&dyn mod_api::ClientHost,draw: &mut dyn BlockEntityDrawContext, nbt: &Compound, connected: bool, unstable:bool,alternate_view:bool,rear:bool) -> bool {
    let manual=crate::milky_way::manual::pose(nbt,crate::milky_way::BASE,draw.partial());
    let pose = if connected {
        DialAnimation::from_nbt(nbt).map_or_else(
            || Pose { lit: (1 << CHEVRON_COUNT) - 1, open: true, ..Pose::default() },
            |animation| {
                let elapsed = draw.game_time().saturating_sub(animation.started) as f32 + draw.partial();
                animation.pose(elapsed)
            },
        )
    } else if let Some((angle,count,raised))=manual {
        Pose{lit:crate::milky_way::manual::lights(count,raised),rotation:angle,animating:crate::milky_way::manual::spinning(nbt),..Pose::default()}
    } else {
        Pose::default()
    };

    let body=crate::milky_way::family_portal::milky_body(nbt);
    let film=crate::milky_way::family_portal::film_surface(nbt).map(|b|if alternate_view{b.other}else{b.film});
    let surface=alternate_view.then_some(crate::milky_way_generated::OTHER_SURFACE).flatten();
    let movie=crate::milky_way::family_portal::movie_pose(host,nbt,rear,connected,pose.lit);
    let cached=movie.is_none() && !connected && pose.lit==0 && pose.rotation==0. && crate::milky_way::variants::uses_defaults(nbt,crate::milky_way::BASE)
        && crate::milky_way::client_views::idle(draw,rear);
    if !cached {
        faces(draw, body.map_or(if rear{crate::milky_way_generated::REAR_SHELL_FACES}else{SHELL_FACES},|b|b.shell));
        draw.push();
        draw.rotate_about(RING_AXIS, pose.rotation, [0.; 3]);
        faces(draw, body.map_or(if rear{crate::milky_way_generated::REAR_RING_FACES}else{RING_FACES},|b|b.ring));
        draw.pop();
    
    
        crate::milky_way::family_portal::draw_milky_glyphs(host,draw,nbt,connected,pose.rotation);
        let scene_light = draw.light();
        for index in 0..CHEVRON_COUNT {
            draw.push();
            draw.rotate_about(RING_AXIS, -(index as f32) * CHEVRON_ANGLE, [0.; 3]);
            if let Some(variant)=&movie{
                let (mesh,lit)=variant.faces(index,pose.lit & (1<<index)!=0);
                if lit{draw.set_light(FULL_LIGHT);}
                faces(draw,mesh);
                if lit{draw.set_light(scene_light);}
            }else if pose.lit & (1 << index) != 0 {
                draw.set_light(FULL_LIGHT);
                faces(draw, if index==0 && !connected && manual.is_some_and(|m|m.2){if rear{crate::milky_way_generated::REAR_OPEN_CHEVRON_FACES}else{crate::milky_way_generated::OPEN_CHEVRON_FACES}}else if rear{crate::milky_way_generated::REAR_LIT_CHEVRON_FACES}else{LIT_CHEVRON_FACES});
                draw.set_light(scene_light);
            } else {
                faces(draw, if rear{crate::milky_way_generated::REAR_CHEVRON_FACES}else{CHEVRON_FACES});
            }
            draw.pop();
        }
    }else{
        crate::milky_way::family_portal::draw_milky_glyphs(host,draw,nbt,connected,pose.rotation);
    }
    let scene_light=draw.light();
    if let Some(elapsed) = pose.kawoosh {
        draw.set_light(WORMHOLE_LIGHT);
        if let Some(f)=film{
            let [front,back]=f.kawoosh.map(|s|s.sprite(f64::from(elapsed)));
            draw_kawoosh_sides(draw,elapsed,front,back);
        }else{
            let sheets = surface.map_or(KAWOOSH, |s| s.kawoosh);
            draw_opening(draw, elapsed, sheets);
        }
        draw.set_light(scene_light);
    } else if pose.open {
        use crate::milky_way_generated::{STABLE_FRONT,STABLE_FRONT_RATE,STABLE_BACK,STABLE_BACK_RATE,UNSTABLE_FRONT,UNSTABLE_FRONT_RATE,UNSTABLE_BACK,UNSTABLE_BACK_RATE};
        let tick=DialAnimation::from_nbt(nbt).map_or(draw.game_time(),|a|draw.game_time().saturating_sub(a.started_at()));
        let (front,fr,back,br)=if unstable{(UNSTABLE_FRONT,UNSTABLE_FRONT_RATE,UNSTABLE_BACK,UNSTABLE_BACK_RATE)}
                              else{(STABLE_FRONT,STABLE_FRONT_RATE,STABLE_BACK,STABLE_BACK_RATE)};
        draw.set_light(WORMHOLE_LIGHT);
        if let Some(f)=film{
            let [front,back]=(if unstable{f.unstable}else{f.stable}).map(|s|s.sprite(tick as f64+f64::from(draw.partial())));
            draw_portal_faces(draw,front,back);
            let open_age=DialAnimation::from_nbt(nbt).map_or(i64::MAX,|a|draw.game_time().saturating_sub(a.ready_at()));
            let iris=crate::milky_way::iris::shielding_progress(nbt).0;
            f.vortex.draw(draw,tick,open_age,iris);
        }else if let Some(s)=surface{s.open(draw,tick,unstable)}else{
        draw_portal_faces(draw,portal_frame(front,fr,tick),portal_frame(back,br,tick));
        }
        draw.set_light(scene_light);
        return true;
    } else if !connected
        && let Some(closing) = Disconnect::from_nbt(nbt).filter(|closing| closing.show_horizon)
    {
        let tick = draw.game_time();
        if let Some(f)=film{
            // Original nullable close overlay resets animation on the first disconnect render.
            if tick==closing.started{
                let [front,back]=(if unstable{f.unstable}else{f.stable}).map(|s|s.sprite(0.));
                draw_portal_faces(draw,front,back);
            }
            return tick<=closing.started;
        }
        if let Some(s)=surface && tick>=closing.started{return s.closing(draw,(tick-closing.started) as usize,unstable)}
        let unstable_frames = [crate::milky_way_generated::UNSTABLE_CLOSE_FRONT, crate::milky_way_generated::UNSTABLE_CLOSE_BACK];
        if let Some([front,back]) = closing.frame_index(tick).and_then(|i|
            closing_faces(i,[DISCONNECT_FRAMES,DISCONNECT_BACK],unstable.then_some(unstable_frames))) {
            draw_portal_faces(draw,front,back);
            return true;
        }
        // The server can be a tick ahead of this client's animation clock.
        if tick < closing.started {
            return true;
        }
    }
    pose.animating
}

pub(crate) fn closing_faces(tick:usize, normal:[&'static [&'static str];2], unstable:Option<[&'static [&'static str];2]>)->Option<[&'static str;2]>{
    let pair = |layers:[&'static [&'static str];2]| Some([*layers[0].get(tick)?, *layers[1].get(tick)?]);
    unstable.and_then(pair).or_else(|| pair(normal))
}

pub(crate) fn portal_frame(frames:&'static [&str],rate:f64,tick:i64)->&'static str{
    frames[((tick as f64*rate).floor() as i64).rem_euclid(frames.len() as i64) as usize]
}

fn draw_horizon(draw: &mut dyn BlockEntityDrawContext, sprite: &str) {
    draw_portal_faces(draw,sprite,sprite);
}

pub(crate) fn draw_portal_faces(draw:&mut dyn BlockEntityDrawContext,front:&str,back:&str) {
    let prior_light = draw.light();
    draw.set_light(WORMHOLE_LIGHT);
    let r = WORMHOLE_RADIUS;
    let corners = [[-r, r, 0.], [-r, -r, 0.], [r, -r, 0.], [r, r, 0.]];
    let _ = draw.quad(front, corners, FULL_SPRITE, WHITE);
    let _ = draw.quad(back, [corners[3], corners[2], corners[1], corners[0]], FULL_SPRITE, WHITE);
    draw.set_light(prior_light);
}

pub(crate) fn faces(draw: &mut dyn BlockEntityDrawContext, faces: &[Face]) {
    for &(sprite, corners, tint) in faces {
        let _ = draw.quad(sprite, corners, FULL_SPRITE, tint);
    }
}

pub(crate) fn draw_opening(draw: &mut dyn BlockEntityDrawContext, elapsed: f32, sheets: [(&[&str], f64); 2]) {
    let [front, back] = sheets.map(|(ids, rate)| {
        ids[((f64::from(elapsed) * rate).floor() as i64).rem_euclid(ids.len() as i64) as usize]
    });
    draw_kawoosh_sides(draw, elapsed, front, back);
}
pub(crate) fn draw_kawoosh_sides(draw:&mut dyn BlockEntityDrawContext,elapsed:f32,sprite:&str,reverse:&str){
    let pulse = KAWOOSH_AMPLITUDE * (PI * elapsed / KAWOOSH_DURATION as f32).sin();
    let point = |ring: usize, side: usize| {
        let [radius, offset, bulge, depth] = KAWOOSH_RINGS[ring];
        let angle = TAU * side as f32 / KAWOOSH_SIDES as f32 - offset;
        let radius = radius * (1. + bulge * pulse);
        [radius * angle.sin(), radius * angle.cos(), depth * pulse]
    };
    let bands = KAWOOSH_RINGS.len() - 1;
    for band in 0..bands {
        let v = |index: usize| 16. * index as f32 / bands as f32;
        for side in 0..KAWOOSH_SIDES {
            let u = |index: usize| 16. * index as f32 / KAWOOSH_SIDES as f32;
            let corners = [
                point(band, side), point(band + 1, side),
                point(band + 1, side + 1), point(band, side + 1),
            ];
            let _ = draw.quad(sprite, corners, [u(side), v(band), u(side + 1), v(band + 1)], WHITE);
            let back = [corners[3], corners[2], corners[1], corners[0]];
            let _ = draw.quad(reverse, back, [u(side + 1), v(band), u(side), v(band + 1)], WHITE);
        }
    }
}

#[cfg(test)]
mod handheld_tests{
    use super::*;
    #[test]
    fn settled_partial_receiver_keeps_physical_lights_and_logical_route() {
        let full=[1,2,3,4,5,6,0];
        let animation=DialAnimation::new(100,&full,false).already_open(200).with_settled_prefix(4).unwrap();
        let restored=DialAnimation::from_nbt(&animation.to_nbt()).unwrap();
        assert_eq!(restored.symbols(),&full);
        assert_eq!(restored.visual_symbols(),&full[..4]);
        let pose=restored.pose(10000.);
        assert!(pose.open);
        assert_eq!(pose.lit,(1<<1)|(1<<2)|(1<<3)|(1<<6));
        assert!(pose.kawoosh.is_none());
    }

    #[test]
    fn legacy_settled_token_exposes_physical_address_to_clients_only_on_a_matching_receiver() {
        let full=[1,2,3,4,5,6,0];
        for (outgoing,settled,raw,count) in [(false,true,vec![1,2],2),(false,true,vec![2,1],7),
            (true,true,vec![1,2],7),(false,false,vec![1,2],7)] {
            let mut animation=DialAnimation::new(100,&full,outgoing);
            if settled {animation=animation.already_open(200);}
            let mut legacy=animation.to_nbt();
            legacy.insert(crate::milky_way_generated::GATE_ENCODED_TAG.into(),Tag::IntArray(raw));
            let wire=update_tag(&legacy).unwrap();
            assert_eq!(DialAnimation::from_nbt(&wire).unwrap().visual_symbols(),&full[..count]);
        }
    }

    #[test]
    fn migrated_opening_keeps_kawoosh_time_separate_from_receiver_animation() {
        let animation = DialAnimation::new(100, &[1,2,3,4,5,6,0], false)
            .with_receiver_delay(Some(108)).with_imported_opening(212, 172);
        let restored = DialAnimation::from_nbt(&animation.to_nbt()).unwrap();
        assert_eq!(restored.ready_at(), 212);
        assert_eq!(restored.kawoosh_at(), 172);
        assert_eq!(restored.pose(71.0).kawoosh, None);
        assert_eq!(restored.pose(74.0).kawoosh, Some(2.0));
        let at_cutoff = restored.pose(72.0).lit;
        assert_eq!(at_cutoff.count_ones(), 4);
        assert_eq!(restored.pose(112.0).lit, at_cutoff);
    }

    #[test]
    fn migrated_no_kawoosh_allows_immediate_travel_with_partial_receiver_lights() {
        let animation = DialAnimation::new(100, &[1,2,3,4,5,6,0], false)
            .with_handheld(Some(false)).with_receiver_delay(Some(36))
            .with_imported_opening(100, 136);
        let restored = DialAnimation::from_nbt(&animation.to_nbt()).unwrap();
        assert_eq!(restored.ready_at(), 100);
        let pose = restored.pose(9.0);
        assert!(pose.open);
        assert_eq!(pose.kawoosh, None);
        assert_ne!(pose.lit, 0);
    }

    #[test]
    fn buffered_sender_keeps_locked_chevrons_and_high_physical_symbols(){
        let dialing=DialAnimation::new(200,&[47,3,6,1,2,4,0],true).with_receiver_delay(Some(36)).with_locked_sender(true);
        let restored=DialAnimation::from_nbt(&dialing.to_nbt()).unwrap();
        assert_eq!(restored.symbols()[0],47);
        assert!(restored.instant_outgoing() && restored.shows_kawoosh());
        assert_eq!(restored.audio_frame(200).locks,7);
        assert_eq!(restored.audio_frame(201).spin,None);
        assert_eq!(restored.ready_at(),236+KAWOOSH_DURATION);
    }
    #[test]
    fn instant_outgoing_keeps_locks_and_stops_spinning_across_serialization(){
        let source=DialAnimation::new(200,&[1,2,3,4,5,6,0],true).with_receiver_delay(Some(36)).with_handheld(Some(true));
        let saved=DialAnimation::from_nbt(&source.to_nbt()).unwrap();
        assert_eq!(saved.ready_at(),236+KAWOOSH_DURATION);
        assert_eq!(saved.pose(0.).lit.count_ones(),7);
        assert!(saved.pose(1.).spin.is_none());
        assert!(saved.pose(36.).kawoosh.is_some());
        assert!(saved.pose((36+KAWOOSH_DURATION) as f32).open);
    }
    #[test]
    fn suppressing_kawoosh_opens_the_surface_without_a_damage_or_spin_phase(){
        for out in [true,false]{
            let animation=DialAnimation::new(77,&[1,2,3,4,5,6,0],out).with_receiver_delay(Some(36)).with_handheld(Some(false));
            let saved=DialAnimation::from_nbt(&animation.to_nbt()).unwrap();
            assert_eq!(saved.ready_at(),77);
            assert!(!saved.shows_kawoosh());
            for elapsed in [0.,1.,18.,37.,100.]{let pose=saved.pose(elapsed);assert!(pose.open&&pose.kawoosh.is_none()&&pose.spin.is_none());}
        }
    }
}

pub(crate) fn kawoosh_reach() -> f32 {
    KAWOOSH_RINGS.iter().map(|ring| ring[3]).fold(0., f32::max) * KAWOOSH_AMPLITUDE
}
