//! Shared native tank widgets and machine-menu data.

use mod_api::{
    BlockEntityPartState, BlockEntityRef, ClientHost, MenuButtonEvent, ScreenClickEvent, ScreenDrawEvent,
    ScreenTooltipEvent, ServerHost, Tag, Text,
};

use super::{ENERGY, Machine, MachineConfig, PROGRESS, Tank, fluid, number};

#[path = "machine_tank_protocol_generated.rs"]
mod protocol;
use protocol::{DATA_SLOTS, MAX_ID_BYTES, NUMERIC_FIELDS};

const NUMBER_WORDS: usize = NUMERIC_FIELDS * 2;

pub(super) struct TankWidget {
    pub(super) tank: Tank,
    pub(super) button_id: i32,
    pub(super) fluid_rect: [f32; 4],
    pub(super) tooltip_rect: [f32; 4],
    pub(super) button_rect: [f32; 4],
}

pub(super) struct TankGui {
    pub(super) tanks: &'static [TankWidget],
    pub(super) button_sprite: &'static str,
    pub(super) button_tip: &'static str,
    pub(super) empty_tip: &'static str,
    pub(super) tile_size: f32,
    pub(super) min_height: f32,
    pub(super) hover_frame: f32,
    pub(super) normal_frame: f32,
}

pub(super) struct MenuData {
    pub(super) energy: i32,
    pub(super) progress: i32,
    pub(super) total: i32,
    amounts: [i32; 2],
    fluids: [Option<String>; 2],
}

fn index(tank: Tank) -> usize {
    match tank {
        Tank::Input => 0,
        Tank::Output => 1,
    }
}

pub(super) fn publish(host: &mut dyn ServerHost, entity: BlockEntityRef, total: i32) {
    let Ok(data) = Machine::state(host, entity) else { return };
    let tanks = [fluid(host, &data, Tank::Input), fluid(host, &data, Tank::Output)];
    let amounts = tanks.each_ref().map(|stack| stack.as_ref().map_or(0, |stack| stack.amount as i32));
    let names = tanks.each_ref().map(|stack| stack.as_ref()?.key().map(|fluid| fluid.id(host)));
    let shown = pack_menu_data(
        [number(&data, ENERGY) as i32, amounts[0], amounts[1], number(&data, PROGRESS) as i32, total],
        names.each_ref().map(|id| id.as_deref()),
    );
    if entity.data_slots(host).as_ref() != Some(&shown) {
        let _ = entity.set_data_slots(host, shown);
    }
}

// ContainerSetData sends signed shorts. Preserve five 32-bit quantities first,
// then two length-prefixed ASCII names, independent of numeric registry ids.
fn pack_menu_data(numbers: [i32; NUMERIC_FIELDS], fluids: [Option<&str>; 2]) -> Vec<i32> {
    let fluids = fluids.map(|id| id.filter(|id| id.len() <= MAX_ID_BYTES && id.is_ascii()).unwrap_or(""));
    let mut data: Vec<_> = numbers.into_iter()
        .flat_map(|value| [i32::from(value as i16), i32::from((value >> 16) as i16)])
        .collect();
    data.extend(fluids.iter().map(|id| id.len() as i32));
    for id in fluids {
        data.extend(id.as_bytes().chunks(2).map(|pair| {
            i32::from(i16::from_le_bytes([pair[0], pair.get(1).copied().unwrap_or(0)]))
        }));
    }
    debug_assert!(data.len() <= DATA_SLOTS);
    data
}

impl MenuData {
    pub(super) fn decode(data: &[i32]) -> Option<Self> {
        let values = data.get(..NUMBER_WORDS)?;
        let pair = |i: usize| (values[i * 2 + 1] << 16) | i32::from(values[i * 2] as u16);
        let lengths = data.get(NUMBER_WORDS..NUMBER_WORDS + 2).unwrap_or(&[0, 0]);
        let mut at = NUMBER_WORDS + 2;
        let mut read_id = |length: i32| {
            let length = usize::try_from(length).ok().filter(|length| *length <= MAX_ID_BYTES)?;
            let end = at + length.div_ceil(2);
            let words = data.get(at..end)?;
            at = end;
            if length == 0 {
                return None;
            }
            let bytes: Vec<_> = words.iter().flat_map(|word| (*word as i16).to_le_bytes())
                .take(length).collect();
            let name = String::from_utf8(bytes).ok()?;
            mod_api::Identifier::parse(&name).ok()?;
            Some(name)
        };
        Some(Self {
            energy: pair(0), progress: pair(3), total: pair(4),
            amounts: [pair(1), pair(2)], fluids: [read_id(lengths[0]), read_id(lengths[1])],
        })
    }
}

impl TankGui {
    pub(super) fn draw(&self, host: &dyn ClientHost, event: &mut ScreenDrawEvent<'_>, config: &MachineConfig, data: Option<&MenuData>) {
        let origin = event.origin;
        let [mouse_x, mouse_y] = host.cursor();
        let relative = [mouse_x - origin[0], mouse_y - origin[1]];
        for widget in self.tanks {
            let [_, _, width, height] = widget.button_rect;
            let frame = if contains(widget.button_rect, relative) { self.hover_frame } else { self.normal_frame };
            event.draw.sprite(
                self.button_sprite, [0.0, frame * height, width, height],
                translated(widget.button_rect, origin), None,
            );
            let Some(data) = data else { continue };
            let slot = index(widget.tank);
            let Some(id) = data.fluids[slot].as_deref() else { continue };
            let [left, top, width, height] = translated(widget.fluid_rect, origin);
            let fill = level_height(data.amounts[slot], config.tank_capacity(widget.tank), height, self.min_height);
            if fill <= 0.0 || event.draw.push_clip([left, top + height - fill, width, fill]).is_err() {
                continue;
            }
            let mut x = 0.0;
            while x < width {
                let mut remaining = fill;
                let mut bottom = top + height;
                while remaining > 0.0 {
                    bottom -= self.tile_size;
                    remaining -= self.tile_size;
                    event.draw.fluid(id, [left + x, bottom], self.tile_size);
                }
                x += self.tile_size;
            }
            let _ = event.draw.pop_clip();
        }
    }

