//! SyncedConfig values behind both registered EnergyCrystalItem and TransferCrystalItem tiers.
use mod_api::{Host, IPayloadContext, PayloadId, PlayerRef, Registrar, ServerHost, ToClient};
use std::sync::{OnceLock,RwLock};
use crate::common_config::{OptionSpec,Values};

struct Tier {
    item:&'static str,
    transfer_item:&'static str,
    capacity:usize,
    rate:usize,
    target:usize,
    transfer_rate:usize,
}
include!("crystal_settings_generated.rs");

#[path="crystal_display.rs"] mod display;

static SERVER:OnceLock<RwLock<Values>>=OnceLock::new();
static CLIENT:OnceLock<RwLock<Values>>=OnceLock::new();
static CHANNEL:OnceLock<ToClient<CrystalSettings>>=OnceLock::new();
#[derive(mod_api::PayloadCodec)]
struct CrystalSettings { values:String }
static MEMORY_CLIENT:OnceLock<RwLock<Values>>=OnceLock::new();
static MEMORY_CHANNEL:OnceLock<ToClient<MemorySettings>>=OnceLock::new();
#[derive(mod_api::PayloadCodec)]
struct MemorySettings { values:String }

fn memory_client()->&'static RwLock<Values> {
    MEMORY_CLIENT.get_or_init(||RwLock::new(Values::default()))
}
fn memory_capacity_with(values:&Values,id:&str)->Option<usize> {
    let (_,index)=MEMORY_ITEMS.iter().find(|(item,_)|*item==id)?;
    usize::try_from(values.value(&MEMORY_OPTIONS[*index])).ok()
}
pub(crate) fn memory_capacity(id:&str, client:bool)->Option<usize> {
    let configured=if client {memory_client()} else {values(false)};
    memory_capacity_with(&configured.read().unwrap(),id)
}

fn values(client:bool)->&'static RwLock<Values> {
    (if client {&CLIENT} else {&SERVER}).get_or_init(||RwLock::new(Values::default()))
}
pub(crate) fn load(host:&dyn Host) {
    let settings=Values::load(host,"stargatejourney_dev/crystal-common.tsv",FILE_OPTIONS);
    *values(false).write().unwrap()=settings;
}
pub(crate) fn clear_client() { *values(true).write().unwrap()=Values::default(); *memory_client().write().unwrap()=Values::default(); }
pub(crate) fn sync(host:&mut dyn ServerHost,player:PlayerRef) {
    if let Some(channel)=MEMORY_CHANNEL.get() {
        let text=values(false).read().unwrap().encode(MEMORY_OPTIONS);
        let _=channel.send(host,player,&MemorySettings{values:text});
    }
    if let Some(channel)=CHANNEL.get() {
        let text=values(false).read().unwrap().encode(OPTIONS);
        let _=channel.send(host,player,&CrystalSettings{values:text});
    }
}
pub(crate) fn register(r:&mut dyn Registrar) {
    display::register(r);
    let channel=r.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:crystal_configuration".into()),receive);
    let _=CHANNEL.set(channel);
    let memory=r.payload_handlers().registrar("1").optional().play_to_client_typed(
        PayloadId("sgjourney:memory_crystal_configuration".into()),receive_memory);
    let _=MEMORY_CHANNEL.set(memory);
}
fn receive_memory(payload:MemorySettings, ctx:&mut dyn IPayloadContext)->Result<(),String> {
    ctx.client_host().map_err(|e|format!("{e:?}"))?;
    if payload.values.lines().count()!=MEMORY_OPTIONS.len() {return Err("Incomplete memory capacity configuration".into());}
    let settings=Values::decode(MEMORY_OPTIONS,&payload.values).ok_or("Invalid memory capacity configuration")?;
    *memory_client().write().unwrap()=settings;
    Ok(())
}
fn receive(payload:CrystalSettings, ctx:&mut dyn IPayloadContext)->Result<(),String> {
    ctx.client_host().map_err(|e|format!("{e:?}"))?;
    if payload.values.lines().count()!=OPTIONS.len() {return Err("Incomplete synced crystal configuration".into());}
    let settings=Values::decode(OPTIONS,&payload.values).ok_or("Invalid synced crystal configuration")?;
    *values(true).write().unwrap()=settings;
    Ok(())
}

pub(crate) fn storage(id:&str, client:bool)->Option<(i64,i64)> {
    storage_with(&values(client).read().unwrap(),id)
}
fn storage_with(values:&Values,id:&str)->Option<(i64,i64)> {
    let tier=TIERS.iter().find(|tier|tier.item==id)?;
    Some((values.value(&OPTIONS[tier.capacity]),values.value(&OPTIONS[tier.rate])))
}
pub(crate) fn targets(client:bool)->[i64;2] {
    let values=values(client).read().unwrap();
    TIERS.each_ref().map(|tier|values.value(&OPTIONS[tier.target]))
}
pub(crate) fn transfer_rates(client:bool)->[i64;2] {
    let values=values(client).read().unwrap();
    TIERS.each_ref().map(|tier|values.value(&OPTIONS[tier.transfer_rate]))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn synced_memory_capacity_respects_each_registered_tier_and_the_existing_energy_channel() {
        let file=Values::decode(FILE_OPTIONS,"memory_crystal_capacity\t2\nadvanced_memory_crystal_capacity\t29\nenergy_crystal_capacity\t9100000000\n").unwrap();
        let client=Values::decode(MEMORY_OPTIONS,&file.encode(MEMORY_OPTIONS)).unwrap();
        assert_eq!(memory_capacity_with(&client,"sgjourney:memory_crystal"),Some(2));
        assert_eq!(memory_capacity_with(&client,"sgjourney:advanced_memory_crystal"),Some(29));
        assert_eq!(memory_capacity_with(&client,"sgjourney:energy_crystal"),None);
        let energy=Values::decode(OPTIONS,&file.encode(OPTIONS)).unwrap();
        assert_eq!(storage_with(&energy,"sgjourney:energy_crystal").unwrap().0,9_100_000_000);
    }
    #[test] fn charge_capacity_and_io_remain_separate_for_each_tier() {
        let values=Values::decode(OPTIONS,"energy_crystal_capacity\t9100000000\nenergy_crystal_max_transfer\t32\nadvanced_energy_crystal_capacity\t7200000000\nadvanced_energy_crystal_max_transfer\t2048\n").unwrap();
        assert_eq!(storage_with(&values,"sgjourney:energy_crystal"),Some((9_100_000_000,32)));
        assert_eq!(storage_with(&values,"sgjourney:advanced_energy_crystal"),Some((7_200_000_000,2048)));
        assert_eq!(storage_with(&values,"sgjourney:transfer_crystal"),None);
    }
    #[test] fn server_values_round_trip_by_java_key_without_losing_long_precision() {
        let mut lines=String::new();
        for (index,spec) in OPTIONS.iter().enumerate() {
            let value=spec.max.saturating_sub(index as i64).max(spec.min);
            lines.push_str(&format!("{}\t{}\n",spec.key,value));
        }
        let server=Values::decode(OPTIONS,&lines).unwrap();
        let client=Values::decode(OPTIONS,&server.encode(OPTIONS)).unwrap();
        for tier in &TIERS {
            assert!(tier.item.contains("energy_crystal"));
            assert!(tier.transfer_item.contains("transfer_crystal"));
            for index in [tier.capacity,tier.rate,tier.target,tier.transfer_rate] {
                assert_eq!(client.value(&OPTIONS[index]),server.value(&OPTIONS[index]));
            }
        }
    }
}
