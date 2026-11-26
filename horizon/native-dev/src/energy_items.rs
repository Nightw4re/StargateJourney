//! Horizon capabilities for the Java Vial and Power Cell.

use mod_api::{
    ComponentId, ComponentTypesEvent, Compound, EnergyHandler, FluidResource, Hand, Host,
    HostSide, HostTransaction, ITEM_ENERGY, ITEM_FLUIDS, ITEM_ITEMS, InteractionResult, ItemComponentFluidTank,
    ItemComponentHandler, ItemPart, ItemPlace, ItemResource, ItemStack, Registrar, ResourceHandler,
    ServerHost, Tag, Transaction, UseItemEvent,
};

#[path = "zpm.rs"]
mod zpm;
pub(crate) use zpm::settings as zpm_settings;
pub(crate) use zpm::{debit_dhd_zpm, is_zpm};

use crate::energy::{
    CREATIVE_FUEL_VARIANTS, ENERGY_COMPONENT, FLUID_COMPONENT, POWER_CELL_ITEM,
    VIAL_FUELS, VIAL_ITEM, extract_power_cell, world,
};

pub(crate) fn component_types(event: &mut ComponentTypesEvent<'_>) {
    event.types.extend([ENERGY_COMPONENT.to_owned(), FLUID_COMPONENT.to_owned(), zpm::component_id().to_owned()]);
}

pub(crate) fn register(registrar: &mut dyn Registrar) {
    let cell = registrar.item_key(POWER_CELL_ITEM);
    let vial = registrar.item_key(VIAL_ITEM);
    registrar.item_part(cell, CellUse);
    register_vial_holder(registrar, POWER_CELL_ITEM);
    registrar.item_capability(&ITEM_ENERGY, POWER_CELL_ITEM, |_, place| {
        Some(Box::new(PowerCell(place.clone())))
    });
    registrar.item_capability(&ITEM_FLUIDS, VIAL_ITEM, |_, place| {
        Some(Box::new(vial_tank(place.clone())))
    });
    registrar.item_part(vial, VialAppearance);
    zpm::register(registrar);
}

pub(crate) fn register_vial_holder(registrar: &mut dyn Registrar, item: &'static str) {
    registrar.item_capability(&ITEM_ITEMS, item, move |_, place| {
        Some(Box::new(VialSlot(place.clone(), item)))
    });
    registrar.item_capability(&ITEM_FLUIDS, item, move |_, place| {
        Some(Box::new(HolderFluid(VialSlot(place.clone(), item))))
    });
}

#[path = "ring_creative_generated.rs"]
mod ring_creative;

pub(crate) fn creative_ring(host: &dyn Host, id: &str, energy_field: &str, energy: i64, vial: i32) -> Option<ItemStack> {
    let (_, Tag::Compound(mut entity)) = ring_creative::variants(vial).into_iter().find(|(block, _)| *block == id)? else { return None; };
    entity.insert(energy_field.into(), Tag::Long(energy));
    let data = Tag::Compound(entity);
    let mut stack = make_item(host, id)?;
    stack.apply_components(&Compound::from([("minecraft:block_entity_data".into(), data)])).ok()?;
    Some(stack)
}

pub(crate) fn creative_fuel(host: &dyn Host, cell: bool, fluid: &str, vial: i32) -> Option<ItemStack> {
    if !CREATIVE_FUEL_VARIANTS.contains(&(cell,fluid)) { return None; }
    creative_variant(host, cell, fluid, vial)
}

fn creative_variant(host: &dyn Host, cell: bool, fluid: &str, vial_capacity: i32) -> Option<ItemStack> {
    let fluid = Tag::Compound(Compound::from([
        ("id".into(), Tag::String(fluid.into())),
        ("amount".into(), Tag::Int(vial_capacity)),
    ]));
    let mut vial = make_item(host, VIAL_ITEM)?;
    vial.set_components(Compound::from([(FLUID_COMPONENT.into(), fluid)])).ok()?;
    if !cell {
        return Some(vial);
    }
    let mut cell = make_item(host, POWER_CELL_ITEM)?;
    let contents = vial_container(host, Some(&vial)).ok()??;
    cell.set_components(Compound::from([("minecraft:container".into(), contents)])).ok()?;
    Some(cell)
}

fn make_item(host: &dyn Host, id: &str) -> Option<ItemStack> {
    ItemStack::new(host.item_key(&mod_api::Identifier::parse(id).ok()?)?, 1)
}

fn component(id: &str) -> ComponentId {
    ComponentId::new(id).expect("valid generated component ID")
}

