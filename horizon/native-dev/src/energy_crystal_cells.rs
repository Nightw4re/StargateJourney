//! The original EnergyCrystalItem.Energy exposes the stack's long energy component.
use mod_api::{Registrar,EnergyHandler,ServerHost,Transaction,Tag};
use crate::naquadah_generators::ENERGY_CRYSTALS;
use mod_api::{ItemPlace,ItemComponentHandler,ComponentId};
use crate::energy::{EnergyStorage,ENERGY_COMPONENT};

pub(super) fn register(registrar:&mut dyn Registrar) {
    for &(id,_,_) in ENERGY_CRYSTALS {
        registrar.item_capability(&mod_api::ITEM_ENERGY,id,move |_,place|
            Some(Box::new(Cell{place:place.clone(),id})));
    }
}
struct Cell{place:ItemPlace,id:&'static str}
impl Cell {
    fn component(&self)->ItemComponentHandler{
        ItemComponentHandler::new(self.place.clone(),ComponentId::new(ENERGY_COMPONENT).expect("generated energy component"))
    }
    fn storage(&self,h:&mut dyn ServerHost)->EnergyStorage {
        let stored=match self.component().read(h){Some(Tag::Long(n))=>n,_=>0};
        let (capacity,limit)=crate::crystal_settings::storage(self.id,false).expect("registered energy crystal");
        EnergyStorage{stored,capacity,max_receive:limit,max_extract:limit}
    }
    fn move_energy(&self,h:&mut dyn ServerHost,tx:&Transaction,count:u32,insert:bool)->u32 {
        if self.place.amount(h)!=1 {return 0}
        let amount=i64::from(count.min(i32::MAX as u32));
        let storage=self.storage(h);
        let plan=if insert{storage.receive(amount)}else{storage.extract(amount)};
        if plan.moved>0 && self.component().write(h,tx,Some(Tag::Long(plan.stored_after))){
            plan.moved as u32
        }else{0}
    }
}
impl EnergyHandler for Cell{
    fn amount(&self,h:&mut dyn ServerHost)->u32{self.storage(h).stored.clamp(0,i64::from(i32::MAX)) as u32}
    fn capacity(&self,host:&mut dyn ServerHost)->u32{self.storage(host).capacity.min(i64::from(i32::MAX)) as u32}
    fn insert(&self,h:&mut dyn ServerHost,tx:&Transaction,n:u32)->u32{self.move_energy(h,tx,n,true)}
    fn extract(&self,h:&mut dyn ServerHost,tx:&Transaction,n:u32)->u32{self.move_energy(h,tx,n,false)}
}

