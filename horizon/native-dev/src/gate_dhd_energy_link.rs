//! Resolve the original DHD receiver cache against registered, loaded gates.
use super::*;
use crate::dhd::{distance_squared,within_link_range,dhd_source_ready};

fn position(data:&Compound,key:&str)->Option<Pos> {
    let Tag::IntArray(values)=data.get(&key.into())? else{return None};
    values.as_slice().try_into().ok()
}

fn available(host:&dyn ServerHost,level:LevelRef,base:Pos,panel:Pos)->bool {
    let Some(data)=host.block_entity(level,base).and_then(|entity|entity.data(host)) else{return false};
    let owner=position(&data,priority::PANEL_TAG).or_else(||generated_gate_links::panel_for_gate(host,level,base,&data));
    let Some(owner)=owner.filter(|owner|*owner!=panel) else{return true};
    if !level.is_loaded(host,owner) {return false}
    let Some(controller)=host.block_entity(level,owner).and_then(|e|e.data(host)) else{return true};
    let owner_gate=position(&controller,priority::BASE_TAG)
        .or_else(||generated_gate_links::linked_gate(host,level,owner));
    owner_gate!=Some(base)
}

fn in_chunk_window(base:Pos,panel:Pos,range:i32)->bool {
    let radius=range.div_euclid(16);
    [0,2].into_iter().all(|i| (base[i].div_euclid(16)-panel[i].div_euclid(16)).abs()<=radius)
}

impl GateRegistry {
    /// The original controller cache is optional for a manual dial attempt.
    pub(crate) fn linked_panel(&self,host:&dyn ServerHost,level:LevelRef,base:Pos)->Option<Pos>{
        let data=host.block_entity(level,base)?.data(host)?;
        let panel=position(&data,priority::PANEL_TAG).or_else(||generated_gate_links::panel_for_gate(host,level,base,&data))?;
        let controller=host.block_entity(level,panel)?.data(host)?;
        let receiver=position(&controller,priority::BASE_TAG).or_else(||generated_gate_links::linked_gate(host,level,panel));
        (receiver==Some(base)).then_some(panel)
    }
    pub(crate) fn pda_gate(&self,h:&dyn ServerHost,l:LevelRef,panel:Pos)->Option<Pos>{
        let data=h.block_entity(l,panel)?.data(h)?;
        let gate=position(&data,priority::BASE_TAG).or_else(||generated_gate_links::linked_gate(h,l,panel))?;
        (self.linked_panel(h,l,gate)==Some(panel)).then_some(gate)
    }
    pub(crate) fn dhd_energy_link(&self,host:&mut dyn ServerHost,level:LevelRef,panel:Pos,range:i32)->Option<Pos>{
        let data=host.block_entity(level,panel)?.data(host)?;
        let cached=position(&data,priority::BASE_TAG);
        let cached=cached.filter(|&b| within_link_range(b,panel,range) && dhd_source_ready(host,level,b) && available(host,level,b,panel));
        if let Some(b)=cached && let Some(data)=host.block_entity(level,b)?.data(host)
            && position(&data,priority::PANEL_TAG)==Some(panel) {return Some(b)}
        let base=cached.or_else(||generated_gate_links::linked_gate(host,level,panel)
            .filter(|&b|within_link_range(b,panel,range)&&available(host,level,b,panel)))
            .or_else(||{
                let mut candidates=self.list(level.dimension_id())?;
                candidates.retain(|(b,_)|in_chunk_window(*b,panel,range) && level.is_loaded(host,*b));
                candidates.sort_by_key(|(b,_)|(distance_squared(*b,panel),b[0].div_euclid(16),b[2].div_euclid(16)));
                candidates.into_iter().map(|(base,_)|base).find(|&b|dhd_source_ready(host,level,b)&&available(host,level,b,panel))
            })?;
        self.attach_dhd(host,level,base,panel);
        let gate=host.block_entity(level,base)?.data(host)?;
        let controller=host.block_entity(level,panel)?.data(host)?;
        (position(&gate,priority::PANEL_TAG)==Some(panel) && position(&controller,priority::BASE_TAG)==Some(base)).then_some(base)
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn locator_uses_floor_chunks_and_all_heights(){
        assert!(in_chunk_window([-16,240,-1],[-1,4,-16],0));
        assert!(!in_chunk_window([0,4,0],[-1,4,-16],15));
        assert!(in_chunk_window([0,4,0],[-1,4,-16],16));
    }
}
