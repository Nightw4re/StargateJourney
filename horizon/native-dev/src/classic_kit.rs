//! Convert a manually built Classic gate through the unfinished base's own block interaction.
use super::*;
use crate::address::{Address, AddressKind};
use crate::milky_way_generated::GATE_ADDRESS_TAG;
use mod_api::{BlockPart, UseItemOnEvent};

struct Kit(GateRegistry);

pub(super) fn register(r: &mut dyn Registrar, registry: GateRegistry) {
    let key = r.block_key(KIT_BASE);
    r.block_part(key, Kit(registry));
}

// A plain string or an explicitly literal text component needs no client language.
// A translated component cannot authorize a server-side address assignment.
fn literal(tag: &Tag) -> Option<String> {
    match tag {
        Tag::String(raw) => Some(raw.to_string_lossy()),
        Tag::Compound(compound) => {
            let Tag::String(text) = compound.get(&"text".into())? else {return None};
            let mut result = text.to_string_lossy();
            if let Some(extra) = compound.get(&"extra".into()) {
                result.push_str(&literal(extra)?);
            }
            Some(result)
        }
        Tag::List(parts) => {
            let mut result = String::new();
            for part in parts { result.push_str(&literal(part)?); }
            Some(result)
        }
        _ => None,
    }
}

fn parse_name(name: &str) -> Option<Address> {
    let normalized: Option<String> = name.encode_utf16().map(|unit| {
        if unit == u16::from(b'-') { return Some('-') }
        let index = KIT_DECIMAL_STARTS.partition_point(|&start| start <= unit).checked_sub(1)?;
        let digit = unit - KIT_DECIMAL_STARTS[index];
        (digit < 10).then(|| char::from(b'0' + digit as u8))
    }).collect();
    Address::parse(&normalized?).ok()
}

fn choice(enabled: bool, crystal: bool, name: impl FnOnce()->Option<String>,
          taken: impl FnOnce(&Address)->bool) -> Result<Option<Address>, usize> {
    if !enabled || !crystal { return Ok(None) }
    let address = name().and_then(|s| parse_name(&s))
        .filter(|a| a.kind() == AddressKind::NineChevron).ok_or(0usize)?;
    let address = address.with_point_of_origin();
    if taken(&address) { Err(1) } else { Ok(Some(address)) }
}

fn orientation(base: Pos, facing: &str, parts: Slots, mut block: impl FnMut(Pos) -> Option<String>) -> Option<Facing> {
    KIT_ORIENTATIONS.iter().find_map(|orientation| {
        let frame = Facing::from_state(&format!("{KIT_BASE}[facing={facing},orientation={orientation}]"))?;
        parts.iter().all(|&(part,x,y)| {
            let expected = if KIT_CHEVRONS.contains(&part) { KIT_CHEVRON } else { KIT_RING };
            block(frame.at(base,x,y)).as_deref() == Some(expected)
        }).then_some(frame)
    })
}

fn cost(chosen: bool, creative: bool) -> u32 { if chosen && !creative { KIT_PAYMENT } else { 0 } }

