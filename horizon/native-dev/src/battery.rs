//! Placed battery backed by the shared transactional machine attachment.
use super::*;
use crate::energy::{EnergyStorage, format_energy};
use crate::milky_way::power::{LONG_ENERGY, LongEnergyReceiver};
use mod_api::{ ItemBarEvent, ItemPart, StateForPlacementEvent, BlockState, LevelHost, UseItemOnEvent};

include!("battery_generated.rs");
#[path = "battery_settings.rs"]
pub(crate) mod settings;

#[derive(Clone, Copy)]
struct Battery;

pub(super) fn register(registrar:&mut dyn Registrar) {
    let block = registrar.block_key(BLOCK);
    let kind = registrar.block_entity_type(BLOCK).blocks(&[BLOCK]).build();
    registrar.block_container(&block, ModContainer {slots:POS.len(), inputs:vec![], outputs:vec![],
        menu:Some(MENU.to_owned()), ..Default::default()});
    registrar.menu_part(MENU,Battery);
    registrar.block_entity_capability(&ENERGY_CAP,&kind,|_,side|Some(Box::new(Port(side))));
    registrar.block_entity_capability(&crate::pda::READING,&kind,|_,side|Some(Box::new(Port(side))));
    registrar.block_capability(&LONG_ENERGY,&block,|_,side,_,_|Some(Box::new(Port(side))));
    // Registering the entity part also attaches Battery's block hooks.
    if let Err(err)=registrar.block_entity_part_with_state(&kind,Battery) {
        eprintln!("[StargateJourney] Battery entity registration failed: {err:?}");
    }
    harvest::register_battery_item(registrar,BLOCK);
    let item=registrar.item_key(BLOCK);
    registrar.item_part(item,Battery);
}

impl BlockEntityPartState for Battery {
    type Data = Compound;
    const DATA:&'static AttachmentType<Compound> = &SAVED;
}

fn stored(host:&dyn ServerHost,entity:BlockEntityRef)->Option<i64>{
    let data=Battery::state(host,entity).ok()?;
    let amount=if data.contains_key(&ENERGY.into()) {number(&data,ENERGY)} else {number(&entity.data(host)?,ENERGY)};
    Some(amount)
}

fn save(host:&mut dyn ServerHost, entity:BlockEntityRef, amount:i64)->Option<()>{
    Battery::edit_state(host,entity,|_,data|{data.insert(ENERGY.into(),Tag::Long(amount));}).ok()
}

fn buffer(stored:i64)->EnergyStorage{
    let limits=settings::server();
    EnergyStorage{stored,capacity:limits.capacity,max_receive:limits.transfer,max_extract:limits.transfer}
}

struct Port(BlockSide);

impl Port {
    fn transfer(&self,h:&mut dyn ServerHost, request:i64,input:bool)->Option<i64>{
        let entity=h.block_entity(self.0.level,self.0.pos)?;
        let store=buffer(stored(h,entity)?);
        let result=if input{store.receive(request)}else{store.extract(request)};
        // Native item/block capabilities report unsigned transfers. An imported
        // signed charge can overflow Java's free-space calculation.
        if result.moved <= 0 { return Some(0) }
        save(h,entity,result.stored_after)?;
        Some(result.moved)
    }
}
impl LongEnergyReceiver for Port {
    fn insert(&self,h:&mut dyn ServerHost,amount:i64,zero_point:bool)->Result<i64,()>{
        if zero_point && !settings::server().accepts_zpm {return Ok(0)}
        self.transfer(h,amount,true).ok_or(())
    }
}
impl crate::pda::EnergyReading for Port {
    fn true_amount(&self, host: &mut dyn ServerHost) -> Option<i64> {
        host.block_entity(self.0.level,self.0.pos).and_then(|entity|stored(host,entity))
    }
}
impl EnergyHandler for Port {
    fn amount(&self,h:&mut dyn ServerHost)->u32 {
        crate::pda::EnergyReading::true_amount(self,h).unwrap_or(0).clamp(0,i64::from(i32::MAX)) as u32
    }
    fn capacity(&self,_:&mut dyn ServerHost)->u32 {settings::server().capacity.min(i64::from(i32::MAX)) as u32}
    fn insert(&self,h:&mut dyn ServerHost,_:&Transaction,n:u32)->u32 {self.transfer(h,i64::from(n),true).unwrap_or(0) as u32}
    fn extract(&self,h:&mut dyn ServerHost,_:&Transaction,n:u32)->u32 {self.transfer(h,i64::from(n),false).unwrap_or(0) as u32}
}

