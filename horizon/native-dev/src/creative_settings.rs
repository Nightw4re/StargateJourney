//! TabInit reads local Common config directly when it creates creative stacks.
use mod_api::Host;
pub(super) use crate::common_config::OptionSpec;
use crate::common_config::Values;

#[derive(Default)]
pub(super) struct ClientSettings(Values);
impl ClientSettings {
    #[cfg(test)]
    fn decode(text:&str)->Option<Self> { Values::decode(super::OPTIONS,text).map(Self) }
    pub(super) fn load(host:&dyn Host)->Self {
        Self(Values::load(host,"stargatejourney_dev/creative-common.tsv",super::OPTIONS))
    }
    pub(super) fn value(&self,key:&str)->i64 {
        self.0.value(super::OPTIONS.iter().find(|entry|entry.key==key).expect("generated creative option"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn customized_dhd_energy_is_baked_into_the_creative_stack() {
        let values = ClientSettings::decode("milky_way_dhd_energy_buffer_capacity\t9123456789\n").unwrap();
        let data = super::super::rows("sgjourney:stargate_stuff",false,&values)
            .into_iter().find_map(|(_, item)| match item {
                super::super::Entry::Entity("sgjourney:milky_way_dhd",mod_api::Tag::Compound(tag)) => Some(tag),
                _=>None
            }).unwrap();
        assert!(data.values().any(|value|*value==mod_api::Tag::Long(9_123_456_789)));
    }

    #[test] fn flags_and_full_width_java_longs_are_preserved() {
        let key=super::super::OPTIONS.iter().find(|s|s.max==i64::MAX).unwrap().key;
        let flag=super::super::VARIANT_KEY;
        let values=ClientSettings::decode(&format!("{key}\t{}\n{flag}\tfalse\n",i64::MAX)).unwrap();
        assert_eq!(values.value(key),i64::MAX);
        assert_eq!(values.value(flag),0);
        assert!(ClientSettings::decode(&format!("{flag}\tfalse\n{flag}\ttrue")).is_none());
        assert!(ClientSettings::decode(&format!("{key}\t-1")).is_none());
    }
}
