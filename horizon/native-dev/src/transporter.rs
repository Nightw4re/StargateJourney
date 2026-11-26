use mod_api::{
    BlockEntityPart, BlockEntityRenderBoundingBoxEvent, BlockEntitySubmitEvent,
    BlockEntityUpdateTagEvent, BlockPart, ClientHost, Compound, Registrar, Tag,
};

#[path = "ring_panel.rs"]
pub(crate) mod panel;

use crate::milky_way::property;
use crate::transport_rings_generated as rings;
use crate::transporter_rules::TransporterRules;

pub(super) const ID_COMMAND: &str = "sgjourney transporter-id <id:text>";

pub(super) fn register(registrar: &mut dyn Registrar) {
    for &(block, entity) in rings::CONTROLLERS {
        // Structure pieces supply the original controller inventory and energy NBT.
        panel::register(registrar, block, entity);
    }
    for &(block, entity, sprites) in rings::VARIANTS {
        let kind = registrar.block_entity_type(entity).blocks(&[block]).build();
        registrar.block_entity_capability(&mod_api::ENERGY, &kind, move |host, side| {
            crate::ring_energy::external(host, side, block).map(|ring| Box::new(ring) as Box<dyn mod_api::EnergyHandler>)
        });
        registrar.block_entity_capability(&crate::milky_way::power::LONG_ENERGY, &kind, move |host, side| {
            crate::ring_energy::external(host, side, block)
                .map(|ring| Box::new(ring) as Box<dyn crate::milky_way::power::LongEnergyReceiver>)
        });
        crate::protected_explosions::inventory::register(registrar,&kind,block,crate::ring_route::source::CELL_SLOT);
        let texture = crate::ring_route::drawer::register(registrar, block);
        if let Err(error) = registrar.block_entity_part(&kind, Renderer { sprites, texture }) {
            eprintln!("[StargateJourney] Transport ring renderer registration failed: {error:?}");
        }
    }
}

struct Renderer {
    sprites: &'static [&'static str],
    texture: &'static str,
}

#[mod_api::horizon_part]
impl BlockPart for Renderer {}

#[mod_api::horizon_part]
impl BlockEntityPart for Renderer {
    fn screen(&self, _: &dyn mod_api::Host, _: &mut mod_api::ScreenEvent<'_>) -> Option<mod_api::Screen> {
        Some(crate::ring_route::drawer::screen())
    }

    fn screen_draw(&self, _: &dyn ClientHost, event: &mut mod_api::ScreenDrawEvent<'_>) {
        let [x, y] = event.origin;
        event.draw.sprite(self.texture, [0.,0.,176.,166.], [x,y,176.,166.], None);
    }

    fn block_entity_ticks(&self, _: &dyn mod_api::Host, event: &mut mod_api::BlockEntityTicksEvent<'_>) {
        event.ticks = true;
    }

    fn block_entity_tick(&self, host: &mut dyn mod_api::ServerHost, event: &mut mod_api::BlockEntityTickEvent<'_>) {
        *event.reply = mod_api::BlockEntityTickReply::Unchanged;
        if let Some(level) = host.level(host.dimension()) {
            crate::ring_route::observe(level, event.pos);
            let active=level.block_state(host,event.pos).and_then(|s|host.block_state_string(s))
                .is_some_and(|s|property(&s,"activated")==Some("true"));
            if active || crate::ring_travel::has_session(&event.entity.nbt){
                crate::ring_travel::enqueue(level,event.pos,!active);
            }
        }
    }

    fn block_entity_render_bounding_box(
        &self,
        host: &dyn ClientHost,
        event: &mut BlockEntityRenderBoundingBoxEvent<'_>,
    ) {
        let down = host.block_state_string(event.state)
            .is_some_and(|state| property(&state, "facing") == Some("down"));
        *event.bounds = if down { rings::BOUNDS_DOWN } else { rings::BOUNDS_UP };
    }

