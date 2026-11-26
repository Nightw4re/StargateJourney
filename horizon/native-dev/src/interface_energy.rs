//! Route energy through the original interface buffer to its adjacent assembled gate.
use mod_api::{
    BlockEntityRef, BlockSide, Compound, Direction, EnergyHandler, Host, HostTransaction,
    LevelRef, ServerHost, Tag, Transaction,
};

use super::super::{Pos, power, property};
use crate::energy::{EnergyStorage, deplete_buffer, energy_to_target};

#[derive(Clone, Copy)]
struct Profile {
    capacity: i64,
    receive: i64,
    forward: i64,
}

include!("interface_energy_generated.rs");
#[path="interface_placement.rs"] mod placement;
pub(super) fn register_items(r:&mut dyn mod_api::Registrar) { placement::register(r); }

fn profile(id: &str) -> Option<Profile> {
    PROFILES.iter().find_map(|&(block, value)| (id == block).then_some(value))
}

pub(super) fn direction(state: &str) -> Option<(Direction, Pos)> {
    use Direction::*;
    Some(match property(state, "facing")? {
        "north" => (North, [0, 0, -1]),
        "east" => (East, [1, 0, 0]),
        "south" => (South, [0, 0, 1]),
        "west" => (West, [-1, 0, 0]),
        "up" => (Up, [0, 1, 0]),
        "down" => (Down, [0, -1, 0]),
        _ => return None,
    })
}

pub(super) struct Buffer {
    level: LevelRef,
    position: Pos,
    profile: Profile,
}

pub(super) fn input(host: &dyn ServerHost, side: BlockSide, id: &str) -> Option<Buffer> {
    let state = host.block_state_string(side.level.block_state(host, side.pos)?)?;
    if side.side == Some(direction(&state)?.0) { return None }
    Some(Buffer { level: side.level, position: side.pos, profile: profile(id)? })
}

pub(super) fn value(data: &Compound, key: &str, default: i64) -> i64 {
    match data.get(&key.into()) {
        Some(Tag::Int(value)) => i64::from(*value),
        Some(Tag::Long(value)) => *value,
        _ => default,
    }
}

fn update(host: &mut dyn ServerHost, entity: BlockEntityRef, energy: i64) -> Result<(), ()> {
    let patch = Compound::from([(ENERGY_KEY.into(), Tag::Long(energy))]);
    matches!(entity.merge_data(host, patch), Ok(true)).then_some(()).ok_or(())
}

fn regular(energy: i64) -> u32 {
    energy.clamp(0, i64::from(i32::MAX)) as u32
}

impl Buffer {
    fn state(&self, host: &dyn ServerHost) -> Option<(BlockEntityRef, Compound)> {
        let entity = host.block_entity(self.level, self.position)?;
        Some((entity, entity.data(host)?))
    }

    fn receive(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        if amount <= 0 || zero_point && !ZERO_POINT_INPUT {
            return Ok(0);
        }
        let (entity, data) = self.state(host).ok_or(())?;
        let buffer = EnergyStorage {
            stored: value(&data, ENERGY_KEY, 0),
            capacity: self.profile.capacity,
            max_receive: self.profile.receive,
            max_extract: 0,
        };
        let plan = buffer.receive(amount);
        if plan.moved == 0 { return Ok(0) }
        update(host, entity, plan.stored_after)?;
        Ok(plan.moved)
    }
}