    pub(super) fn tooltip(&self, host: &dyn ClientHost, event: &mut ScreenTooltipEvent<'_>, config: &MachineConfig) {
        for widget in self.tanks {
            if contains(widget.button_rect, event.at) {
                event.lines.push(translate(host, self.button_tip));
                return;
            }
            if contains(widget.tooltip_rect, event.at) {
                let data = MenuData::decode(event.data);
                let slot = index(widget.tank);
                let amount = data.as_ref().map_or(0, |data| data.amounts[slot]);
                let fluid = data.as_ref().and_then(|data| data.fluids[slot].as_deref());
                let name = if amount == 0 { translate(host, self.empty_tip) }
                    else { fluid.map_or_else(|| translate(host, "tooltip.sgjourney.fluid"), |id| host.fluid_name(id)) };
                event.lines.push(format!("{name}: {amount}/{} mB", config.tank_capacity(widget.tank)));
                return;
            }
        }
    }

    pub(super) fn click(&self, event: &ScreenClickEvent<'_>) -> Option<i32> {
        if event.right {
            return None;
        }
        self.tanks.iter().find(|widget| contains(widget.button_rect, event.at)).map(|widget| widget.button_id)
    }

    pub(super) fn dump(&self, host: &mut dyn ServerHost, event: &mut MenuButtonEvent<'_>) {
        let Some(widget) = self.tanks.iter().find(|widget| widget.button_id == event.context.id) else { return };
        // Horizon has already validated the player's live menu and reach. Its
        // block entity inventory is temporarily detached, but its attachment
        // identity and saved data remain at the same position.
        let Some(level) = host.level(host.dimension()) else { return };
        let Some(entity) = host.block_entity_identity(level, event.context.pos) else { return };
        let field = widget.tank.field();
        let Ok(data) = Machine::state(host, entity) else { return };
        if !matches!(data.get(&field.into()), Some(Tag::Compound(_))) {
            return;
        }
        let _ = Machine::edit_state(host, entity, |_, data| {
            data.remove(&field.into());
        });
    }
}

fn translate(host: &dyn ClientHost, key: &str) -> String {
    host.text_string(&Text::translate(key, vec![])).unwrap_or_else(|_| key.to_owned())
}

fn translated([x, y, w, h]: [f32; 4], [left, top]: [f32; 2]) -> [f32; 4] {
    [x + left, y + top, w, h]
}

fn contains([x, y, w, h]: [f32; 4], [px, py]: [f32; 2]) -> bool {
    px >= x && px < x + w && py >= y && py < y + h
}

fn level_height(amount: i32, capacity: u32, height: f32, minimum: f32) -> f32 {
    if amount <= 0 || capacity == 0 {
        return 0.0;
    }
    ((f64::from(amount) * f64::from(height) / f64::from(capacity)).floor() as f32)
        .clamp(minimum.min(height), height)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn level_uses_the_java_pixel_floor_with_one_pixel_for_a_nonempty_tank() {
        assert_eq!(level_height(0, 4000, 52.0, 1.0), 0.0);
        assert_eq!(level_height(1, 4000, 52.0, 1.0), 1.0);
        assert_eq!(level_height(1000, 4000, 52.0, 1.0), 13.0);
        assert_eq!(level_height(4001, 4000, 52.0, 1.0), 52.0);
    }

    #[test]
    fn menu_round_trip_keeps_full_quantities_and_independent_names() {
        let values = [1_000_000, 1_000, 200, 99, 100];
        let data = pack_menu_data(values, [Some("minecraft:lava"), Some("sgjourney:heavy_liquid_naquadah")]);
        let decoded = MenuData::decode(&data).unwrap();
        assert_eq!(decoded.energy, values[0]);
        assert_eq!(decoded.amounts, [values[1], values[2]]);
        assert_eq!(decoded.progress, values[3]);
        assert_eq!(decoded.total, values[4]);
        assert_eq!(decoded.fluids[0].as_deref(), Some("minecraft:lava"));
        assert_eq!(decoded.fluids[1].as_deref(), Some("sgjourney:heavy_liquid_naquadah"));
        let input_drained = pack_menu_data([values[0], 0, values[2], 0, values[4]],
            [None, Some("sgjourney:heavy_liquid_naquadah")]);
        assert_eq!(MenuData::decode(&input_drained).unwrap().fluids, [None, decoded.fluids[1].clone()]);
        assert!(MenuData::decode(&[]).is_none());
    }

    #[test]
    fn two_maximum_fluid_names_fit_the_declared_menu_data_slots() {
        let id = format!("sgjourney:{}", "n".repeat(MAX_ID_BYTES - "sgjourney:".len()));
        let data = pack_menu_data([0; NUMERIC_FIELDS], [Some(&id), Some(&id)]);
        assert_eq!(data.len(), DATA_SLOTS);
        let decoded = MenuData::decode(&data).unwrap();
        assert_eq!(decoded.fluids, [Some(id.clone()), Some(id)]);
    }
}
