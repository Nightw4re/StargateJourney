use std::collections::BTreeSet;
use std::sync::Mutex;

use mod_api::{
    BlockEntityPart, BlockPart, ClientHost, Compound, Host, HostTransaction, ItemKey, ItemStack,
    LevelRef, MenuContainer, MenuPart,
    MenuSlotRulesEvent, ModContainer, Registrar, Screen, ScreenDrawEvent, ScreenEvent, ServerHost,
    ScreenTooltipEvent, Tag, Text,
};

use crate::crystal_effect_rules::CrystalEffectRules;
use crate::dhd_crystals_generated as layout;
use crate::milky_way::Pos;
use crate::milky_way_generated::DHD_LINK_DISTANCE;

#[path = "dhd_generated_loadout.rs"]
mod generated_loadout;
#[path = "dhd_harvest.rs"]
mod harvest;

#[path="energy_crystal_cells.rs"] mod energy_cells;
#[path="dhd_drawer_times.rs"] pub(crate) mod timers;
const MENU: &str = "sgjourney:dhd_crystals";

static TICKS: Mutex<Vec<(LevelRef, Pos, &'static str)>> = Mutex::new(Vec::new());

pub(crate) fn clear() {
    TICKS.lock().unwrap().clear();
}

pub(crate) fn tick(host: &mut dyn ServerHost, level: LevelRef, registry: &crate::gate_registry::GateRegistry) {
    let ready = {
        let mut pending = TICKS.lock().unwrap();
        let (ready, later): (Vec<_>, Vec<_>) = std::mem::take(&mut *pending).into_iter()
            .partition(|&(world, _, _)| world == level);
        *pending = later;
        ready
    };
    for (_, pos, id) in ready {
        let Some(state) = level.block_state(host, pos).and_then(|state| host.block_state_string(state)) else { continue };
        if state.split('[').next() != Some(id) { continue }
        let Some(data) = host.block_entity(level, pos).and_then(|entity| entity.data(host)) else { continue };
        if generated_loadout::on_load(host, level, pos, &data, id, layout::CRYSTAL_SLOTS, layout::SLOTS.len() as u32).is_ok() {
            crate::naquadah_generators::dhd::tick(host, registry, id, pos, layout::CRYSTAL_SLOTS);
        }
    }
}

pub(super) fn register(registrar: &mut dyn Registrar) {
    energy_cells::register(registrar);
    for &(id, texture) in layout::DRAWERS {
        let block = registrar.block_key(id);
        let kind = registrar.block_entity_type(id).blocks(&[id]).build();
        registrar.block_container(&block, ModContainer {
            slots: layout::SLOTS.len(),
            menu: Some(MENU.to_owned()),
            ..Default::default()
        });
        registrar.block_entity_capability(&crate::milky_way::power::LONG_ENERGY,&kind,move |_,side|crate::naquadah_generators::relay::long_input(side,id));
        registrar.block_entity_capability(&mod_api::ENERGY,&kind,move |_,side|crate::naquadah_generators::relay::input(side,id));
        registrar.block_entity_capability(&crate::pda::READING,&kind,move |_,side|crate::naquadah_generators::relay::reading(side,id));
        if let Err(error) = registrar.block_entity_part(&kind, Drawer { texture, id }) {
            eprintln!("[StargateJourney] DHD crystal drawer registration failed: {error:?}");
        }
    }
    let mut resolve = |items: &[&str]| items.iter().map(|id| registrar.item_key(id)).collect();
    let mut power_items=layout::POWER_ITEMS.to_vec();
    power_items.extend_from_slice(crate::naquadah_generators::POWER_ITEM_CAPS);
    power_items.sort_unstable();
    power_items.dedup();
    let rules = SlotRules {
        large: resolve(layout::LARGE_ITEMS),
        small: resolve(layout::SMALL_ITEMS),
        power: resolve(&power_items),
    };
    registrar.menu_part(MENU, rules);
}

pub(super) struct CrystalEffects {
    pub range: i32,
    pub advanced_protocols: bool,
    pub autoclose_ticks: i32,
    pub has_network_restrictions: bool,
    pub networks: BTreeSet<i32>,
    pub energy_target: i64,
    pub max_energy_transfer: i64,
}

pub(super) fn effects(host: &dyn Host, level: LevelRef, pos: Pos, base_range: i32) -> CrystalEffects {
    let drawer = host.block_entity(level, pos);
    effects_from_slots(host, base_range, false, |slot| {
        drawer.and_then(|entity| entity.item_slot(host, slot).ok().flatten())
    })
}

fn effects_from_slots(host: &dyn Host, base_range: i32, client: bool, item: impl Fn(u32) -> Option<ItemStack>) -> CrystalEffects {
    let advanced_protocols = item(layout::PROTOCOL_SLOT).is_some();
    let mut effects = CrystalEffects {
        range: base_range,
        advanced_protocols,
        autoclose_ticks: CrystalEffectRules::autoclose_ticks(advanced_protocols, layout::AUTOCLOSE_TICKS),
        has_network_restrictions: false,
        networks: BTreeSet::new(),
        energy_target: 0,
        max_energy_transfer: 0,
    };
    let target_increases = crate::crystal_settings::targets(client);
    let transfer_rates = crate::crystal_settings::transfer_rates(client);
    let mut energy = [0, 0];
    let mut transfer = [0, 0];
    for stack in layout::EFFECT_SLOTS.filter_map(item) {
        let id = stack.item().id(host);
        if let Some(tier) = layout::communication_tier(&id) {
            let frequency = stack.components().and_then(|components| {
                match components.as_nbt().get(&layout::FREQUENCY_COMPONENT.into()) {
                    Some(Tag::Int(frequency)) => Some(*frequency),
                    _ => None,
                }
            });
            if CrystalEffectRules::contributes_to_communication_range(frequency.is_some()) {
                effects.range += layout::COMMUNICATION_BONUSES[tier];
            } else if let Some(frequency) = frequency {
                effects.networks.insert(frequency);
            }
        } else if let Some(tier) = layout::energy_tier(&id) {
            energy[tier] += 1;
            effects.energy_target = effects.energy_target.wrapping_add(target_increases[tier]);
        } else if let Some(tier) = layout::transfer_tier(&id) {
            transfer[tier] += 1;
            effects.max_energy_transfer = effects.max_energy_transfer.wrapping_add(transfer_rates[tier]);
        } else if layout::control_tier(&id).is_some() {
            effects.has_network_restrictions = true;
        }
    }
    if CrystalEffectRules::has_unlimited_energy_limit(energy[0], energy[1]) {
        effects.energy_target = CrystalEffectRules::UNLIMITED;
    }
    if CrystalEffectRules::has_unlimited_energy_limit(transfer[0], transfer[1]) {
        effects.max_energy_transfer = CrystalEffectRules::UNLIMITED;
    }
    effects
}

pub(super) fn open(host: &mut dyn ServerHost, level: LevelRef, player: u128, pos: Pos, owner:&crate::dhd::Dialling) -> bool {
    let (Some(player), Some(drawer)) = (host.player(player), host.block_entity(level, pos)) else {
        return false;
    };
    let last = (layout::SLOTS.len() - 1) as u32;
    match drawer.item_slot(host, last) {
        Ok(Some(_)) => {}
        Ok(None) => {
            // The pinned launcher sends the initial inventory immediately after the drawer's
            // *stored* slots. Load the storage to full length before opening a sparse drawer.
            // The SDK grows it only on a changed write. Both writes stay inside one silent
            // transaction, so neither the stack nor a partial change can reach the player.
            let Some(seed) = ItemStack::from_nbt(host, &Compound::from([
                ("id".into(), Tag::String("minecraft:paper".into())),
            ])) else {
                return false;
            };
            let prepared: Result<(), ()> = host.transaction(|host, tx| {
                if matches!(drawer.set_item_slot(host, tx, last, Some(seed)), Ok(true))
                    && matches!(drawer.set_item_slot(host, tx, last, None), Ok(true))
                {
                    Ok(())
                } else {
                    Err(())
                }
            });
            if prepared.is_err() {
                return false;
            }
        }
        Err(_) => return false,
    }
    timers::update(host,level,pos,&owner.registry,&owner.connections);
    if !player.open_menu(host, drawer).unwrap_or(false) {return false}
    if let Some(window)=player.container_menu(host).and_then(|menu|menu.container_id(host)) {
        owner.crystal_viewers.opened(player.uuid(),level,pos,window);
    }
    true
}

struct Drawer {
    id: &'static str,
    texture: &'static str,
}

#[mod_api::horizon_part]
impl BlockPart for Drawer {
    fn on_destroyed_by_player(
        &self, host: &mut dyn ServerHost, event: &mut mod_api::OnDestroyedByPlayerEvent<'_>,
    ) -> Option<bool> {
        Some(harvest::remove(host, event, self.id, layout::CRYSTAL_SLOTS, layout::SLOTS.len() as u32).is_some())
    }
}

#[mod_api::horizon_part]
impl BlockEntityPart for Drawer {
    fn block_entity_ticks(&self,_:&dyn Host,e:&mut mod_api::BlockEntityTicksEvent<'_>) { e.ticks=true; }
    fn block_entity_tick(&self,host:&mut dyn ServerHost,e:&mut mod_api::BlockEntityTickEvent<'_>) {
        // The engine takes the block entity out of live storage for its own tick.
        *e.reply = mod_api::BlockEntityTickReply::Unchanged;
        if let Some(level) = host.level(host.dimension()) {
            TICKS.lock().unwrap().push((level, e.pos, self.id));
        }
    }
    fn screen(&self, _: &dyn Host, _: &mut ScreenEvent<'_>) -> Option<Screen> {
        Some(Screen {
            width: 176.0,
            height: 166.0,
            slots: layout::SLOTS.into_iter().map(Some).collect(),
            inventory_x: layout::INVENTORY_ORIGIN[0],
            inventory_y: layout::INVENTORY_ORIGIN[1],
            own_background: true,
            ..Default::default()
        })
    }

    fn screen_draw(&self, host: &dyn ClientHost, event: &mut ScreenDrawEvent<'_>) {
        let [left, top] = event.origin;
        event.draw.sprite(self.texture, [0.0, 0.0, 176.0, 166.0], [left, top, 176.0, 166.0], None);
        let Some(menu) = host.local_player().and_then(|player| player.container_menu(host)) else {
            return;
        };
        for &(slot, [x, y], [u, v]) in layout::HINTS {
            if matches!(menu.slot(host, slot), Some(None)) {
                event.draw.sprite(self.texture, [u, v, 16.0, 16.0], [left + x, top + y, 16.0, 16.0], None);
            }
        }
    }

    fn screen_tooltip(&self, host: &dyn ClientHost, event: &mut ScreenTooltipEvent<'_>) {
        let [x, y] = event.at;
        let Some(&(key, _)) = layout::EFFECT_TOOLTIPS.iter().find(|&&(_, [left, top, width, height])| {
            x >= left && x < left + width && y >= top && y < top + height
        }) else {
            return;
        };
        let Some(menu) = host.local_player().and_then(|player| player.container_menu(host)) else {
            return;
        };
        let effects = effects_from_slots(host, DHD_LINK_DISTANCE, true, |slot| menu.slot(host, slot as usize).flatten());
        let translate = |key, arguments| host.text_string(&Text::translate(key, arguments));
        if key == "tooltip.sgjourney.dhd.communication_range" {
            if let Ok(line) = translate(key, vec![Text::literal(effects.range.to_string())]) {
                event.lines.push(line);
            }
            let networks = effects.networks.iter().map(i32::to_string).collect::<Vec<_>>().join(", ");
            if let Ok(label) = translate("info.sgjourney.networks", vec![]) {
                event.lines.push(format!("{label}: [{networks}]"));
            }
            if let Ok(label) = translate("info.sgjourney.network_restrictions", vec![]) {
                event.lines.push(format!("{label}: {}", effects.has_network_restrictions));
            }
            return;
        }
        let power = |amount| {
            if amount == CrystalEffectRules::UNLIMITED {
                "∞".to_owned()
            } else {
                format!("{amount} FE")
            }
        };
        let value = match key {
            "tooltip.sgjourney.dhd.advanced_protocols" => effects.advanced_protocols.to_string(),
            "tooltip.sgjourney.energy_target" => power(effects.energy_target),
            "tooltip.sgjourney.dhd.energy_transfer" => format!("{}/t", power(effects.max_energy_transfer)),
            _ => return,
        };
        if let Ok(label) = translate(key, vec![]) {
            event.lines.push(format!("{label}: {value}"));
        }
        let (group, open_key, last_key)=layout::TIMER_LABELS;
        if key==group {
            use crate::milky_way::iris::screen::{number,time_range};
            let Some(open)=number(event.data,0) else{return};
            let Some(last)=number(event.data,1) else{return};
            let Some(max)=number(event.data,2) else{return};
            for (label,ticks,limit) in [(open_key,open,max),(last_key,last,i64::from(layout::AUTOCLOSE_TICKS))] {
                if let Ok(name)=translate(label,vec![]) {event.lines.push(format!("{name}: {}",time_range(ticks,limit)));}
            }
        }
    }
}

struct SlotRules {
    large: Vec<ItemKey>,
    small: Vec<ItemKey>,
    power: Vec<ItemKey>,
}

#[mod_api::horizon_part]
impl MenuPart for SlotRules {
    fn menu_slot_rules(&self, _: &dyn Host, event: &mut MenuSlotRulesEvent<'_>) {
        if event.container != MenuContainer::Main || event.slot >= layout::SLOT_LIMITS.len() {
            return;
        }
        let item = event.stack.item();
        event.may_place &= match event.slot {
            0 => self.large.contains(&item),
            1..=8 => self.small.contains(&item),
            9 => self.power.contains(&item),
            _ => true, // The original fuel handler accepts any stack for later processing.
        };
        event.max_stack = event.max_stack.min(layout::SLOT_LIMITS[event.slot]);
    }
}