fn transfer_slot(host:&mut dyn ServerHost,entity:BlockEntityRef,index:u32,input:bool)->Option<()> {
    let before=stored(host,entity)?;
    let storage=buffer(before);
    let limit=if input {storage.receive(storage.max_receive)} else {storage.extract(storage.max_extract)}.moved;
    let original=entity.item_slot(host,index).ok()??;
    if limit<=0 {return Some(())}
    let transferred:Result<(),()> = host.transaction(|h,tx|{
        let (updated,amount)=if input && crate::energy_items::is_zpm(h,&original) {
            if !settings::server().accepts_zpm{return Err(())}
            crate::energy_items::debit_dhd_zpm(original.clone(),limit).ok_or(())?
        } else {
            let slot=h.scratch_slots(tx,original.clone()).map_err(|_|())?.ok_or(())?;
            let cap=slot.capability(h,&ITEM_ENERGY).ok_or(())?;
            let request=limit.min(i64::from(i32::MAX)) as u32;
            let n=if input{cap.extract(h,tx,request)}else{cap.insert(h,tx,request)};
            if n==0 || n>request{return Err(())}
            let (stack,spill)=h.scratch_take_slots(tx,&slot).ok_or(())?;
            if spill.is_some(){return Err(())}
            (stack.ok_or(())?,i64::from(n))
        };
        if !entity.set_item_slot(h,tx,index,Some(updated)).map_err(|_|())?{return Err(())}
        save(h,entity,if input{before+amount}else{before-amount}).ok_or(())
    });
    transferred.ok()
}

fn component(host:&dyn Host, stack:&ItemStack, key:&str)->Option<Tag>{
    if let Some(components) = stack.components() {
        let patch = components.as_nbt();
        if let Some(value) = patch.get(&key.into()) { return Some(value.clone()) }
        if patch.contains_key(&format!("!{key}").as_str().into()) { return None }
    }
    host.item_default_component(stack.item(), key)
}

fn component_charge(host:&dyn Host,stack:&ItemStack)->Option<i64>{
    match component(host,stack,crate::energy::ENERGY_COMPONENT) {
        Some(Tag::Long(value)) => Some(value),
        _ => None,
    }
}

fn amount_on_item(host:&dyn Host,stack:&ItemStack)->i64 {
    let saved = match component(host,stack,"minecraft:block_entity_data") {
        Some(Tag::Compound(data)) => match data.get(&ENERGY.into()) {
            Some(Tag::Long(value)) => Some(*value),
            _ => None,
        },
        _ => None,
    };
    item_charge(saved, component_charge(host,stack))
}