impl crate::pda::EnergyReading for Buffer {
    fn true_amount(&self, host: &mut dyn ServerHost) -> Option<i64> {
        self.state(host).map(|(_,data)|value(&data,ENERGY_KEY,0))
    }
}
impl EnergyHandler for Buffer {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 {
        regular(crate::pda::EnergyReading::true_amount(self,host).unwrap_or(0))
    }
    fn capacity(&self, _: &mut dyn ServerHost) -> u32 { regular(self.profile.capacity) }
    fn insert(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        self.receive(host, i64::from(amount.min(i32::MAX as u32)), false).map_or(0, regular)
    }
    fn extract(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 { 0 }
}

impl power::LongEnergyReceiver for Buffer {
    fn insert(&self, host: &mut dyn ServerHost, amount: i64, zero_point: bool) -> Result<i64, ()> {
        self.receive(host, amount, zero_point)
    }
}

pub(super) fn forward(host: &mut dyn ServerHost, level: LevelRef, pos: Pos, state: &str, id: &str) {
    let Some(profile) = profile(id) else { return };
    let buffer = Buffer { level, position: pos, profile };
    let Some((entity, data)) = buffer.state(host) else { return };
    let stored = value(&data, ENERGY_KEY, 0);
    if stored <= 0 { return }
    let Some((_, delta)) = direction(state) else { return };
    let adjacent = std::array::from_fn(|index| pos[index] + delta[index]);
    let gate = power::base_at_port(host, level, adjacent);
    let rings = gate.is_none().then(|| crate::ring_energy::at(host, level, adjacent)).flatten();
    let target_energy = gate.and_then(|base| power::stored_at(host, level, base))
        .or_else(|| rings.as_ref().and_then(|ring| ring.stored(host)));
    let Some(target_energy) = target_energy else { return };
    let target = value(&data, TARGET_KEY, DEFAULT_TARGET);
    let amount = forward_offer(stored, target_energy, target, profile.forward);
    if amount <= 0 { return }
    let _: Result<(), ()> = host.transaction(|host, _| {
        // The source provides the amount actually accepted, even if the gate
        // fills before all of the offered energy can pass across.
        let accepted = if let Some(base) = gate {
            power::receive_gate(host, level, base, amount, false)?
        } else {
            rings.as_ref().ok_or(())?.receive(host, amount, false)?
        };
        if accepted == 0 { return Ok(()) }
        if accepted < 0 || accepted > amount { return Err(()) }
        update(host, entity, deplete_buffer(stored, accepted).stored_after)
    });
}

fn forward_offer(stored: i64, target_energy: i64, target: i64, max_transfer: i64) -> i64 {
    if target_energy >= target { return 0 }
    deplete_buffer(stored, energy_to_target(target, target_energy, max_transfer)).moved
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn output_respects_the_original_target_buffer_and_per_tick_limit() {
        assert_eq!(forward_offer(8, 68, 70, 50), 2);
        assert_eq!(forward_offer(8, 10, 70, 50), 8);
        assert_eq!(forward_offer(80, 10, 70, 50), 50);
        assert_eq!(forward_offer(8, 70, 70, 50), 0);
    }

    #[test]
    fn all_six_interface_faces_select_the_adjacent_receiver() {
        for (facing, _, delta) in [
            ("north", Direction::North, [0, 0, -1]),
            ("east", Direction::East, [1, 0, 0]),
            ("south", Direction::South, [0, 0, 1]),
            ("west", Direction::West, [-1, 0, 0]),
            ("up", Direction::Up, [0, 1, 0]),
            ("down", Direction::Down, [0, -1, 0]),
        ] {
            assert_eq!(direction(&format!("sgjourney:basic_interface[facing={facing}]")).unwrap().1, delta);
        }
    }
}

pub(super) fn configure(host:&mut dyn ServerHost,be:BlockEntityRef,target:i64)->bool {
    target>=0 && be.merge_data(host,Compound::from([(TARGET_KEY.into(),Tag::Long(target))])).is_ok()
}
pub(super) fn inspect(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,state:&str,id:&str,data:&Compound)->Option<([i64;4],Option<Pos>)>{
    let p=profile(id)?;
    let (_,d)=direction(state)?;
    let at=std::array::from_fn(|i|pos[i]+d[i]);
    let gate=power::base_at_port(host,level,at);
    let output=gate.and_then(|b|power::stored_at(host,level,b)).or_else(||crate::ring_energy::at(host,level,at)?.stored(host)).unwrap_or(-1);
    Some(([value(data,TARGET_KEY,DEFAULT_TARGET),value(data,ENERGY_KEY,0),p.capacity,output],gate))
}
pub(super) fn charge_cell(host:&mut dyn ServerHost,level:LevelRef,pos:Pos,id:&str){
    let Some(p)=profile(id) else{return};
    let Some(be)=host.block_entity(level,pos) else{return};
    let Some(stack)=be.item_slot(host,0).ok().flatten() else{return};
    let Some(data)=be.data(host) else{return};
    let before=value(&data,ENERGY_KEY,0);
    let offer=p.receive.min(p.capacity.saturating_sub(before));
    if offer<=0{return}
    let _:Result<(),()>=host.transaction(|h,tx|{
        let (fresh,amount)=if crate::energy_items::is_zpm(h,&stack){
            if !ZERO_POINT_INPUT{return Err(())}
            crate::energy_items::debit_dhd_zpm(stack,offer).ok_or(())?
        }else{
            let slot=h.scratch_slots(tx,stack).map_err(|_|())?.ok_or(())?;
            let cap=slot.capability(h,&mod_api::ITEM_ENERGY).ok_or(())?;
            let limit=offer.min(i64::from(i32::MAX)) as u32;
            let n=cap.extract(h,tx,limit);
            if n==0||n>limit{return Err(())}
            let (stack,spill)=h.scratch_take_slots(tx,&slot).ok_or(())?;
            if spill.is_some(){return Err(())}
            (stack.ok_or(())?,i64::from(n))
        };
        if amount<=0 || amount>offer || !be.set_item_slot(h,tx,0,Some(fresh)).map_err(|_|())?{return Err(())}
        update(h,be,before+amount)
    });
}
