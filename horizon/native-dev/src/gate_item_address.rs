// ItemTooltipEvent and Mod Settings adapter for the generated Java tooltip rule.
pub(crate) fn register_gate_address_setting(registrar: &mut dyn mod_api::Registrar) {
    let (key, hint, default) = DISPLAY_SETTING;
    let label = key.replace('_', " ");
    let _ = registrar.register_setting(mod_api::SettingSpec::toggle(key, &label, default).tooltip(hint));
}

fn numeric_flag(tag: &mod_api::Tag) -> bool {
    use mod_api::Tag;
    // CompoundTag.getBoolean reads NumericTag.getAsByte. Floating tags floor first.
    let floor_byte = |v: f64| {
        let i = v as i32;
        (if v < f64::from(i) { i.wrapping_sub(1) } else { i }) as i8
    };
    match tag {
        Tag::Byte(n) => *n != 0,
        Tag::Short(n) => *n as i8 != 0,
        Tag::Int(n) => *n as i8 != 0,
        Tag::Long(n) => *n as i8 != 0,
        Tag::Float(n) => floor_byte(f64::from(f32::from_bits(*n))) != 0,
        Tag::Double(n) => floor_byte(f64::from_bits(*n)) != 0,
        _ => false,
    }
}

fn gate_id(data: &mod_api::Compound, always: bool) -> Option<String> {
    if !show_address(data.get(&DISPLAY_FIELD.into()).is_some_and(numeric_flag), always) {
        return None;
    }
    let address = data.get(&ADDRESS_FIELD.into())?;
    // CompoundTag.getIntArray returns the empty array for a present tag of another type.
    let mut text = String::from(DIVIDER);
    if let mod_api::Tag::IntArray(symbols) = address {
        use std::fmt::Write;
        for symbol in symbols {
            write!(text, "{symbol}{DIVIDER}").expect("writing a String");
        }
    }
    Some(text)
}

pub(crate) fn gate_address_tooltip(host: &dyn mod_api::ClientHost, event: &mut mod_api::ItemTooltipEvent<'_>) {
    if crate::universe::gate_profile(&event.stack.item().id(host)).is_none() { return }
    let Some(components) = event.stack.components() else { return };
    let Some(mod_api::Tag::Compound(data)) = components.as_nbt().get(&"minecraft:block_entity_data".into()) else { return };
    let (setting, _, default) = DISPLAY_SETTING;
    let Some(address) = gate_id(data, host.setting_bool(setting).unwrap_or(default)) else { return };
    let mut text = mod_api::Text::translate(TOOLTIP_KEY, vec![]);
    text.children.push(mod_api::Text::literal(format!("{SEPARATOR}{address}")));
    text.style.color = Some(TOOLTIP_COLOR.into());
    event.lines.push((text, 0xffffffff));
}

#[cfg(test)]
#[test]
fn source_address_visibility_and_nbt_coercion() {
    use mod_api::{Compound, Tag};
    let mut data = Compound::from([(ADDRESS_FIELD.into(), Tag::IntArray(vec![8, 1, 0]))]);
    assert_eq!(gate_id(&data, false), None);
    assert_eq!(gate_id(&data, true).as_deref(), Some("-8-1-0-"));
    for (flag, expected) in [(Tag::Int(256), false), (Tag::Byte(1), true), (Tag::Double((-0.1f64).to_bits()), true)] {
        data.insert(DISPLAY_FIELD.into(), flag);
        assert_eq!(gate_id(&data, false).is_some(), expected);
    }
    data.insert(ADDRESS_FIELD.into(), Tag::String("wrong type".into()));
    assert_eq!(gate_id(&data, true).as_deref(), Some("-"));
    data.remove(&ADDRESS_FIELD.into());
    assert_eq!(gate_id(&data, true), None);
}
