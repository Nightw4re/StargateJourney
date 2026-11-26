use super::*;
pub(super) struct Inventory{pub(super) side:BlockSide,pub(super) exposed:bool}
impl Inventory {
    fn holder(&self,h:&dyn ServerHost)->Option<BlockEntityRef>{h.block_entity(self.side.level,self.side.pos)}
    fn stack(&self,h:&dyn ServerHost)->Option<ItemStack>{self.holder(h)?.item_slot(h,0).ok()?}
}
impl ResourceHandler<ItemResource> for Inventory {
    fn size(&self,_:&mut dyn ServerHost)->usize{usize::from(self.exposed)}
    fn resource(&self,h:&mut dyn ServerHost,slot:usize)->Option<ItemResource>{if self.exposed&&slot==0{self.stack(h).as_ref().map(ItemResource::of)}else{None}}
    fn amount(&self,h:&mut dyn ServerHost,slot:usize)->u32{u32::from(self.resource(h,slot).is_some())}
    fn capacity(&self,_:&mut dyn ServerHost,slot:usize,_:&ItemResource)->u32{u32::from(self.exposed&&slot==0)}
    fn is_valid(&self,h:&mut dyn ServerHost,slot:usize,r:&ItemResource)->bool{self.exposed&&slot==0&&r.item().id(h)==ROD}
    fn insert(&self,h:&mut dyn ServerHost,tx:&Transaction,slot:usize,r:&ItemResource,n:u32)->u32{
        if n==0||!self.is_valid(h,slot,r){return 0}
        let Some(entity)=self.holder(h)else{return 0};
        if !matches!(entity.item_slot(h,0),Ok(None)){return 0}
        let Some(stack)=r.to_stack(1)else{return 0};
        u32::from(matches!(entity.set_item_slot(h,tx,0,Some(stack)),Ok(true)))
    }
    fn extract(&self,h:&mut dyn ServerHost,tx:&Transaction,slot:usize,r:&ItemResource,n:u32)->u32{
        if !self.exposed||slot!=0||n==0{return 0}
        let Some(entity)=self.holder(h)else{return 0};
        let Ok(Some(stack))=entity.item_slot(h,0)else{return 0};
        if !stack.is_stackable_with(r.as_stack()){return 0}
        u32::from(matches!(entity.set_item_slot(h,tx,0,None),Ok(true)))
    }
}

pub(super) fn harvest(device:Device,h:&mut dyn ServerHost,e:&mod_api::OnDestroyedByPlayerEvent<'_>)->Option<()> {
    let player=h.player(e.player)?;
    let level=player.level(h)?;
    let entity=h.block_entity(level,e.pos)?;
    let drop=if player.game_mode(h)?==mod_api::GameMode::Creative {None}else{
        let mut data=entity.data(h)?;
        let (progress,energy)=device.values(h,entity)?;
        data.insert("id".into(),Tag::String(device.entity.into()));
        data.insert(PROGRESS.into(),Tag::Int(progress));
        data.insert(SAVED_ENERGY.into(), Tag::Long(energy));
        data.insert(ROD_INVENTORY.into(), Tag::Compound(super::placement::freeze_rod(h, entity)?));
        let key=h.item_key(&mod_api::Identifier::parse(device.id).ok()?)?;
        let mut stack=ItemStack::new(key,1)?;
        stack.apply_components(&Compound::from([("minecraft:block_entity_data".into(),Tag::Compound(data))])).ok()?;
        Some(stack)
    };
    let air=h.block_state_id("minecraft:air")?;
    h.transaction(|h,_|{
        if let Some(stack)=drop {
            let [x,y,z]=e.pos.map(|n|f64::from(n)+0.5);
            if level.spawn_item(h,x,y,z,stack,10).ok().flatten().is_none(){return Err(())}
        }
        let flags=mod_api::BlockUpdateFlags::NEIGHBORS|mod_api::BlockUpdateFlags::CLIENTS|mod_api::BlockUpdateFlags::SKIP_BLOCK_ENTITY_SIDE_EFFECTS;
        if !matches!(level.set_block(h,e.pos,air,flags),Ok(true)){return Err(())}
        Ok(())
    }).ok()
}