#[mod_api::horizon_part]
impl BlockPart for Kit {
    fn use_item_on(&self, host: &mut dyn ServerHost, e: &mut UseItemOnEvent<'_>) -> Option<InteractionResult> {
        let click = e.click;
        let player = host.player(click.player)?;
        let level = player.level(host)?;
        let base = click.pos;
        let original = level.block_state(host, base)?;
        let before = host.block_state_string(original)?;
        if before.split('[').next() != Some(KIT_BASE) { return None }
        let fail = |host: &mut dyn ServerHost, index: usize| {
            let _ = player.action_bar(host, Text::translate(KIT_ERRORS[index], vec![]));
            Some(InteractionResult::Fail)
        };
        // An unavailable registry cannot confirm either uniqueness or successful registration.
        if self.0.list(level.dimension_id()).is_none() || self.0.address(level.dimension_id(),base).is_some() {
            return Some(InteractionResult::Fail)
        }
        let crystal = click.stack.is_some_and(|stack| stack.item().id(host)==KIT_CRYSTAL);
        let chosen = match choice(crate::dhd::gate_policy::address_choice(), crystal, || {
            let patch = click.stack?.components()?;
            let tags = patch.as_nbt();
            literal(tags.get(&"minecraft:custom_name".into()).or_else(|| tags.get(&"minecraft:item_name".into()))?)
        }, |address| self.0.by_address(address).is_some()) {
            Ok(address) => address,
            Err(reason) => return fail(host, reason),
        };
        let layout = layout(CLASSIC)?;
        let facing = super::super::property(&before, "facing")?;
        let Some(frame) = orientation(base, facing, layout.parts, |at| {
            let state = level.block_state(host,at)?;
            Some(host.block_state_string(state)?.split('[').next()?.to_owned())
        }) else { return fail(host, 2) };
        let props = format!("facing={},orientation={}",frame.name(),frame.orientation());
        let new_base = host.block_state_id(&format!("{CLASSIC}[{props},assembled=true,connected=false]"))?;
        let mut writes = vec![(base, new_base)];
        for &(part,x,y) in layout.parts {
            let state = host.block_state_id(&format!("{}[{props},stargate_part={part},waterlogged=false]",layout.ring))?;
            writes.push((frame.at(base,x,y),state));
        }
        let payment = cost(chosen.is_some(), player.game_mode(host)? == GameMode::Creative);
        let hand = ItemPlace::PlayerSlot { player: click.player, slot: if click.hand == Hand::Off {
            -106
        } else { player.selected_slot(host)? as i32 } };
        let held = if payment > 0 {
            let item = hand.resource(host)?;
            if !item.matches(click.stack?) { return Some(InteractionResult::Fail) }
            Some(item)
        } else { None };
        let mut saved = Compound::new();
        if let Some(address) = &chosen {
            saved.insert(GATE_ADDRESS_TAG.into(), Tag::IntArray(address.symbols().iter().copied().map(i32::from).collect()));
        }
        let edit = Edit { base, new_base, rings: vec![], clear: vec![], air: original, saved };
        let Some(undo) = edit.execute_writes(&mut Native { host, level }, writes) else {return Some(InteractionResult::Fail)};
        let outcome = host.transaction(|h, tx| {
            if let Some(item) = &held && hand.extract(h,tx,item,payment) != payment {return Err(())}
            let mut symbols = crate::gravers::engraving::generation::classic_kit(h,level).ok_or(())?;
            symbols.insert(DISPLAY_ID.into(), Tag::Byte(1));
            if !(Native { host:h, level }).patch(base, &symbols, false) {return Err(())}
            self.0.observe_family(h,level,base);
            let actual = self.0.address(level.dimension_id(), base).ok_or(())?;
            if chosen.as_ref().is_some_and(|expected| expected != &actual) ||
                !crate::gate_registry::has_address(h,level,base,&actual) {return Err(())}
            Ok(())
        });
        if outcome.is_err() {
            self.0.forget(level.dimension_id(),base);
            if !undo.restore(&mut Native{host,level}) { eprintln!("[StargateJourney] Classic assembly was interrupted by a concurrent block replacement"); }
            return Some(InteractionResult::Fail)
        }
        Some(InteractionResult::SuccessServer)
    }
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_facing_and_original_plane_requires_every_kit_part() {
        let parts = layout(CLASSIC).unwrap().parts;
        let base = [15, 70, -16];
        assert_eq!(parts.len(), 23);
        for facing in ["north", "east", "south", "west"] {
            for plane in KIT_ORIENTATIONS {
                let frame = Facing::from_state(&format!("{KIT_BASE}[facing={facing},orientation={plane}]")).unwrap();
                let mut map = BTreeMap::new();
                for &(part,x,y) in parts {
                    let id = if KIT_CHEVRONS.contains(&part) { KIT_CHEVRON } else { KIT_RING };
                    map.insert(frame.at(base,x,y),id.to_owned());
                }
                assert!(orientation(base,facing,parts,|at|map.get(&at).cloned()) == Some(frame));
                let pos = *map.keys().next().unwrap();
                map.remove(&pos);
                assert!(orientation(base,facing,parts,|at|map.get(&at).cloned()).is_none());
                map.insert(pos,"minecraft:stone".into());
                assert!(orientation(base,facing,parts,|at|map.get(&at).cloned()).is_none());
            }
        }
    }

    #[test]
    fn manual_address_refusals_and_payment() {
        assert_eq!(choice(false,true,||panic!(),|_|panic!()), Ok(None));
        assert_eq!(choice(true,false,||panic!(),|_|panic!()), Ok(None));
        assert_eq!(choice(true,true,||Some("bad".into()),|_|panic!()), Err(0));
        assert_eq!(choice(true,true,||Some("-1-2-3-4-5-6-0-".into()),|_|panic!()), Err(0));
        let name = || Some("-1-2-3-4-5-6-7-8-0-".into());
        assert_eq!(choice(true,true,name,|_|true), Err(1));
        assert!(choice(true,true,name,|_|false).unwrap().is_some());
        let unicode = || Some("-١-۲-३-৪-੫-૬-７-８-٠-".into());
        assert_eq!(choice(true,true,unicode,|_|false),choice(true,true,name,|_|false));
        for invalid in ["-𝟙-2-3-4-5-6-7-8-0-", "-¹-2-3-4-5-6-7-8-0-"] {
            assert!(parse_name(invalid).is_none());
        }
        assert_eq!((cost(true,false),cost(true,true),cost(false,false)),(1,0,0));
        let rich = Tag::Compound(Compound::from([("translate".into(),Tag::String("translated.key".into()))]));
        assert!(literal(&rich).is_none());
        assert_eq!(literal(&Tag::String("1-2-3".into())).as_deref(),Some("1-2-3"));
    }
}