fn vial_tank(place: ItemPlace) -> FilteredTank {
    filtered_tank(place, world::server().vial_capacity as u32, VIAL_FUELS)
}

pub(crate) fn filtered_tank(place: ItemPlace, capacity: u32, fluids: &'static [&'static str]) -> FilteredTank {
    let tank = ItemComponentFluidTank::new(place.clone(), component(FLUID_COMPONENT), capacity);
    FilteredTank { place, tank, fluids }
}

pub(crate) struct FilteredTank {
    fluids: &'static [&'static str],
    place: ItemPlace,
    tank: ItemComponentFluidTank,
}

impl ResourceHandler<FluidResource> for FilteredTank {
    fn size(&self, host: &mut dyn ServerHost) -> usize {
        self.tank.size(host)
    }

    fn resource(&self, host: &mut dyn ServerHost, index: usize) -> Option<FluidResource> {
        self.tank.resource(host, index)
    }

    fn amount(&self, host: &mut dyn ServerHost, index: usize) -> u32 {
        self.tank.amount(host, index)
    }

    fn capacity(&self, host: &mut dyn ServerHost, index: usize, resource: &FluidResource) -> u32 {
        self.tank.capacity(host, index, resource)
    }

    fn is_valid(&self, host: &mut dyn ServerHost, index: usize, resource: &FluidResource) -> bool {
        index == 0 && resource.to_stack(1).key().is_some_and(|key| self.fluids.contains(&key.id(host).as_str()))
    }

    fn insert(
        &self,
        host: &mut dyn ServerHost,
        tx: &Transaction,
        index: usize,
        resource: &FluidResource,
        amount: u32,
    ) -> u32 {
        if !self.is_valid(host, index, resource) || self.place.amount(host) != 1 {
            return 0;
        }
        self.tank.insert(host, tx, index, resource, amount)
    }

    fn extract(
        &self,
        host: &mut dyn ServerHost,
        tx: &Transaction,
        index: usize,
        resource: &FluidResource,
        amount: u32,
    ) -> u32 {
        if self.place.amount(host) != 1 {
            return 0;
        }
        self.tank.extract(host, tx, index, resource, amount)
    }
}

