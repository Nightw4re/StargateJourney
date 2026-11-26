//! Bind Java's weathering, wax and axe state transitions to Horizon blocks.
use mod_api::{BlockPart, BlockState, BlockUpdateFlags, Flow, GameEventContext, GameMode,
    Host, InteractionResult, LevelWriteHost, RandomSource, RandomTickEvent, Registrar, ServerHost, ToolAbility,
    ToolModifiedStateEvent, UseItemOnEvent};

#[derive(Clone, Copy)]
struct Copper {
    wax: Option<&'static str>,
    scrape: Option<&'static str>,
    unwax: Option<&'static str>,
    older: Option<&'static str>,
    age: Option<usize>,
}
include!("copper_tools_generated.rs");
#[path="copper_weathering_rules.rs"] #[allow(warnings)] mod weather_rules;
use weather_rules::CopperWeatheringRules as Rules;

pub(crate) fn register(registrar: &mut dyn Registrar) {
    for &(id, transitions) in COPPER {
        let key = registrar.block_key(id);
        registrar.block_part(key, transitions);
    }
}

fn with_properties(host: &dyn Host, state: BlockState, next: &str) -> Option<BlockState> {
    let old = host.block_state_string(state)?;
    let suffix = old.find('[').map_or("", |start| &old[start..]);
    host.block_state_id(&format!("{next}{suffix}"))
}

fn next_age_chance(age: usize, neighbors: impl IntoIterator<Item = usize>) -> Option<f32> {
    let mut same_age = 0;
    let mut older = 0;
    for other in neighbors {
        if Rules::younger(other as i32, age as i32) { return None }
        if Rules::older(other as i32, age as i32) { older += 1 } else { same_age += 1 }
    }
    Some(Rules::chance(older, same_age, AGE_MODIFIERS[age]))
}

fn neighboring_age(host: &dyn LevelWriteHost, pos: [i32; 3]) -> Option<usize> {
    let id = host.state_block(host.block_state(pos)?)?;
    let index = COPPER.binary_search_by_key(&id, |(name, _)| *name).ok()?;
    COPPER[index].1.age
}

#[mod_api::horizon_part]
impl BlockPart for Copper {
    fn random_tick(&self, host: &mut dyn LevelWriteHost, event: &mut RandomTickEvent) -> Flow {
        let (Some(older), Some(age), Some(mut rng)) = (self.older, self.age, host.random()) else {
            return Flow::Continue;
        };
        let pos = [event.pos.x, event.pos.y, event.pos.z];
        let advance = if Rules::passes(rng.next_float(), WEATHERING_PROBABILITY) {
            let [x, y, z] = pos;
            let [rx, ry, rz] = WEATHERING_EXTENT;
            let positions = (-rx..=rx).flat_map(|dx| {
                (-ry..=ry).flat_map(move |dy| (-rz..=rz).map(move |dz| [x + dx, y + dy, z + dz]))
            });
            let neighbors = positions.filter(|neighbor| *neighbor != pos)
                .filter_map(|neighbor| neighboring_age(host, neighbor));
            next_age_chance(age, neighbors).is_some_and(|chance| Rules::passes(rng.next_float(), chance))
        } else {
            false
        };
        if host.set_random(rng) && advance {
            if let Some(state) = host.state_string(event.state) {
                let suffix = state.find('[').map_or("", |start| &state[start..]);
                if let Some(next) = host.block_state_id(&format!("{older}{suffix}")) {
                    host.set_block(pos, next, BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS);
                }
            }
        }
        Flow::Cancel
    }

    fn tool_modified_state(&self, host: &dyn Host, event: &mut ToolModifiedStateEvent<'_>) -> Flow {
        let ability=Some(event.tool.ability);
        let next=if ability==SCRAPE_ABILITY {self.scrape}
                 else if ability==UNWAX_ABILITY {self.unwax} else {None};
        if let Some(state) = next.and_then(|id| with_properties(host, event.state, id)) {
            *event.final_state = Some(state);
        }
        Flow::Continue
    }

    fn use_item_on(&self, host: &mut dyn ServerHost, event: &mut UseItemOnEvent<'_>) -> Option<InteractionResult> {
        let next = self.wax?;
        let click = event.click;
        let stack = click.stack?;
        if stack.item().id(host) != "minecraft:honeycomb" { return None }
        let player = host.player(click.player)?;
        let level = player.level(host)?;
        let survival = player.game_mode(host)? != GameMode::Creative;
        let before = level.block_state(host, click.pos)?;
        let after = with_properties(host, before, next)?;
        let flags = BlockUpdateFlags::NEIGHBORS | BlockUpdateFlags::CLIENTS;
        if WAX_CRITERION {
            let _ = player.trigger_item_used_on_block(host, click.pos, stack);
        }
        let hand = mod_api::ItemPlace::PlayerSlot {
            player: click.player,
            slot: if click.hand == mod_api::Hand::Off { -106 } else { player.selected_slot(host)? as i32 },
        };
        let original = mod_api::ItemResource::of(stack);
        use mod_api::HostTransaction;
        if host.transaction(|host, tx| {
            if survival && hand.extract(host, tx, &original, 1) != 1 { return Err(()) }
            matches!(level.set_block(host, click.pos, after, flags), Ok(true)).then_some(()).ok_or(())
        }).is_err() { return Some(InteractionResult::Fail) }
        let pos = click.pos.map(|coord| f64::from(coord) + 0.5);
        let _ = level.game_event(host, "minecraft:block_change", pos,
            GameEventContext { source_entity: Some(player.entity()), affected_state: Some(after) });
        let _ = level.level_event(host, WAX_EVENT, click.pos, 0);
        Some(InteractionResult::SuccessServer)
    }
}

#[cfg(test)]
#[test]
fn oxidation_stops_near_younger_copper_and_is_slower_near_same_age() {
    assert_eq!(next_age_chance(1, [2, 1, 0, 3]), None);
    assert_eq!(next_age_chance(0, []), Some(0.5));
    assert_eq!(next_age_chance(0, [0]), Some(0.125));
    assert_eq!(next_age_chance(2, [2, 3]), Some((2.0_f32 / 3.0).powi(2) * 0.125));
}

