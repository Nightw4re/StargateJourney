use super::*;
use crate::milky_way_generated::{Face, CHEVRON_COUNT, CHEVRON_ANGLE};
use mod_api::{Tag,BlockEntityDrawContext};

#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Action { Incomplete, Abort, Arm, Engage }
pub(super) struct UniverseMotion {
    pub(super) maximum:i32, pub(super) reset:i32, pub(super) wait:i32, pub(super) count:i32,
    pub(super) start:i64, pub(super) stop:i64, pub(super) sign:i32, pub(super) speeds:[i32;2],
    pub(super) center:fn(usize,bool,bool,usize,bool)->Action,
    pub(super) front_only:Option<bool>, pub(super) split:[&'static [Face];2], pub(super) target:fn(i32)->i32,
    pub(super) audio:&'static crate::gate_audio::universe_sound::Profile,
    pub(super) glyphs:&'static [[[f32;3];4]],
    pub(super) glyph_styles:&'static [(u32,bool,bool);7],
    pub(super) glyph_sprite:fn(&str)->Option<&'static str>,
    pub(super) glyph_defaults:[(&'static str,bool);2],
    pub(super) sides:[[&'static [Face];3];2],
}

pub(crate) const BUFFER:&str="address_buffer";
pub(crate) const ENCODED:&str="symbol_buffer";
pub(crate) const ARMED:&str="can_engage";
const ANGLE:&str="rotation";
const OLD:&str="old_rotation";
pub(crate) const WAIT:&str="sgjourney_universe_wait";

pub(crate) fn integer(data:&Compound,key:&str)->Option<i32>{
    match data.get(&key.into()) {Some(Tag::Int(n))=>Some(*n),_=>None}
}
pub(crate) fn symbols(data:&Compound)->&[i32]{
    match data.get(&BUFFER.into()){Some(Tag::IntArray(s))=>s,_=>&[]}
}
pub(crate) fn armed(data:&Compound)->bool{
    matches!(data.get(&ARMED.into()),Some(Tag::Byte(n)) if *n!=0)
}
pub(crate) fn synchronize(source:&Compound,to:&mut Compound) {
    for key in [ANGLE,OLD,BUFFER,ENCODED,ARMED,"symbols","point_of_origin","symbol_map"] {
        if let Some(value)=source.get(&key.into()){to.insert(key.into(),value.clone());}
    }
}
fn set(data:&mut Compound,key:&str,value:Tag)->bool{
    if data.get(&key.into())==Some(&value){return false}
    data.insert(key.into(),value);
    true
}

    pub(super) fn original_symbol(count:i32,data:&Compound,symbol:i32)->Option<i32>{
        // SymbolMap.loadFromCompoundTag overlays only changed forward entries on the identity inverse.
        let explicit=match data.get(&"symbol_map".into()){
            Some(Tag::IntArray(map))=>map.iter().enumerate().rev().find_map(|(index,&mapped)|{
                let index=i32::try_from(index).ok()?;
                (mapped==symbol && mapped!=index).then_some(index)
            }),
            _=>None,
        };
        explicit.or(Some(symbol)).filter(|s|(0..count).contains(s))
    }


impl UniverseMotion {
    fn step(&self)->i32 {
        // The importer fixes this Common setting for the active server session.
        self.speeds[usize::from(crate::dhd::gate_policy::universe_fast_rotation())]
    }
    fn current(&self,data:&Compound)->i32{
        integer(data,ANGLE).or_else(||integer(data,"Rotation")).unwrap_or(self.reset).rem_euclid(self.maximum)
    }

    fn rotate(&self,data:&mut Compound,angle:i32,delta:i32)->bool{
        let next=(angle+delta).rem_euclid(self.maximum);
        // Keep the old value in the same revolution for the Java partial-tick interpolation.
        let changed=set(data,OLD,Tag::Int(next-delta));
        let snapped=if delta==0 {next} else {next-next%delta.abs()};
        set(data,ANGLE,Tag::Int(snapped)) || changed
    }

    fn best_sign(&self,angle:i32,target:i32)->i32{
        let difference=target-angle;
        let clockwise=if difference>=self.maximum/2{true}else if difference <= -self.maximum/2{false}else{angle>=target};
        if clockwise{self.sign}else{-self.sign}
    }
    fn toward(&self,angle:i32,target:i32,sign:i32)->i32{
        let difference=target-angle;
        let distance=difference.abs().min(self.maximum-difference.abs());
        sign*self.step().min(distance)
    }

    pub(super) fn tick(&self,data:&mut Compound,now:i64,active:bool,interval:i64)->bool {
        let angle=self.current(data);
        if active {
            let cleared=data.remove(&"sgjourney_buffer_spin".into()).is_some();
            if let Some(anim)=DialAnimation::from_nbt(data) {
                let elapsed=now.saturating_sub(anim.started_at());
                if !anim.outgoing() && (self.start..self.stop*interval).contains(&elapsed) {
                    return self.rotate(data,angle,self.step()*self.sign) || cleared;
                }
            }
            return self.rotate(data,angle,0) || cleared;
        }
        let encoded=integer(data,ENCODED).unwrap_or(0).max(0) as usize;
        let Some(&symbol)=symbols(data).get(encoded) else {
            let cleared=data.remove(&"sgjourney_buffer_spin".into()).is_some();
            if super::super::manual::has_manual(data){return cleared}
            let target=if symbols(data).is_empty(){self.reset}else{angle};
            return self.rotate(data,angle,self.toward(angle,target,self.best_sign(angle,target))) || cleared;
        };
        let wait=integer(data,WAIT).unwrap_or(1);
        if wait>0 {
            let changed=set(data,WAIT,Tag::Int(if wait>=self.wait{0}else{wait+1}));
            return self.rotate(data,angle,0) || changed;
        }
        let Some(source)=original_symbol(self.count,data,symbol)else{return false};
        let target=(self.target)(source);
        if angle==target{
            for (key,value) in [("address",symbol),("encoded_symbols",source)]{
                let mut sequence=match data.get(&key.into()){Some(Tag::IntArray(old))=>old.clone(),_=>vec![]};
                if !sequence.contains(&value){sequence.push(value);set(data,key,Tag::IntArray(sequence));}
            }
            data.remove(&"sgjourney_buffer_spin".into());
            set(data,ENCODED,Tag::Int(encoded as i32+1));
            set(data,WAIT,Tag::Int(1));
            self.rotate(data,angle,0);
            return true;
        }
        // Buffer dialing only chooses a direction on the startRotation edge.
        let cached=match data.get(&"sgjourney_buffer_spin".into()) {
            Some(Tag::IntArray(v)) if v.len()==3 && v[0]==encoded as i32 && v[1]==target && matches!(v[2],-1|1)=>Some(v[2]),
            _=>None,
        };
        let sign=cached.unwrap_or_else(|| {
            let sign=if crate::dhd::gate_policy::universe_best_direction(){self.best_sign(angle,target)}
                else if encoded%2==1{self.sign}else{-self.sign};
            set(data,"sgjourney_buffer_spin",Tag::IntArray(vec![encoded as i32,target,sign]));
            sign
        });
        self.rotate(data,angle,self.toward(angle,target,sign))
    }

    fn draw_glyphs(&self,draw:&mut dyn BlockEntityDrawContext,data:&Compound,active:bool,unique:bool){
        let names=["point_of_origin","symbols"];
        let names:[String;2]=std::array::from_fn(|i|{
            let (default,permanent)=self.glyph_defaults[i];
            if !permanent && let Some(Tag::String(id))=data.get(&names[i].into()){
                let name=id.to_string_lossy();
                if !name.is_empty(){return name;}
            }
            default.into()
        });
        let anim=DialAnimation::from_nbt(data);
        let encoded=integer(data,ENCODED).unwrap_or(0).max(0) as usize;
        let buffered=symbols(data);
        let light=draw.light();
        for (number,corners) in self.glyphs.iter().enumerate(){
            let index=if active && let Some(a)=anim.as_ref(){
                if a.outgoing(){if a.symbols().iter().any(|&n|original_symbol(self.count,data,i32::from(n))==Some(number as i32)){3}else{4}}
                else if draw.game_time()>=a.ready_at(){6}else{5}
            }else if encoded>0{
                if buffered.iter().take(encoded).any(|&s|original_symbol(self.count,data,s)==Some(number as i32)){1}else{2}
            }else{0};
            let (tint,glow,visible)=self.glyph_styles[index];
            if !visible{continue}
            let Some(sprite)=crate::gravers::engraving::gate_glyph(&names[0],&names[1],number as i32,unique).and_then(self.glyph_sprite) else{continue};
            if glow{draw.set_light(FULL_LIGHT);}
            let _=draw.quad(sprite,*corners,[0.,0.,16.,16.],tint);
            if glow{draw.set_light(light);}
        }
    }

    pub(super) fn draw(&self,draw:&mut dyn BlockEntityDrawContext,data:&Compound,active:bool,unique:bool,setting:bool){
        let front_only=super::variants::reload::universe_view::selected(self.front_only,setting);
        let angle=self.current(data);
        let old=integer(data,OLD).unwrap_or(angle);
        let deg=(old as f32+(angle-old) as f32*draw.partial())*360./self.maximum as f32;
        let engaged=active || !symbols(data).is_empty();
        let light=draw.light();
        for (i,[ring,idle,lit]) in self.sides.iter().enumerate(){
            draw.push();
            if i==0 || !front_only {draw.rotate_about([0.,0.,1.],deg,[0.;3]);}
            crate::dial_animation::faces(draw,if front_only{self.split[i]}else{ring});
            if i==0{self.draw_glyphs(draw,data,active,unique);}
            for index in 0..CHEVRON_COUNT {
                draw.push();
                draw.rotate_about([0.,0.,1.],-(index as f32)*CHEVRON_ANGLE,[0.;3]);
                if engaged{draw.set_light(FULL_LIGHT);}
                crate::dial_animation::faces(draw,if engaged{lit}else{idle});
                if engaged{draw.set_light(light);}
                draw.pop();
            }
            draw.pop();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn spec()->&'static UniverseMotion{super::super::PROFILES.iter().find_map(|p|p.universe).unwrap()}
    #[test]
    fn center_uses_original_hold_cancel_and_empty_cases(){
        let decide=spec().center;
        assert_eq!(decide(0,false,false,0,false),Action::Incomplete);
        assert_eq!(decide(1,true,false,0,false),Action::Incomplete);
        assert_eq!(decide(4,false,false,2,false),Action::Abort);
        assert_eq!(decide(4,false,false,4,false),Action::Incomplete);
        assert_eq!(decide(7,true,true,5,false),Action::Arm);
        assert_eq!(decide(7,true,true,5,true),Action::Abort);
        assert_eq!(decide(7,true,true,7,true),Action::Engage);
    }
    #[test]
    fn delayed_symbol_buffer_restores_from_persistent_nbt_with_remapped_physical_index(){
        let motion=spec();
        let mut data=Compound::new();
        let mut map:Vec<_>=(0..motion.count).collect();
        map.swap(1,5);
        map[7]=2; // Duplicate logical 2: the Java inverse selects the explicit remap at physical 7.
        data.insert("symbol_map".into(),Tag::IntArray(map));
        data.insert(BUFFER.into(),Tag::IntArray(vec![5,2,0]));
        let mut encoded_at=Vec::new();
        for tick in 0..400 {
            let before=integer(&data,ENCODED).unwrap_or(0);
            motion.tick(&mut data,tick,false,10);
            let after=integer(&data,ENCODED).unwrap_or(0);
            if tick<motion.wait as i64{assert_eq!(motion.current(&data),motion.reset);}
            if after!=before{
                encoded_at.push(tick);
                let target=[1,7,0][before as usize];
                assert_eq!(motion.current(&data),(motion.target)(target));
                data=data.clone();
            }
        }
        assert_eq!(encoded_at.len(),3);
        assert!(encoded_at.windows(2).all(|p|p[1]-p[0]>motion.wait as i64));
    }
    #[test]
    fn incoming_universe_rotates_clockwise_until_java_stop_then_holds(){
        let m=spec();
        let interval=5;
        let mut data=DialAnimation::new(100,&[1,2,3,4,5,6,0],false).to_nbt();
        m.tick(&mut data,100,true,interval);
        assert_eq!(m.current(&data),m.reset);
        m.tick(&mut data,100+m.start,true,interval);
        assert_eq!(m.current(&data),(m.reset+m.step()*m.sign).rem_euclid(m.maximum));
        let at=m.current(&data);
        m.tick(&mut data,100+m.stop*interval,true,interval);
        assert_eq!(m.current(&data),at);
        for side in m.sides{
            assert!(!side[0].is_empty()&&!side[1].is_empty()&&!side[2].is_empty());
        }
    }
}