struct VialSlot(ItemPlace, &'static str);

impl VialSlot {
    fn place(&self) -> ItemPlace {
        ItemPlace::Nested { parent: Box::new(self.0.clone()), slot: 0 }
    }

    fn read(&self, host: &mut dyn ServerHost) -> Result<Option<ItemStack>, ()> {
        let cell = self.0.resource(host).ok_or(())?;
        if cell.item().id(host) != self.1 {
            return Err(());
        }
        held_vial(host, &cell)
    }

    fn write(&self, host: &mut dyn ServerHost, tx: &Transaction, stack: Option<&ItemStack>) -> bool {
        let Ok(value) = vial_container(host, stack) else { return false };
        ItemComponentHandler::new(self.0.clone(), component("minecraft:container"))
            .write(host, tx, value)
    }
}

pub(crate) fn held_vial(host: &dyn Host, cell: &ItemResource) -> Result<Option<ItemStack>, ()> {
    let tag = match cell.value(host, &component("minecraft:container")) {
        None => return Ok(None),
        Some(Tag::List(entries)) => entries,
        Some(_) => return Err(()),
    };
    let slot = match tag.as_slice() {
        [] => return Ok(None),
        [Tag::Compound(slot)] => slot,
        _ => return Err(()),
    };
    let Some(Tag::Int(0)) = slot.get(&"slot".into()) else { return Err(()) };
    let Some(Tag::Compound(item)) = slot.get(&"item".into()) else { return Err(()) };
    let vial = ItemStack::from_nbt(host, item).ok_or(())?;
    if vial.item().id(host) != VIAL_ITEM || vial.count() != 1 {
        return Err(());
    }
    Ok(Some(vial))
}

fn vial_container(host: &dyn Host, vial: Option<&ItemStack>) -> Result<Option<Tag>, ()> {
    vial.map(|vial| {
        let item = vial.to_nbt(host).ok_or(())?;
        Ok(Tag::List(vec![Tag::Compound(Compound::from([
            ("slot".into(), Tag::Int(0)),
            ("item".into(), Tag::Compound(item)),
        ]))]))
    }).transpose()
}

impl ResourceHandler<ItemResource> for VialSlot {
    fn size(&self, _: &mut dyn ServerHost) -> usize {
        1
    }

    fn resource(&self, host: &mut dyn ServerHost, index: usize) -> Option<ItemResource> {
        if index != 0 {
            return None;
        }
        self.read(host).ok().flatten().as_ref().map(ItemResource::of)
    }

    fn amount(&self, host: &mut dyn ServerHost, index: usize) -> u32 {
        u32::from(self.resource(host, index).is_some())
    }

    fn capacity(&self, host: &mut dyn ServerHost, index: usize, item: &ItemResource) -> u32 {
        u32::from(index == 0 && item.item().id(host) == VIAL_ITEM)
    }

    fn insert(
        &self, host: &mut dyn ServerHost, tx: &Transaction, index: usize, resource: &ItemResource,
        amount: u32,
    ) -> u32 {
        if amount == 0 || self.capacity(host, index, resource) == 0
            || !matches!(self.read(host), Ok(None))
        {
            return 0;
        }
        u32::from(self.write(host, tx, Some(resource.as_stack())))
    }

    fn extract(
        &self, host: &mut dyn ServerHost, tx: &Transaction, index: usize, resource: &ItemResource,
        amount: u32,
    ) -> u32 {
        if index != 0 || amount == 0 {
            return 0;
        }
        let Ok(Some(vial)) = self.read(host) else { return 0 };
        u32::from(resource.matches(&vial) && self.write(host, tx, None))
    }
}

struct HolderFluid(VialSlot);

impl ResourceHandler<FluidResource> for HolderFluid {
    // Java's holder reads and fills a loaded vial at index zero, but exposes no
    // enumerable tanks and refuses public drain. Energy conversion drains it internally.
    fn size(&self, _: &mut dyn ServerHost) -> usize {
        0
    }

    fn resource(&self, host: &mut dyn ServerHost, index: usize) -> Option<FluidResource> {
        vial_tank(self.0.place()).resource(host, index)
    }

    fn amount(&self, host: &mut dyn ServerHost, index: usize) -> u32 {
        vial_tank(self.0.place()).amount(host, index)
    }

    fn capacity(&self, host: &mut dyn ServerHost, index: usize, resource: &FluidResource) -> u32 {
        if self.0.amount(host, index) == 0 {
            return 0;
        }
        vial_tank(self.0.place()).capacity(host, index, resource)
    }

    fn is_valid(&self, _: &mut dyn ServerHost, _: usize, _: &FluidResource) -> bool {
        false
    }

    fn insert(
        &self, host: &mut dyn ServerHost, tx: &Transaction, index: usize, resource: &FluidResource,
        amount: u32,
    ) -> u32 {
        vial_tank(self.0.place()).insert(host, tx, index, resource, amount)
    }

    fn extract(
        &self, _: &mut dyn ServerHost, _: &Transaction, _: usize, _: &FluidResource, _: u32,
    ) -> u32 {
        0
    }
}

struct PowerCell(ItemPlace);

impl PowerCell {
    fn stored(&self, host: &mut dyn ServerHost) -> i64 {
        let energy = ItemComponentHandler::new(self.0.clone(), component(ENERGY_COMPONENT));
        match energy.read(host) {
            Some(Tag::Long(stored)) => stored,
            _ => 0,
        }
    }
}

impl EnergyHandler for PowerCell {
    fn amount(&self, host: &mut dyn ServerHost) -> u32 {
        self.stored(host).clamp(0, i64::from(i32::MAX)) as u32
    }

    fn capacity(&self, _: &mut dyn ServerHost) -> u32 {
        world::server().capacity.min(i64::from(i32::MAX)) as u32
    }

    fn insert(&self, _: &mut dyn ServerHost, _: &Transaction, _: u32) -> u32 {
        0
    }

    fn extract(&self, host: &mut dyn ServerHost, _: &Transaction, amount: u32) -> u32 {
        if amount == 0 || self.0.amount(host) != 1 {
            return 0;
        }
        let buffered = self.stored(host);
        let vial = VialSlot(self.0.clone(), POWER_CELL_ITEM);
        let tank = vial_tank(vial.place());
        let fluid = tank.resource(host, 0);
        let fuel = fluid.as_ref().and_then(|fluid| {
            let key = fluid.to_stack(1).key()?;
            let available = i32::try_from(tank.amount(host, 0)).ok()?;
            Some((key.id(host), available))
        });
        let requested = i64::from(amount.min(i32::MAX as u32));
        let plan = extract_power_cell(
            world::server(), buffered, fuel.as_ref().map(|(id, amount)| (id.as_str(), *amount)),
            requested,
        );
        let Ok(moved) = u32::try_from(plan.energy.moved) else { return 0 };
        if moved == 0 {
            return 0;
        }
        let result: Result<u32, ()> = host.transaction(|host, tx| {
            if plan.fuel_units > 0 {
                let fluid = fluid.as_ref().ok_or(())?;
                let units = plan.fuel_units as u32;
                if tank.extract(host, tx, 0, fluid, units) != units {
                    return Err(());
                }
            }
            let energy = ItemComponentHandler::new(self.0.clone(), component(ENERGY_COMPONENT));
            energy.write(host, tx, Some(Tag::Long(plan.energy.stored_after)))
                .then_some(moved).ok_or(())
        });
        result.unwrap_or(0)
    }
}

struct CellUse;

pub(crate) fn swap_offhand_vial(host: &mut dyn ServerHost, player: u128, holder_item: &'static str) -> Option<()> {
    // Hand places supply infinite materials in creative. A vial swap replaces
    // both actual slots, including in creative.
    let player_ref = host.player(player)?;
    let selected = i32::try_from(player_ref.selected_slot(host)?).ok()?;
    let main = ItemPlace::PlayerSlot { player, slot: selected };
    let holder = VialSlot(ItemPlace::PlayerSlot { player, slot: -106 }, holder_item);
    let removed = holder.read(host).ok()?;
    let inserted = main.stack(host);
    if inserted.as_ref().is_some_and(|item| item.item().id(host) != VIAL_ITEM || item.count() != 1)
        || (removed.is_none() && inserted.is_none())
    {
        return None;
    }
    let result: Result<(), ()> = host.transaction(|host, tx| {
        if let Some(inserted) = &inserted
            && main.extract(host, tx, &ItemResource::of(inserted), 1) != 1
        {
            return Err(());
        }
        if !holder.write(host, tx, inserted.as_ref()) {
            return Err(());
        }
        if let Some(removed) = &removed
            && main.insert(host, tx, &ItemResource::of(removed), 1) != 1
        {
            return Err(());
        }
        Ok(())
    });
    result.ok()
}

#[mod_api::horizon_part]
impl ItemPart for CellUse {
    fn item_bar(&self, host: &dyn mod_api::ClientHost, e: &mut mod_api::ItemBarEvent<'_>) {
        crate::vial_display::bar(host, e);
    }
    fn tooltip(&self, host: &dyn mod_api::ClientHost, e: &mut mod_api::TooltipEvent<'_>) {
        use crate::energy::format_energy;
        use crate::vial_display::original;
        use mod_api::Text;

        let stored = match e.stack.components()
            .and_then(|components| components.as_nbt().get(&ENERGY_COMPONENT.into()))
        {
            Some(Tag::Long(value)) => *value,
            _ => 0,
        };
        let capacity = format_energy(world::client().capacity);
        let mut buffer = Text::translate(original::CELL_BUFFER, vec![]);
        buffer.style.color = Some(original::CELL_BUFFER_COLOR.into());
        buffer.children.push(Text::literal(format!(": {}/{capacity}", format_energy(stored))));
        e.lines.push((buffer, 0xffffffff));
        crate::vial_display::tooltip(host, e, true);

        let mut description = Text::translate(original::CELL_DESCRIPTION, vec![]);
        description.style.color = Some(original::CELL_DESCRIPTION_COLOR.into());
        e.lines.push((description, 0xffffffff));
        let mut usage = Text::translate(original::CELL_USAGE, vec![]);
        usage.style.color = Some(original::CELL_USAGE_COLOR.into());
        usage.style.italic = Some(true);
        e.lines.push((usage, 0xffffffff));
    }

    fn use_item(&self, side: HostSide<'_>, event: &mut UseItemEvent<'_>) -> Option<InteractionResult> {
        let HostSide::Server(host) = side else { return None };
        if event.hand != Hand::Off {
            return None;
        }
        swap_offhand_vial(host, event.player, POWER_CELL_ITEM)
            .map(|()| InteractionResult::SuccessServer)
    }
}

struct VialAppearance;

#[mod_api::horizon_part]
impl ItemPart for VialAppearance {
    fn tooltip(&self, host: &dyn mod_api::ClientHost, e: &mut mod_api::TooltipEvent<'_>) {
        crate::vial_display::tooltip(host, e, false);
    }

    fn contained_fluid(&self, host: &dyn mod_api::ClientHost, event: &mut mod_api::ContainedFluidEvent<'_>) {
        let Some(Tag::Compound(content)) =
            ItemResource::of(event.stack).value(host, &component(FLUID_COMPONENT))
        else {
            return;
        };
        if let (Some(Tag::String(id)), Some(Tag::Int(amount))) =
            (content.get(&"id".into()), content.get(&"amount".into()))
            && *amount > 0
        {
            *event.fluid = host.fluid_key(&id.to_string_lossy());
        }
    }
}