#[mod_api::horizon_part]
impl ItemPart for Battery {
    fn item_bar(&self,host:&dyn ClientHost,e:&mut ItemBarEvent<'_>){
        let charge=amount_on_item(host,e.stack);
        if charge<=0{return}
        let f=charge as f32/settings::client(host).capacity as f32;
        let r=(2.*(1.-f)).min(1.)*255.;
        let g=(2.*f).min(1.)*255.;
        *e.bar=Some(((BAR_WIDTH*f).round() as i32,(r as u32)<<16|(g as u32)<<8));
    }
    fn on_block_placed_by(&self,h:&mut dyn ServerHost,e:&mut mod_api::OnBlockPlacedByEvent<'_>){
        if let Some(level)=h.level(h.dimension()) && let Some(entity)=h.block_entity(level,e.pos){
            let charge = component_charge(h,e.stack).unwrap_or_else(|| amount_on_item(h,e.stack));
            let _=save(h,entity,charge);
        }
    }
    fn tooltip(&self,host:&dyn ClientHost,e:&mut mod_api::TooltipEvent<'_>){
        let mut text=mod_api::Text::translate(LABEL,vec![]);
        text.style.color=Some("dark_red".into());
        text.children.push(mod_api::Text::literal(format!(": {}/{}",format_energy(amount_on_item(host,e.stack)),format_energy(settings::client(host).capacity))));
        e.lines.push((text,0xffffffff));
    }
}

#[mod_api::horizon_part]
impl BlockPart for Battery {
    fn on_block_exploded(&self,host:&mut dyn ServerHost,event:&mut mod_api::OnBlockExplodedEvent<'_>) {
        harvest::exploded(host,event);
    }

    fn state_for_placement(&self,h:&dyn LevelHost,e:&mut StateForPlacementEvent<'_>)->Option<Option<BlockState>>{
        let (sy,cy)=e.context.yaw.to_radians().sin_cos();
        let (sp,cp)=e.context.pitch.to_radians().sin_cos();
        let (x,y,z)=(-sy*cp,-sp,cy*cp);
        let facing=if y.abs()>x.abs().max(z.abs()) {if y>0. {"up"} else {"down"}}
            else if x.abs()>z.abs(){if x>0. {"east"} else {"west"}}
            else if z>0. {"south"}else{"north"};
        Some(h.state_with_property(e.state,"facing",facing))
    }
    fn use_without_item(&self,h:&mut dyn ServerHost,e:&mut UseWithoutItemEvent<'_>)->Option<InteractionResult>{
        open_machine_menu(h,e,POS.len())
    }
    fn use_item_on(&self,h:&mut dyn ServerHost,e:&mut UseItemOnEvent<'_>)->Option<InteractionResult>{
        open_machine_menu(h,&UseWithoutItemEvent{state:e.state,click:e.click},POS.len())
    }
    fn on_destroyed_by_player(&self,h:&mut dyn ServerHost,e:&mut mod_api::OnDestroyedByPlayerEvent<'_>)->Option<bool>{
        harvest::remove(h,e)
    }
}

#[mod_api::horizon_part]
impl MenuPart for Battery {
    fn menu_slot_rules(&self,h:&dyn Host,e:&mut MenuSlotRulesEvent<'_>){
        if e.container==MenuContainer::Main && e.slot<POS.len() {
            e.max_stack=e.max_stack.min(SLOT_LIMIT);
            e.may_place &= ENERGY_ITEMS.contains(&e.stack.item().id(h).as_str());
        }
    }
}

fn display(values:&[i32])->Option<i64>{
    let mut bytes=[0u8;8];
    for (pair,&half) in bytes.chunks_exact_mut(2).zip(values.get(..4)?){pair.copy_from_slice(&(half as i16).to_le_bytes())}
    Some(i64::from_le_bytes(bytes))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn battery_transfers_at_most_one_slot_limit_in_each_direction() {
        let input = buffer(0).receive(TRANSFER + 1);
        assert_eq!((input.moved, input.stored_after), (TRANSFER, TRANSFER));
        let output = buffer(input.stored_after).extract(TRANSFER + 1);
        assert_eq!((output.moved, output.stored_after), (TRANSFER, 0));
        assert_eq!(buffer(0).extract(TRANSFER).moved, 0);
        assert_eq!(buffer(CAPACITY).receive(TRANSFER).moved, 0);
        assert_eq!(buffer(CAPACITY - 7).receive(TRANSFER).moved, 7);
    }

    #[test]
    fn signed_menu_words_preserve_all_energy_bits() {
        for value in [0_i64, 32768, CAPACITY, i64::MAX] {
            let words = value.to_le_bytes().chunks_exact(2)
                .map(|v|i32::from(i16::from_le_bytes([v[0],v[1]]))).collect::<Vec<_>>();
            assert_eq!(display(&words), Some(value));
        }
        assert_eq!(display(&[1,2,3]), None);
    }
}

