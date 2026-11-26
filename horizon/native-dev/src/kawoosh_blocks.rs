//! Server block destruction during the source gate's opening sequence.
use super::Pos;
use mod_api::{LevelRef, ServerHost};

include!("kawoosh_blocks_generated.rs");
#[path="kawoosh_living.rs"]
mod living;

trait World {
    fn gate_at(&self, pos:Pos)->Option<bool>;
    fn destroy_unless_immune(&mut self, pos:Pos);
}

struct GateWorld<'a> { host:&'a mut dyn ServerHost, level:LevelRef }
impl World for GateWorld<'_> {
    fn gate_at(&self,pos:Pos)->Option<bool>{
        let state=self.level.block_state(self.host,pos)?;
        let state=self.host.block_state_string(state)?;
        Some(PROTECTED_ORIGINS.contains(&state.split('[').next()?))
    }
    fn destroy_unless_immune(&mut self,pos:Pos) {
        let Some(state)=self.level.block_state(self.host,pos) else {return};
        let Some(name)=self.host.block_state_string(state) else {return};
        let Some(block)=name.split('[').next() else {return};
        if block=="minecraft:air" {return}
        let Some(key)=self.host.block_key(block) else {return};
        if self.host.block_in_tag(key,IMMUNE)==Some(false) {
            let _=self.level.destroy_block(self.host,pos,DROPS,None,false);
        }
    }
}

fn sweep(world:&mut impl World,base:Pos,along_x:bool,up:Pos,front:Pos,tick:i64){
    let Some(&depth)=usize::try_from(tick).ok().and_then(|t|DEPTHS.get(t)) else{return};
    if depth<=0 {return}
    let across=ACROSS[usize::from(along_x!=AXIS_X)];
    for width in WIDTH {
        for height in HEIGHT {
            let root=std::array::from_fn(|i|base[i]+up[i]*(CENTER+height)+across[i]*width);
            if world.gate_at(root)!=Some(false) {continue}
            for distance in 0..depth {
                world.destroy_unless_immune(std::array::from_fn(|i|root[i]+front[i]*distance));
            }
        }
    }
}

pub(crate) fn apply(host: &mut dyn ServerHost, level: LevelRef, base: Pos, now: i64) {
    let blocks = crate::dhd::gate_policy::kawoosh_blocks();
    let entities = crate::dhd::gate_policy::kawoosh_living();
    if !blocks && !entities { return; }
    let Some(data) = host.block_entity(level, base).and_then(|entity| entity.data(host)) else { return };
    let Some(animation) = crate::dial_animation::DialAnimation::from_nbt(&data) else { return };
    let tick = now.saturating_sub(animation.kawoosh_at());
    let Ok(index) = usize::try_from(tick) else { return };
    if !animation.shows_kawoosh() || index >= DEPTHS.len() { return; }
    let Some(facing) = crate::milky_way::connected_facing(host, level, base) else { return };
    if crate::milky_way::iris::is_closed(host, level, base) { return; }
    let along_x = matches!(facing.name(), "east" | "west");
    let up = facing.up().map(|v| v as i32);
    let front = facing.forward().map(|v| v as i32);
    if blocks { sweep(&mut GateWorld { host, level }, base, along_x, up, front, tick); }
    if entities && let Some(center) = crate::milky_way::portal_center(host, level, base, facing) {
        living::apply(host, level, center, ACROSS[usize::from(along_x!=AXIS_X)], up, front, index);
    }
}
