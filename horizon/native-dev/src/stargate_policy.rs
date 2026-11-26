//! World-scoped CommonStargateConfig settings read from the original config importer.
use std::collections::BTreeSet;
use std::sync::{OnceLock, RwLock, atomic::{AtomicBool, Ordering}};
use mod_api::{ConfigFileError, ConfigPath, IPayloadContext, PayloadId, PlayerRef, Registrar, ServerHost, ToClient};
use super::{
    ALLOW_SYSTEM_WIDE_DEFAULT, SYSTEM_WIDE_KEY, BOTH_ENDS_KEY, BOTH_ENDS_DEFAULT,
    CLASSIC_UPGRADE_DEFAULT, CLASSIC_UPGRADE_KEY, KAWOOSH_BLOCKS_KEY, KAWOOSH_BLOCKS_DEFAULT,
    KAWOOSH_LIVING_KEY, KAWOOSH_LIVING_DEFAULT, REDSTONE_KEY, REDSTONE_DEFAULT,
    RETURN_MODE_KEY, RETURN_MODE_DEFAULT, REVERSE_DEATH_KEY, REVERSE_DEATH_DEFAULT,
    BREAK_CONNECTED_KEY, BREAK_CONNECTED_DEFAULT,
    OBSTRUCTION, TOLLAN_OBSTRUCTION, UNIVERSE_FAST_ROTATION, UNIVERSE_BEST_DIRECTION,
    WORMHOLE_OPEN_TIME, open_time_ticks,
    ADDRESS_CHOICE_KEY, ADDRESS_CHOICE_DEFAULT,
};
pub(crate) use super::connected_gate_unbreakable as unbreakable;

static CLIENT:AtomicBool=AtomicBool::new(CLASSIC_UPGRADE_DEFAULT);
static CHANNEL:OnceLock<ToClient<UpgradePolicy>>=OnceLock::new();
static BREAK_CLIENT: AtomicBool = AtomicBool::new(BREAK_CONNECTED_DEFAULT);
static BREAK_CHANNEL: OnceLock<ToClient<BreakPolicy>> = OnceLock::new();

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum ReturnMode { Enabled, CreativeOnly, Disabled }

impl ReturnMode {
    fn parse(value: &str) -> Option<Self> {
        match value {
            "ENABLED" => Some(Self::Enabled),
            "CREATIVE_ONLY" => Some(Self::CreativeOnly),
            "DISABLED" => Some(Self::Disabled),
            _ => None,
        }
    }

