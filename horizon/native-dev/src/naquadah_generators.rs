//! Registry-driven fuel rods, generator reaction ticks and sided block energy.
use mod_api::{
    AttachmentCodec, AttachmentType, BlockEntityPart, BlockEntityPartState, BlockEntityRef,
    BlockEntityTickEvent, BlockEntityTicksEvent, BlockPart, BlockSide, BlockState, ClientHost,
    Compound, Direction, ENERGY, EnergyHandler, Host, HostTransaction, InteractionResult, ItemBarEvent,
    ItemPart, ItemResource, ItemStack, LevelHost, LevelRef, MenuContainer, MenuPart, MenuSlotRulesEvent,
    ModContainer, Registrar, ResourceHandler, Screen, ScreenDrawEvent, ScreenEvent, ServerHost,
    StateForPlacementEvent, Tag, Text, TooltipEvent, Transaction, UseWithoutItemEvent,
};
use crate::energy::EnergyRules;
use crate::milky_way::{power::LONG_ENERGY, property};
use crate::machines::MachineProgressRules;

#[derive(Clone, Copy)]
struct Setting {
    key: &'static str,
    default: i64,
    min: i64,
    max: i64,
}

#[derive(Clone, Copy)]
struct Device {
    id: &'static str,
    entity: &'static str,
    period: Setting,
    rate: Setting,
    capacity: Setting,
    limit: Setting,
    external_fe: bool,
    external_items: bool,
}
#[derive(Clone,Copy)]
struct DhdProfile {id:&'static str,capacity:i64,receive:i64,transfer:i64,cost:i64}
pub(crate) fn dhd_button_cost(id:&str)->Option<i64>{
    DHD_PROFILES.iter().find(|p|p.id==id).map(|p|p.cost)
}
#[path="dhd_energy_relay.rs"] pub(crate) mod relay;
include!("naquadah_generators_generated.rs");
#[path="naquadah_generator_inventory.rs"] mod inventory;
#[path="naquadah_generator_placement.rs"] mod placement;
#[path="naquadah_generator_settings.rs"] pub(crate) mod settings;
#[path="naquadah_dhd_core.rs"] pub(crate) mod dhd;
type Pos=[i32;3];

pub(crate) fn components(event:&mut mod_api::ComponentTypesEvent<'_>){
    event.types.extend([FUEL.to_owned(),CORE_PROGRESS.to_owned(),FUSION_FUEL.to_owned()]);
}

pub(crate) fn register(r:&mut dyn Registrar){
    settings::register(r);
    let fusion=r.item_key(FUSION);
    r.item_part(fusion,FusionMeter);
    for &(id,kind) in &[(ROD,false),(CORE,true)] {
        let key=r.item_key(id);
        r.item_part(key, Meter{core:kind});
    }
    for &device in DEVICES {
        let key=r.block_key(device.id);
        let kind=r.block_entity_type(device.entity).blocks(&[device.id]).build();
        let item = r.item_key(device.id);
        r.item_part(item, placement::GeneratorItem(device));
        r.block_container(&key,ModContainer {slots:1,inputs:vec![],outputs:vec![],menu:Some(device.id.into()),..Default::default()});
        r.menu_part(device.id,Slots);
        r.block_entity_capability_before_game(&mod_api::ITEMS,&kind,move |_,side|
            Some(Box::new(inventory::Inventory {side,exposed:device.external_items})));
        if device.external_fe {
            r.block_entity_capability(&ENERGY,&kind,move |host,side| {
                let direction=side.side?;
                device.ports(host,side.level,side.pos)?.1.contains(&direction)
                    .then(|| Box::new(Output(device,side)) as Box<dyn EnergyHandler>)
            });
        }
        // Registering the entity part also attaches Device's block hooks.
        if let Err(err)=r.block_entity_part_with_state(&kind,device) {eprintln!("Generator {}: {err:?}",device.id);}
    }
}

static SAVED: AttachmentType<Compound> = AttachmentType {namespace:"sgjourney",name:"naquadah_generator",
    default:Compound::new,codec:Some(AttachmentCodec{encode:|data|Ok(data.clone()),decode:|data|Ok(data.clone())}),
    copy_on_death:false,sync:false};
impl BlockEntityPartState for Device {type Data=Compound;const DATA:&'static AttachmentType<Compound>=&SAVED;}

fn number(n:&Compound,key:&str)->i64{
    match n.get(&key.into()){Some(Tag::Int(n))=>i64::from(*n),Some(Tag::Long(n))=>*n,_=>0}
}
fn fuel(stack:&ItemStack, maximum: i32)->i32 {
    stack.components().and_then(|c|c.as_nbt().get(&FUEL.into())).and_then(|t|
        if let Tag::Int(n)=t{Some(*n)}else{None}).unwrap_or(maximum)
}
pub(crate) fn creative_rod(host: &dyn Host, capacity: i32) -> Option<ItemStack> {
    let mut stack = ItemStack::new(host.item_key(&mod_api::Identifier::parse(ROD).ok()?)?, 1)?;
    fuel_after(&mut stack, capacity).then_some(stack)
}

fn fuel_after(stack:&mut ItemStack,value:i32)->bool{
    stack.apply_components(&Compound::from([(FUEL.into(),Tag::Int(value))])).is_ok()
}
fn core_progress(stack:&ItemStack)->i64 {
    stack.components().and_then(|c|c.as_nbt().get(&CORE_PROGRESS.into())).and_then(|t|
        if let Tag::Long(n)=t{Some(*n)}else{None}).unwrap_or(CORE_DEFAULT)
}
fn offset(pos:Pos,dir:Direction)->Pos{
    let [x,y,z]=pos;match dir {Direction::Down=>[x,y-1,z],Direction::Up=>[x,y+1,z],Direction::North=>[x,y,z-1],
        Direction::South=>[x,y,z+1],Direction::West=>[x-1,y,z],Direction::East=>[x+1,y,z]}
}
impl Device {
    fn ports(self, host: &dyn Host, level: LevelRef, pos: Pos) -> Option<(&'static [Direction], &'static [Direction])> {
        let state = host.block_state_string(level.block_state(host, pos)?)?;
        let orientation = property(&state, "orientation")?;
        GENERATOR_PORTS.iter().find(|row| row.0 == orientation).map(|row| (row.1, row.2))
    }
    fn values(self,host:&mut dyn ServerHost,entity:BlockEntityRef)->Option<(i32,i64)>{
        let saved=Device::state(host,entity).ok()?;
        let source=if saved.contains_key(&SAVED_ENERGY.into()){saved}else{entity.data(host)?};
        Some((number(&source,PROGRESS) as i32,number(&source,SAVED_ENERGY)))
    }
    fn save(host:&mut dyn ServerHost,entity:BlockEntityRef,progress:i32,energy:i64)->Result<(),()> {
        Device::edit_state(host,entity,|_,data|{
            data.insert(PROGRESS.into(),Tag::Int(progress)); data.insert(SAVED_ENERGY.into(),Tag::Long(energy));
        }).map_err(|_|())
    }
    fn react(self,host:&mut dyn ServerHost,entity:BlockEntityRef,active:bool)->Option<()>{
        let (progress,energy)=self.values(host,entity)?;
        let rod=entity.item_slot(host,0).ok()?.filter(|s|s.item().id(host)==ROD);
        let max_fuel = settings::server(ROD_FUEL) as i32;
        let fueled=rod.as_ref().is_some_and(|stack|fuel(stack, max_fuel)>0);
        let capacity = settings::server(self.capacity);
        let after_generation = EnergyRules::generation_total(energy, settings::server(self.rate));
        let can_generate = EnergyRules::generation_fits(after_generation, capacity);
        let can_store = MachineProgressRules::generator_can_store(energy, capacity, can_generate);
        let action=MachineProgressRules::generator_action(active, fueled, progress,
            settings::server(self.period), can_store);
        if action==0{return Some(())}
        host.transaction(|host,tx|{
            if action==1 {
                let mut stack=rod.ok_or(())?;
                let remaining=fuel(&stack, max_fuel)-1;
                if !fuel_after(&mut stack,remaining)||!matches!(entity.set_item_slot(host,tx,0,Some(stack)),Ok(true)){return Err(())}
            }
            if action==3 {Self::save(host,entity,0,energy)}
            else {Self::save(host,entity,progress.wrapping_add(1),if can_generate { after_generation } else { energy })}
        }).ok()
    }
    fn emit(self,host:&mut dyn ServerHost,level:LevelRef,pos:Pos,entity:BlockEntityRef){
        let Some((directions, _)) = self.ports(host, level, pos) else { return };
        for &direction in directions {
            let other=offset(pos,direction);
            if host.block_entity(level,other).is_none(){continue}
            let side = Some(direction.opposite());
            let internal = level.capability(host, &LONG_ENERGY, other, side);
            let external = if internal.is_none() { level.capability(host, &ENERGY, other, side) } else { None };
            if internal.is_none() && external.is_none() { continue }
            let Some((progress,energy))=self.values(host,entity)else{return};
            let offered=energy.min(settings::server(self.limit));
            if offered<=0{break}
            let _:Result<(),()>=host.transaction(|host,tx|{
                let accepted = if let Some(destination) = internal {
                    destination.insert(host, offered, false)?
                } else if let Some(destination) = external {
                    i64::from(destination.insert(host, tx, regular_energy(offered)))
                } else {
                    return Err(())
                };
                if !(0..=offered).contains(&accepted){return Err(())}
                if accepted>0{Self::save(host,entity,progress,energy-accepted)?}
                Ok(())
            });
        }
    }
}

fn regular_energy(amount: i64) -> u32 {
    // Horizon's external capability represents energy with an unsigned count.
    EnergyRules::regular_energy(amount.max(0)) as u32
}

struct Output(Device,BlockSide);
impl EnergyHandler for Output{
    fn amount(&self,h:&mut dyn ServerHost)->u32{h.block_entity(self.1.level,self.1.pos).and_then(|e|self.0.values(h,e)).map_or(0,|(_,n)|regular_energy(n))}
    fn capacity(&self,_:&mut dyn ServerHost)->u32{regular_energy(settings::server(self.0.capacity))}
    fn insert(&self,_:&mut dyn ServerHost,_:&Transaction,_:u32)->u32{0}
    fn extract(&self,h:&mut dyn ServerHost,_:&Transaction,request:u32)->u32{
        let Some(e)=h.block_entity(self.1.level,self.1.pos)else{return 0};
        let Some((p,n))=self.0.values(h,e)else{return 0};
        let requested = i64::from(regular_energy(i64::from(request)));
        let moved = n.min(requested).min(settings::server(self.0.limit));
        if moved>0 && Device::save(h,e,p,n-moved).is_ok(){moved as u32}else{0}
    }
}

struct Slots;
#[mod_api::horizon_part]
impl MenuPart for Slots {
    fn menu_slot_rules(&self,host:&dyn Host,e:&mut MenuSlotRulesEvent<'_>){
        if e.container==MenuContainer::Main && e.slot==0 {e.may_place &= e.stack.item().id(host)==ROD;e.max_stack=e.max_stack.min(1)}
    }
}
#[mod_api::horizon_part]
impl BlockPart for Device {
    fn state_for_placement(&self,host:&dyn LevelHost,e:&mut StateForPlacementEvent<'_>)->Option<Option<BlockState>>{
        let face=match e.context.face{Direction::Up=>"up",Direction::Down=>"down",Direction::East=>"east",
            Direction::West=>"west",Direction::North=>"north",Direction::South=>"south"};
        let top=if matches!(face,"up"|"down"){["north","east","south","west"][((e.context.yaw/90.+0.5).floor() as i32).rem_euclid(4) as usize]}else{"up"};
        Some(host.state_with_property(e.state,"orientation",&format!("{face}_{top}")))
    }
    fn use_without_item(&self,h:&mut dyn ServerHost,e:&mut UseWithoutItemEvent<'_>)->Option<InteractionResult>{
        if h.player(e.click.player)?.entity().is_shift_key_down(h)?{
            let state=h.block_state_string(e.state)?;
            let next=if property(&state,"active")?=="true"{"false"}else{"true"};
            h.set_block_property_with(e.click.pos,"active",next,3);
            Some(InteractionResult::SuccessServer)
        }else{crate::machines::open_machine_menu(h,e,1)}
    }
    fn on_block_exploded(&self, host: &mut dyn ServerHost, event: &mut mod_api::OnBlockExplodedEvent<'_>) {
        crate::machines::harvest::exploded(host, event);
    }
    fn on_destroyed_by_player(&self,h:&mut dyn ServerHost,e:&mut mod_api::OnDestroyedByPlayerEvent<'_>)->Option<bool>{
        Some(inventory::harvest(*self,h,e).is_some())
    }
}
#[mod_api::horizon_part]
impl BlockEntityPart for Device {
    fn block_entity_on_load(&self, side: mod_api::HostSide<'_>, event: &mut mod_api::BlockEntityOnLoadEvent) {
        if let mod_api::HostSide::Server(host) = side {
            placement::load(host, event.entity);
        }
    }
    fn block_entity_ticks(&self,_:&dyn Host,e:&mut BlockEntityTicksEvent<'_>){e.ticks=true}
    fn block_entity_tick(&self,h:&mut dyn ServerHost,e:&mut BlockEntityTickEvent<'_>){
        let Some(level)=h.level(h.dimension())else{return};
        let Some(entity)=h.block_entity(level,e.pos)else{return};
        let Some(state)=level.block_state(h,e.pos).and_then(|s|h.block_state_string(s))else{return};
        self.react(h,entity,property(&state,"active")==Some("true"));
        self.emit(h,level,e.pos,entity);
        if let Some((p,n))=self.values(h,entity){
            let values = menu_values(p, n, settings::server(self.period), settings::server(self.capacity));
            if entity.data_slots(h).as_ref()!=Some(&values){let _=entity.set_data_slots(h,values);}
        }
    }
    fn screen(&self,_:&dyn Host,_:&mut ScreenEvent<'_>)->Option<Screen>{Some(Screen{width:176.,height:166.,
        inventory_x:INVENTORY[0],inventory_y:INVENTORY[1],slots:vec![Some(ROD_SLOT)],own_background:true,..Default::default()})}
    fn screen_draw(&self,_:&dyn ClientHost,e:&mut ScreenDrawEvent<'_>){
        let [x,y]=e.origin;e.draw.sprite(GUI,[0.,0.,176.,167.],[x,y,176.,167.],None);
        if e.data.len()<14{return}
        let progress = decode_menu_words(&e.data[..2]) as i32;
        let energy = decode_menu_words(&e.data[2..6]);
        let period = decode_menu_words(&e.data[6..10]);
        let capacity = decode_menu_words(&e.data[10..14]);
        for ([px,py,u,v,width,height],fraction) in GAUGES.into_iter().zip([
            progress as f32 / period as f32, energy as f32 / capacity as f32,
        ]){
            let w=(width*fraction).round();
            if w>0.{e.draw.sprite(GUI,[u,v,w,height],[x+px,y+py,w,height],None);}
        }
    }
}

fn menu_values(progress: i32, energy: i64, period: i64, capacity: i64) -> Vec<i32> {
    let words = |value: i64, count| (0..count).map(move |word| (value >> (16 * word)) as i16 as i32);
    words(i64::from(progress), 2).chain(words(energy, 4))
        .chain(words(period, 4)).chain(words(capacity, 4)).collect()
}

fn decode_menu_words(words: &[i32]) -> i64 {
    words.iter().enumerate().fold(0, |value, (index, word)|
        value | (i64::from(*word as u16) << (16 * index)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn generator_menu_preserves_original_64_bit_settings_through_signed_short_slots() {
        let energy = i64::MAX - 1;
        let period = 0x7fff_0080_ffff_8080;
        let words = menu_values(i32::MIN, energy, period, i64::MAX);
        assert_eq!(decode_menu_words(&words[..2]) as i32, i32::MIN);
        assert_eq!(decode_menu_words(&words[2..6]), energy);
        assert_eq!(decode_menu_words(&words[6..10]), period);
        assert_eq!(decode_menu_words(&words[10..]), i64::MAX);
        assert_eq!(regular_energy(energy), i32::MAX as u32);
        assert_eq!(regular_energy(-2), 0);
    }
}

pub(crate) fn tooltip(host:&dyn ClientHost,e:&mut mod_api::ItemTooltipEvent<'_>){
    let id=e.stack.item().id(host);
    let max_fuel = settings::client_rod_fuel();
    let (label,amount,capacity,color)=if id==ROD && e.advanced{(FUEL_LABEL,i64::from(fuel(e.stack, max_fuel)),i64::from(max_fuel),FUEL_COLOR)}
        else if id==CORE{(CORE_LABEL,core_progress(e.stack),CORE_MAX,FUEL_COLOR)}
        else if id==FUSION && SHOW_FUSION{(FUSION_LABEL,i64::from(dhd::fusion_fuel(e.stack)),i64::from(FUSION_CAP),"aqua")}
        else{return};
    let mut line=Text::translate(label,vec![]);line.children.push(Text::literal(format!(": {amount} / {capacity}")));
    line.style.color=Some(color.into());e.lines.push((line,0xffffffff));
}

struct FusionMeter;
#[mod_api::horizon_part]
impl ItemPart for FusionMeter{
    fn item_bar(&self,_:&dyn ClientHost,e:&mut ItemBarEvent<'_>){
        if SHOW_FUSION{*e.bar=Some(((BAR*dhd::fusion_fuel(e.stack) as f32/FUSION_CAP as f32).round() as i32,FUSION_BAR_COLOR));}
    }
}

struct Meter{core:bool}
#[mod_api::horizon_part]
impl ItemPart for Meter {
    fn item_bar(&self,_:&dyn ClientHost,e:&mut ItemBarEvent<'_>){
        let frac=if self.core {
            let p=core_progress(e.stack);if p<=0{return}
            p as f32/CORE_MAX as f32
        }else{
            let max_fuel = settings::client_rod_fuel();
            fuel(e.stack, max_fuel) as f32 / max_fuel as f32
        };
        let h=(frac.max(0.)/HUE*6.).rem_euclid(6.);
        let v=1.-(h.rem_euclid(2.)-1.).abs();
        let (r,g,b)=match h as u32{0=>(1.,v,0.),1=>(v,1.,0.),2=>(0.,1.,v),3=>(0.,v,1.),4=>(v,0.,1.),_=>(1.,0.,v)};
        *e.bar=Some(((frac*BAR).round() as i32,((r*255.)as u32)<<16|((g*255.)as u32)<<8|(b*255.)as u32));
    }
}