#[mod_api::horizon_part]
impl BlockEntityPart for Battery {
    fn menu_quick_move(&self, _: &mut dyn ServerHost, _: &mut mod_api::MenuQuickMoveEvent<'_>) -> mod_api::Flow {
        if QUICK_MOVE_SLOTS == 0 { mod_api::Flow::Cancel } else { mod_api::Flow::Continue }
    }
    fn block_entity_ticks(&self,_:&dyn Host,e:&mut BlockEntityTicksEvent<'_>){e.ticks=true}
    fn block_entity_tick(&self,h:&mut dyn ServerHost,e:&mut BlockEntityTickEvent<'_>){
        *e.reply=BlockEntityTickReply::Unchanged;
        let Some(level)=h.level(h.dimension()) else{return};
        let Some(entity)=h.block_entity(level,e.pos) else{return};
        for (index,input) in SLOT_ORDER.into_iter().zip([true,false]){let _=transfer_slot(h,entity,index,input);}
        if let Some(energy)=stored(h,entity){
            let mut values:Vec<i32>=energy.to_le_bytes().chunks_exact(2).map(|v|i32::from(i16::from_le_bytes([v[0],v[1]]))).collect();
            for index in SLOT_ORDER{values.push(i32::from(entity.item_slot(h,index).is_ok_and(|stack|stack.is_some())));}
            if entity.data_slots(h).as_ref()!=Some(&values){let _=entity.set_data_slots(h,values);}
        }
    }
    fn screen(&self,_:&dyn Host,_:&mut ScreenEvent<'_>)->Option<Screen>{
        Some(Screen{width:176.,height:166.,slots:POS.map(Some).to_vec(),inventory_x:INVENTORY[0],inventory_y:INVENTORY[1],own_background:true,own_labels:true,..Default::default()})
    }
    fn screen_draw(&self,host:&dyn ClientHost,e:&mut ScreenDrawEvent<'_>){
        let [x,y]=e.origin;
        e.draw.sprite(GUI,[0.,0.,176.,166.],[x,y,176.,166.],None);
        for (key, label_x, label_y) in [(TITLE, 8., 6.), ("container.inventory", INVENTORY[0], INVENTORY[1]-12.)] {
            if let Ok(label) = host.text_string(&mod_api::Text::translate(key,vec![])) {
                e.draw.text(&label,[x+label_x,y+label_y],0xff404040,false);
            }
        }
        let [px,py,u,v,w,h]=GAUGE;
        let n=(h*display(e.data).unwrap_or(0) as f32/settings::client(host).capacity as f32).round().clamp(0.,h);
        if n>0.{e.draw.sprite(GUI,[u,v,w,n],[x+px,y+py+h-n,w,n],None);}
        for &([px,py,u,v],slot) in HINTS {
            if e.data.get(4+slot).copied().unwrap_or(0)==0{
                e.draw.sprite(GUI,[u,v,16.,16.],[x+px,y+py,16.,16.],None);
            }
        }
    }
    fn screen_tooltip(&self,h:&dyn ClientHost,e:&mut ScreenTooltipEvent<'_>){
        let [x,y,_,_,w,height]=GAUGE;
        if (x..x+w).contains(&e.at[0]) && (y..y+height).contains(&e.at[1]){
            let label=h.text_string(&mod_api::Text::translate(LABEL,vec![])).unwrap_or_else(|_|LABEL.into());
            e.lines.push(format!("{label}: {}/{}",format_energy(display(e.data).unwrap_or(0)),format_energy(settings::client(h).capacity)));
        }
    }
}

