//! Expose the Java energy-item handler without exposing the six crystal slots to hoppers.
use mod_api::{BlockEntityRef,BlockSide,BlockEntityTypeKey,HostTransaction,ItemResource,ItemStack,Registrar,ResourceHandler,ServerHost,Tag,Transaction};

struct Inventory {side:BlockSide,slot:u32}

pub(crate) fn register(registrar:&mut dyn Registrar,kind:&BlockEntityTypeKey,id:&str,slot:u32) {
    if !super::ENERGY_INVENTORIES.contains(&id){return}
    registrar.block_entity_capability_before_game(&mod_api::ITEMS,kind,move |_,side|Some(Box::new(Inventory{side,slot})));
}
impl Inventory {
    fn entity(&self,host:&mut dyn ServerHost,index:usize)->Option<BlockEntityRef>{
        if index!=0{return None}
        let be=host.block_entity(self.side.level,self.side.pos)?;
        let data=be.data(host)?;
        let protected=matches!(data.get(&super::PROTECTED.into()),Some(Tag::Byte(n)) if *n!=0);
        if !super::allows_energy_inventory(protected){return None}
        crate::ring_route::migrate_slots(host,be,&data,self.slot).ok()?;
        Some(be)
    }
    fn stack(&self,host:&mut dyn ServerHost,index:usize)->Option<ItemStack>{
        self.entity(host,index)?.item_slot(host,self.slot).ok().flatten()
    }
}
impl ResourceHandler<ItemResource> for Inventory {
    fn size(&self,host:&mut dyn ServerHost)->usize{usize::from(self.entity(host,0).is_some())}
    fn resource(&self,host:&mut dyn ServerHost,index:usize)->Option<ItemResource>{
        self.stack(host,index).as_ref().map(ItemResource::of)
    }
    fn amount(&self,host:&mut dyn ServerHost,index:usize)->u32{
        self.stack(host,index).as_ref().map_or(0,ItemStack::count)
    }
    fn is_valid(&self,host:&mut dyn ServerHost,index:usize,resource:&ItemResource)->bool{
        if self.entity(host,index).is_none(){return false}
        let Some(stack)=resource.to_stack(1) else{return false};
        host.transaction(|host,tx|->Result<bool,()>{
            let temp=host.scratch_slots(tx,stack).map_err(|_|())?.ok_or(())?;
            Ok(temp.capability(host,&mod_api::ITEM_ENERGY).is_some())
        })==Ok(true)
    }
    fn capacity(&self,host:&mut dyn ServerHost,index:usize,resource:&ItemResource)->u32{
        if self.is_valid(host,index,resource){super::ENERGY_SLOT_LIMIT.min(host.max_stack_size(resource.item()).unwrap_or(0))}else{0}
    }
    fn insert(&self,host:&mut dyn ServerHost,tx:&Transaction,index:usize,resource:&ItemResource,amount:u32)->u32{
        let Some(be)=self.entity(host,index)else{return 0};
        let Ok(previous)=be.item_slot(host,self.slot)else{return 0};
        if previous.as_ref().is_some_and(|s|!resource.matches(s)){return 0}
        let old=previous.as_ref().map_or(0,ItemStack::count);
        let moved=amount.min(self.capacity(host,index,resource).saturating_sub(old));
        if moved==0{return 0}
        let Some(stack)=resource.to_stack(old+moved)else{return 0};
        if matches!(be.set_item_slot(host,tx,self.slot,Some(stack)),Ok(true)){moved}else{0}
    }
    fn extract(&self,host:&mut dyn ServerHost,tx:&Transaction,index:usize,resource:&ItemResource,amount:u32)->u32{
        let Some(be)=self.entity(host,index)else{return 0};
        let Some(previous)=self.stack(host,index).filter(|s|resource.matches(s))else{return 0};
        let moved=amount.min(previous.count());
        if moved==0{return 0}
        let keep=resource.to_stack(previous.count()-moved);
        if matches!(be.set_item_slot(host,tx,self.slot,keep),Ok(true)){moved}else{0}
    }
}