    pub(crate) fn allows(self, privileged: bool) -> bool {
        crate::wormhole_rules::WormholeRules::allows_travel(
            self == Self::Enabled, self == Self::CreativeOnly, privileged,
        )
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct Settings {
    system: bool,
    upgrade: bool,
    both_ends: bool,
    kawoosh_blocks: bool,
    kawoosh_living: bool,
    redstone: bool,
    return_mode: ReturnMode,
    reverse_death: bool,
    allow_break: bool,
    obstruction: Option<usize>,
    tollan_obstruction: Option<usize>,
    universe_fast_rotation: bool,
    universe_best_direction: bool,
    max_open_seconds: i32,
    address_choice: bool,
}

const DEFAULT: Settings = Settings {
    system: ALLOW_SYSTEM_WIDE_DEFAULT,
    upgrade: CLASSIC_UPGRADE_DEFAULT,
    both_ends: BOTH_ENDS_DEFAULT,
    kawoosh_blocks: KAWOOSH_BLOCKS_DEFAULT,
    kawoosh_living: KAWOOSH_LIVING_DEFAULT,
    redstone: REDSTONE_DEFAULT,
    return_mode: RETURN_MODE_DEFAULT,
    reverse_death: REVERSE_DEATH_DEFAULT,
    allow_break: BREAK_CONNECTED_DEFAULT,
    obstruction: None,
    tollan_obstruction: None,
    universe_fast_rotation: UNIVERSE_FAST_ROTATION.1,
    universe_best_direction: UNIVERSE_BEST_DIRECTION.1,
    max_open_seconds: WORMHOLE_OPEN_TIME.1,
    address_choice: ADDRESS_CHOICE_DEFAULT,
};
static SETTINGS: RwLock<Settings> = RwLock::new(DEFAULT);

#[derive(mod_api::PayloadCodec)]
struct UpgradePolicy{enabled:bool}

#[derive(mod_api::PayloadCodec)]
struct BreakPolicy { allowed: bool }

fn decode(text: &str) -> Option<Settings> {
    let mut settings = DEFAULT;
    let mut seen = BTreeSet::new();
    for row in text.lines() {
        let (key, value) = row.split_once('\t')?;
        if !seen.insert(key) { return None; }
        if key == RETURN_MODE_KEY {
            settings.return_mode = ReturnMode::parse(value)?;
            continue;
        }
        if key == WORMHOLE_OPEN_TIME.0 {
            let seconds = value.parse::<i32>().ok()?;
            if !(WORMHOLE_OPEN_TIME.2..=WORMHOLE_OPEN_TIME.3).contains(&seconds) { return None; }
            settings.max_open_seconds = seconds;
            continue;
        }
        let aperture = match key {
            key if key == OBSTRUCTION.0 => Some((&mut settings.obstruction, OBSTRUCTION)),
            key if key == TOLLAN_OBSTRUCTION.0 => Some((&mut settings.tollan_obstruction, TOLLAN_OBSTRUCTION)),
            _ => None,
        };
        if let Some((slot, (_, lower, upper))) = aperture {
            let limit = value.parse::<usize>().ok()?;
            if !(lower..=upper).contains(&limit) { return None; }
            *slot = Some(limit);
            continue;
        }
        let setting = match key {
            SYSTEM_WIDE_KEY => &mut settings.system,
            CLASSIC_UPGRADE_KEY => &mut settings.upgrade,
            BOTH_ENDS_KEY => &mut settings.both_ends,
            KAWOOSH_BLOCKS_KEY => &mut settings.kawoosh_blocks,
            KAWOOSH_LIVING_KEY => &mut settings.kawoosh_living,
            REDSTONE_KEY => &mut settings.redstone,
            REVERSE_DEATH_KEY => &mut settings.reverse_death,
            BREAK_CONNECTED_KEY => &mut settings.allow_break,
            ADDRESS_CHOICE_KEY => &mut settings.address_choice,
            key if key == UNIVERSE_FAST_ROTATION.0 => &mut settings.universe_fast_rotation,
            key if key == UNIVERSE_BEST_DIRECTION.0 => &mut settings.universe_best_direction,
            _ => return None,
        };
        *setting = value.parse::<bool>().ok()?;
    }
    (!seen.is_empty()).then_some(settings)
}
pub(crate) fn load(host:&dyn ServerHost){
    let file=ConfigPath::new("stargate-system-policy.tsv").expect("fixed policy filename");
    let loaded=match host.world_data_files().read(&file){
        Ok(bytes)=>std::str::from_utf8(&bytes).ok().and_then(decode),
        Err(ConfigFileError::NotFound)=>Some(DEFAULT),
        Err(_)=>None,
    };
    if loaded.is_none(){eprintln!("Stargate Journey could not read Stargate settings; using Java defaults and preserving the file.");}
    *SETTINGS.write().unwrap_or_else(|error| error.into_inner()) = loaded.unwrap_or(DEFAULT);
}
fn settings() -> Settings { *SETTINGS.read().unwrap_or_else(|error| error.into_inner()) }
pub(crate) fn redstone() -> bool { settings().redstone }
pub(crate) fn kawoosh_living() -> bool { settings().kawoosh_living }
pub(crate) fn kawoosh_blocks() -> bool { settings().kawoosh_blocks }
pub(crate) fn system() -> bool { settings().system }
pub(crate) fn both_ends() -> bool { settings().both_ends }
pub(crate) fn upgrade() -> bool { settings().upgrade }
pub(crate) fn address_choice() -> bool { settings().address_choice }
pub(crate) fn universe_fast_rotation() -> bool { settings().universe_fast_rotation }
pub(crate) fn universe_best_direction() -> bool { settings().universe_best_direction }
pub(crate) const DEFAULT_OPEN_TICKS: i64 = open_time_ticks(WORMHOLE_OPEN_TIME.1);
pub(crate) fn max_open_ticks() -> i64 { open_time_ticks(settings().max_open_seconds) }
pub(crate) fn reverse_travel() -> (ReturnMode, bool) {
    let settings = settings();
    (settings.return_mode, settings.reverse_death)
}
pub(crate) fn obstruction_limit(tollan: bool, native_default: usize) -> usize {
    let settings = settings();
    let limit = if tollan { settings.tollan_obstruction } else { settings.obstruction };
    limit.unwrap_or(native_default)
}
pub(crate) fn creative()->bool{CLIENT.load(Ordering::Relaxed)}
pub(crate) fn allow_break(client: bool) -> bool {
    if client { BREAK_CLIENT.load(Ordering::Relaxed) } else { settings().allow_break }
}
pub(crate) fn clear_client(){
    CLIENT.store(CLASSIC_UPGRADE_DEFAULT,Ordering::Relaxed);
    BREAK_CLIENT.store(BREAK_CONNECTED_DEFAULT, Ordering::Relaxed);
}
pub(crate) fn register(r:&mut dyn Registrar){
    let typed=r.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:classic_gate_upgrade_settings".into()),receive);
    let _=CHANNEL.set(typed);
    let break_policy = r.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:connected_gate_break_policy".into()), receive_break);
    let _ = BREAK_CHANNEL.set(break_policy);
}
fn receive(policy:UpgradePolicy,context:&mut dyn IPayloadContext)->Result<(),String>{
    context.client_host().map_err(|e|format!("{e:?}"))?;
    CLIENT.store(policy.enabled,Ordering::Relaxed);
    Ok(())
}
fn receive_break(policy: BreakPolicy, context: &mut dyn IPayloadContext) -> Result<(), String> {
    context.client_host().map_err(|e| format!("{e:?}"))?;
    BREAK_CLIENT.store(policy.allowed, Ordering::Relaxed);
    Ok(())
}
pub(crate) fn sync(h:&mut dyn ServerHost,player:PlayerRef){
    if let Some(channel)=CHANNEL.get(){let _=channel.send(h,player,&UpgradePolicy{enabled:upgrade()});}
    if let Some(channel) = BREAK_CHANNEL.get() {
        let _ = channel.send(h, player, &BreakPolicy { allowed: allow_break(false) });
    }
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn legacy_single_row_and_partial_files_preserve_defaults(){
        assert_eq!(decode(&format!("{SYSTEM_WIDE_KEY}\tfalse\n")), Some(Settings { system: false, ..DEFAULT }));
        assert_eq!(decode(&format!("{CLASSIC_UPGRADE_KEY}\tfalse\n")), Some(Settings { upgrade: false, ..DEFAULT }));
        assert_eq!(decode(&format!("{CLASSIC_UPGRADE_KEY}\ttrue\n{SYSTEM_WIDE_KEY}\tfalse\n")),
                   Some(Settings { system: false, upgrade: true, ..DEFAULT }));
    }
    #[test]fn duplicates_unrecognized_keys_and_invalid_booleans_are_refused(){
        assert_eq!(decode(""),None);
        assert_eq!(decode("unknown\ttrue"),None);
        assert_eq!(decode(&format!("{SYSTEM_WIDE_KEY}\tno")),None);
        assert_eq!(decode(&format!("{CLASSIC_UPGRADE_KEY}\tfalse\n{CLASSIC_UPGRADE_KEY}\ttrue")),None);
        assert_eq!(decode(&format!("{RETURN_MODE_KEY}\ttrue")), None);
    }
    #[test]
    fn imported_modes_use_the_java_travel_rule_and_keep_death_policy_independent() {
        for (mode, ordinary, privileged) in [
            ("ENABLED", true, true), ("CREATIVE_ONLY", false, true), ("DISABLED", false, false),
        ] {
            let settings = decode(&format!("{RETURN_MODE_KEY}\t{mode}\n{REVERSE_DEATH_KEY}\tfalse")).unwrap();
            assert_eq!(settings.return_mode.allows(false), ordinary);
            assert_eq!(settings.return_mode.allows(true), privileged);
            assert!(!settings.reverse_death);
        }
    }
    #[test]
    fn connected_mining_option_keeps_the_original_boolean_setting() {
        let settings = decode(&format!("{BREAK_CONNECTED_KEY}\ttrue")).unwrap();
        assert!(settings.allow_break);
        assert!(!unbreakable(settings.allow_break, true));
        assert!(unbreakable(false, true));
        assert!(!unbreakable(false, false));
    }
    #[test]
    fn obstruction_limits_are_independent_and_reject_out_of_range_counts() {
        let cfg = decode(&format!("{}\t{}\n{}\t{}", OBSTRUCTION.0, OBSTRUCTION.2,
                                  TOLLAN_OBSTRUCTION.0, TOLLAN_OBSTRUCTION.1)).unwrap();
        assert_eq!(cfg.obstruction, Some(OBSTRUCTION.2));
        assert_eq!(cfg.tollan_obstruction, Some(TOLLAN_OBSTRUCTION.1));
        assert_eq!(decode(&format!("{}\t{}", OBSTRUCTION.0, OBSTRUCTION.2 + 1)), None);
    }
    #[test]
    fn universe_options_are_independent_and_use_the_java_defaults_for_missing_rows() {
        let fast = decode(&format!("{}\tfalse", UNIVERSE_FAST_ROTATION.0)).unwrap();
        assert!(!fast.universe_fast_rotation);
        assert_eq!(fast.universe_best_direction, UNIVERSE_BEST_DIRECTION.1);
        let best = decode(&format!("{}\tfalse", UNIVERSE_BEST_DIRECTION.0)).unwrap();
        assert!(!best.universe_best_direction);
        assert_eq!(best.universe_fast_rotation, UNIVERSE_FAST_ROTATION.1);
    }
    #[test]
    fn open_timeout_validates_seconds_and_uses_the_original_signed_arithmetic() {
        let (key, default, minimum, maximum) = WORMHOLE_OPEN_TIME;
        let config = decode(&format!("{key}\t{maximum}")).unwrap();
        assert_eq!(config.max_open_seconds, maximum);
        assert_eq!(DEFAULT_OPEN_TICKS, open_time_ticks(default));
        assert!(decode(&format!("{key}\t{}", i64::from(maximum) + 1)).is_none());
        assert!(decode(&format!("{key}\t{}", i64::from(minimum) - 1)).is_none());
    }
    #[test]
    fn choosing_an_address_does_not_enable_the_classic_upgrade() {
        let config = decode(&format!("{ADDRESS_CHOICE_KEY}\ttrue\n{CLASSIC_UPGRADE_KEY}\tfalse")).unwrap();
        assert!(config.address_choice);
        assert!(!config.upgrade);
    }
}