    fn block_entity_submit(&self, host: &dyn ClientHost, event: &mut BlockEntitySubmitEvent<'_>) {
        let Some(state) = host.block_state_string(event.state) else { return };
        let nbt = &event.entity.nbt;
        let draw = &mut *event.draw;
        let progress = integer(nbt, rings::PROGRESS)
            .filter(|&ticks| ticks >= 0 && property(&state, "activated") == Some("true"));
        let transport = progress
            .zip(integer(nbt, rings::TRANSPORT_HEIGHT))
            .zip(integer(nbt, rings::EMPTY_SPACE));
        let partial = draw.partial();

        draw.push();
        draw.translate(rings::CENTER);
        for ring in 0..rings::RING_COUNT {
            let height = transport.map_or(0., |((ticks, height), space)| {
                TransporterRules::ring_height(
                    space, rings::HOVER_TICKS, height, ticks as f32 + partial, ring,
                ) / rings::HEIGHT_DIVISOR
            });
            if height == 0. && ring != rings::IDLE_RING {
                continue;
            }
            draw.push();
            draw.translate([0., height, 0.]);
            for &(sprite, corners) in rings::FACES {
                let _ = draw.quad(self.sprites[sprite], corners, [0., 0., 16., 16.], 0xFFFFFF);
            }
            draw.pop();
        }
        draw.pop();
        if transport.is_none() {
            draw.keep();
        }
    }

    fn block_entity_update_tag(&self, event: &mut BlockEntityUpdateTagEvent<'_>) -> Option<Compound> {
        let mut tag = Compound::new();
        for key in [rings::EMPTY_SPACE, rings::TRANSPORT_HEIGHT, rings::PROGRESS] {
            if let Some(value) = integer(&event.entity.nbt, key) {
                tag.insert(key.into(), Tag::Int(value));
            }
        }
        (!tag.is_empty()).then_some(tag)
    }
}

fn integer(nbt: &Compound, key: &str) -> Option<i32> {
    match nbt.get(&key.into()) {
        Some(Tag::Int(value)) => Some(*value),
        _ => None,
    }
}

pub(crate) fn play_travel_cue(
    host: &mut dyn mod_api::ServerHost, level: mod_api::LevelRef, pos: [i32; 3],
    endpoint_offset: i32, progress: i32, space: i32, height: i32,
) {
    let Some(&(_, sound)) = rings::TRAVEL_CUES.iter().find(|(lead, _)| endpoint_offset - lead == progress) else {
        return;
    };
    let [x, y, z] = pos.map(|v| f64::from(v) + 0.5);
    let raised = TransporterRules::ring_height(space, rings::HOVER_TICKS, height, progress as f32, rings::CUE_RING);
    let at = [x, y + f64::from(raised / rings::CUE_HEIGHT_DIVISOR), z];
    let _ = level.play_sound(host, sound, at, mod_api::SoundSource::Blocks, rings::CUE_VOLUME, 1.);
}

pub(super) fn id_feedback(input: &str) -> String {
    let input = input.trim();
    let Some(symbols) = input.strip_prefix('-').and_then(|id| id.strip_suffix('-')) else {
        return "Transporter ID must use the form -1-2-3-4-5-6-7-.".to_owned();
    };
    let mut count = 0;
    for symbol in symbols.split('-') {
        let [digit @ b'0'..=b'9'] = symbol.as_bytes() else {
            return "Transporter ID must contain one ASCII digit per symbol.".to_owned();
        };
        if !TransporterRules::accepts_symbol(i32::from(digit - b'0')) {
            return format!(
                "Transporter ID symbols must be between {} and {}.",
                TransporterRules::MIN_SYMBOL,
                TransporterRules::MAX_SYMBOL,
            );
        }
        count += 1;
        if !TransporterRules::accepts_id_length(count) {
            return format!("Transporter ID has more than {} symbols.", TransporterRules::FULL_ID_LENGTH);
        }
    }
    if TransporterRules::is_id_complete(count) {
        format!("Transporter ID {input} is valid.")
    } else {
        format!("Transporter ID {input} is incomplete ({count}/{} symbols).", TransporterRules::FULL_ID_LENGTH)
    }
}
