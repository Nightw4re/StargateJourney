use super::{Pos,Kind,TYPES,conversion_min,SPREAD,EXCITEMENT,UNSTABLE,INCREMENT_MIN,MAX_EXCITEMENT};
pub(crate) fn rules(id:&str)->Option<(&'static str,Kind,f32)>{TYPES.iter().copied().find(|r|r.0==id)}
pub(super) fn split(state:&str)->&str{state.split('[').next().unwrap_or(state)}
pub(super) fn prop<'a>(state:&'a str,key:&str)->Option<&'a str>{
    state.split_once('[')?.1.trim_end_matches(']').split(',').filter_map(|p|p.split_once('=')).find(|p|p.0==key).map(|p|p.1)
}
pub(super) fn excitement(state:&str)->Option<i32>{prop(state,EXCITEMENT)?.parse().ok()}

/// Native adapter borrows the same level RNG for both acceptance and bounded draws.
pub(super) trait Draws{
    fn roll(&mut self)->f32;
    fn between(&mut self,min:i32,max:i32)->Option<i32>;
}
#[derive(Debug,PartialEq)] pub(super) enum Action{Set(String),Arm}
pub(super) struct Change<S>(pub Pos,pub S,pub Action);

pub(super) fn spread<S, C: ?Sized, R: Draws>(
    rng: &mut R, at: Pos, radius: i32, context: &mut C,
    mut state: impl FnMut(&mut C, Pos) -> Option<(S, String)>,
    mut apply: impl FnMut(&mut C, &mut R, Change<S>) -> bool,
) -> bool {
    // BlockPos.betweenClosedStream(AABB(pos).inflate(r)) visits X first and includes the floored upper corner.
    for z in at[2]-radius..=at[2]+radius+1{
        for y in at[1]-radius..=at[1]+radius+1{
            for x in at[0]-radius..=at[0]+radius+1{
                let p=[x,y,z];
                if rng.roll()>=SPREAD || p==at{continue}
                let Some((before,s))=state(context,p)else{continue};
                let Some((id,kind,_))=rules(split(&s))else{continue};
                let flag=prop(&s,UNSTABLE).unwrap_or("false");
                let action=match kind{
                    Kind::Convertible(target)=>{
                        let Some(value)=rng.between(conversion_min(radius),radius)else{continue};
                        Action::Set(format!("{target}[{EXCITEMENT}={value},{UNSTABLE}={flag}]"))
                    }
                    Kind::Radiating=>{
                        let (Some(old),Some(add))=(excitement(&s),rng.between(INCREMENT_MIN,radius))else{continue};
                        if old+add<MAX_EXCITEMENT{
                            Action::Set(format!("{id}[{EXCITEMENT}={},{UNSTABLE}={flag}]",old+add))
                        }else{
                            Action::Arm
                        }
                    }
                    Kind::Inert=>continue,
                };
                if !apply(context, rng, Change(p,before,action)) { return false; }
            }
        }
    }
    true
}

