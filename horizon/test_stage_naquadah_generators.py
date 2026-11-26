"""Exercise generated naquadah, fuel and DHD rules without launching Horizon."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from stage_naquadah_generators import config_settings, import_generator_config, stage
from test_stage_engraving import H, ROOT, SDK, COMPILER


class NaquadahGenerators(unittest.TestCase):
    def test_java_defaults_external_capabilities_and_rebase(self):
        with TemporaryDirectory() as directory:
            p=Path(directory)
            java=Path("src/main/java/net/povstalec/sgjourney")
            for file in ("StargateJourney.java","common/blocks/tech/NaquadahGeneratorBlock.java",
                         "common/blocks/tech/NaquadahReactorBlock.java", "common/blocks/tech/NaquadahGeneratorMarkIBlock.java",
                         "common/blocks/tech/NaquadahGeneratorMarkIIBlock.java",
                         "common/block_entities/tech/NaquadahGeneratorEntity.java","common/config/CommonNaquadahGeneratorConfig.java",
                         "common/config/CommonCrystalConfig.java","common/items/crystals/EnergyCrystalItem.java",
                         "common/config/CommonStargateConfig.java","common/config/CommonZPMConfig.java","common/block_entities/tech/EnergyBlockEntity.java",
                         "common/config/CommonTechConfig.java","common/config/CommonDHDConfig.java","common/config/StargateJourneyConfig.java",
                         "common/items/blocks/EnergyBlockItem.java", "common/items/NaquadahFuelRodItem.java","common/items/energy_cores/NaquadahGeneratorCoreItem.java",
                         "common/items/energy_cores/FusionCoreItem.java","common/init/BlockEntityInit.java","common/init/BlockInit.java",
                         "common/init/ItemInit.java","common/init/DataComponentInit.java","common/menu/NaquadahGeneratorMenu.java",
                         "common/capabilities/SGJourneyEnergy.java","client/screens/NaquadahGeneratorScreen.java"):
                dest=p/java/file
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy(ROOT/java/file,dest)
            shutil.copytree(ROOT/java/"common/block_entities/dhd",p/java/"common/block_entities/dhd")
            assets=Path("src/main/resources/assets/sgjourney")
            (p/assets/"textures/gui").mkdir(parents=True)
            shutil.copy(ROOT/assets/"textures/gui/naquadah_generator_gui.png",p/assets/"textures/gui")
            shutil.copytree(ROOT/assets/"lang",p/assets/"lang")
            defaults=p/java/"common/config/CommonNaquadahGeneratorConfig.java"
            defaults.write_text(defaults.read_text().replace('"server.naquadah_generator_mark_ii_energy_per_tick", 1_200L',
                                                            '"server.naquadah_generator_mark_ii_energy_per_tick", 1_999L'))
            pack=p/"pack"
            report=stage(p,pack)
            generated=(pack/"src/naquadah_generators_generated.rs").read_text()
            self.assertIn('("sgjourney:energy_crystal",500000,100000)',generated)
            self.assertIn('("sgjourney:advanced_energy_crystal",2000000,1000000)',generated)
            devices={name:(period,rate,capacity,transfer,energy,item) for name,_,period,rate,capacity,transfer,energy,item in report["devices"]}
            self.assertEqual(devices["sgjourney:naquadah_reactor"],(100,1000,100_000,100_000,False,False))
            self.assertEqual(devices["sgjourney:naquadah_generator_mark_ii"],(150,1999,1_200_000,1_000_000,True,True))
            self.assertEqual(set(report['explosion_removal_without_inventory_spill']), set(devices))
            ports = report["oriented_energy_ports"]
            self.assertEqual(report["output_order"], ["bottom", "clockwise", "counterclockwise"])
            self.assertEqual(len(ports), 12)
            for rotation in ("north", "east", "south", "west"):
                for face in ("up", "down"):
                    send, exposure = ports[f"{face}_{rotation}"]
                    self.assertEqual(send[0], {"up": "down", "down": "up"}[face])
                    self.assertEqual(send, exposure)
                    self.assertEqual(len(set(send)), 3)
            self.assertEqual(ports["north_up"][0], ["south", "east", "west"])
            for name in devices:
                block=name.split(":")[1]
                self.assertEqual(json.loads((pack/f"data/sgjourney/loot_table/blocks/{block}.json").read_text())["pools"],[])
                self.assertEqual(json.loads((pack/f"data/sgjourney/horizon/menu/{block}.json").read_text())["slots"],1)
            energy_item = p / java / "common/items/blocks/EnergyBlockItem.java"
            binding = energy_item.read_text()
            energy_item.write_text(binding.replace("if(!compoundtag1.equals(compoundtag2))", "if(compoundtag1.equals(compoundtag2))"))
            stage(p, pack)
            self.assertIn("fn setup_after_java_merge(changed: bool) -> bool { !changed }",
                          (pack/"src/naquadah_generators_generated.rs").read_text())
            energy_item.write_text(binding)
            subclass = p / java / "common/blocks/tech/NaquadahReactorBlock.java"
            intact = subclass.read_text()
            subclass.write_text(intact.replace("public long energyPerTick()", "public void onRemove() {}\npublic long energyPerTick()"))
            with self.assertRaisesRegex(ValueError, "NaquadahReactorBlock: onRemove"):
                stage(p, pack)
            subclass.write_text(intact)
            original=p/java/"common/block_entities/tech/NaquadahGeneratorEntity.java"
            java_entity = original.read_text()
            original.write_text(java_entity.replace("side == bottom || ", ""))
            changed = stage(p, pack)["oriented_energy_ports"]
            self.assertEqual(changed["north_up"], (["south", "east", "west"], ["east", "west"]))
            original.write_text(java_entity.replace("action == 1","action == 2",1))
            with self.assertRaisesRegex(ValueError,"generator source"):
                stage(p,pack)

    def test_import_uses_rebased_config_key_and_full_java_long_range(self):
        path = ROOT / "src/main/java/net/povstalec/sgjourney/common/config/CommonNaquadahGeneratorConfig.java"
        config = path.read_text(encoding="utf-8")
        self.assertEqual(len(config_settings(config)), 13)
        config = config.replace('"server.naquadah_reactor_capacity"', '"server.rebased_capacity"')
        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "sgjourney-common.toml"
            output = root / "naquadah-generator-settings.tsv"
            value = 2**63 - 1
            original.write_text(f"[server]\nrebased_capacity = {value}\nunused_setting = 305\n")
            import_generator_config(config, original, output)
            self.assertEqual(output.read_text(), f"sgjourney-generator-settings-v1\nrebased_capacity\t{value}\n")
            with self.assertRaises(FileExistsError):
                import_generator_config(config, original, output)
            original.write_text(f"[server]\nrebased_capacity = {value + 1}\n")
            with self.assertRaisesRegex(ValueError, "rebased_capacity must be an integer"):
                import_generator_config(config, original, root / "out.tsv")

    def test_actual_transpiler_and_native_energy_cases(self):
        converter=os.environ.get("SGJ_JAVA2RUST") or shutil.which("new-java2rust")
        if not (converter and SDK and COMPILER.is_file()):
            self.skipTest("pinned converter and SDK required for native scenarios")
        with TemporaryDirectory() as directory:
            p=Path(directory);stage(ROOT,p);src=p/"src"
            java=ROOT/"src/main/java/net/povstalec/sgjourney/common/sgjourney"
            for source_name, rust_name in (("MachineProgressRules.java", "machine_progress_rules.rs"),
                                           ("EnergyRules.java", "energy_rules.rs")):
                converted=subprocess.run([converter,java/source_name],capture_output=True,check=True,timeout=110)
                (src/rust_name).write_bytes(converted.stdout)
            for name in ["naquadah_generators.rs","naquadah_generator_inventory.rs","naquadah_generator_placement.rs","naquadah_generator_settings.rs",
                         "naquadah_dhd_core.rs","dhd_energy_relay.rs","energy_reading.rs"]:
                shutil.copy(H/"native-dev/src"/name,src/name)
            entry=src/"lib.rs"
            entry.write_text("""
#[path="energy_reading.rs"] mod pda;
mod naquadah_generators; mod machine_progress_rules; mod energy_rules;
mod machines {
 pub mod harvest { pub fn exploded(_: &mut dyn mod_api::ServerHost,_: &mod_api::OnBlockExplodedEvent<'_>){} }
 pub use crate::machine_progress_rules::MachineProgressRules;
 pub fn open_machine_menu(_: &mut dyn mod_api::ServerHost,_:&mod_api::UseWithoutItemEvent<'_>,_:usize)->Option<mod_api::InteractionResult>{None}
}
use mod_api::{ServerHost,LevelRef,ItemStack};
mod energy{pub use crate::energy_rules::EnergyRules; pub const ENERGY_COMPONENT:&str="sgjourney:energy";pub fn energy_to_target(t:i64,s:i64,l:i64)->i64{(t-s).min(l)}}
mod energy_items{use super::*;pub fn is_zpm(_:&dyn ServerHost,_:&ItemStack)->bool{false}pub fn debit_dhd_zpm(_:ItemStack,_:i64)->Option<(ItemStack,i64)>{None}}
mod gate_registry{use super::*;pub struct GateRegistry;impl GateRegistry{pub fn dhd_energy_link(&self,_:&mut dyn ServerHost,_:LevelRef,_:[i32;3],_:i32)->Option<[i32;3]>{None}}}
mod dhd_crystals{use super::*;pub struct Effects{pub energy_target:i64,pub range:i32,pub max_energy_transfer:i64}
pub fn effects(_:&dyn ServerHost,_:LevelRef,_:[i32;3],_:i32)->Effects{unreachable!()}}
mod milky_way_generated {pub const DHD_LINK_DISTANCE:i32=16;}
mod milky_way{pub mod power{use crate::*;pub trait LongEnergyReceiver{fn insert(&self,h:&mut dyn ServerHost,amount:i64,zero:bool)->Result<i64,()>;}
pub const LONG_ENERGY: mod_api::CapabilityKey<dyn LongEnergyReceiver> = mod_api::CapabilityKey::new("sgjourney:long_energy");
pub fn stored_at(_:&dyn ServerHost,_:LevelRef,_:[i32;3])->Option<i64>{None}
pub fn receive_gate(_:&mut dyn ServerHost,_:LevelRef,_:[i32;3],_:i64,_:bool)->Result<i64,()>{Err(())}}
pub fn property<'a>(_: &'a str,_:&str)->Option<&'a str>{None}}
#[test]fn reaction_ticks_do_not_burn_another_rod_mid_reaction(){
 use machines::MachineProgressRules as R;
 assert_eq!(R::generator_action(false,true,0,100,true),0);
 assert_eq!(R::generator_action(true,false,0,100,true),0);
 assert_eq!(R::generator_action(true,true,0,100,false),1);
 assert_eq!(R::generator_action(true,false,1,100,true),2);
 assert_eq!(R::generator_action(true,true,1,100,false),0);
 assert_eq!(R::generator_action(true,true,100,100,true),3);
 let high = energy::EnergyRules::generation_total(i64::MAX, 1);
 assert_eq!(high, i64::MIN);
 assert!(energy::EnergyRules::generation_fits(80, 80));
 assert!(!energy::EnergyRules::generation_fits(81, 80));
 assert!(R::generator_can_store(72, 80, true));
 assert!(!R::generator_can_store(80, 80, true));
 assert!(!R::generator_can_store(72, 80, false));
}
""")
            binary=p/"generator-tests.exe"
            args=[COMPILER,"--edition=2024","-Awarnings","-C","prefer-dynamic","--test","-o",binary]
            libs=[SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]
            for lib in libs:args+=["-L","dependency="+str(lib)]
            args+=["--extern",f"mod_api={SDK/'runtime/deps/mod_api.dll'}",entry]
            result=subprocess.run(args,capture_output=True,text=True,cwd=p,timeout=120)
            self.assertEqual(result.returncode,0,result.stderr)
            env=dict(os.environ,PATH=os.pathsep.join([str(COMPILER.parent),*map(str,reversed(libs)),os.environ.get("PATH","")]))
            result=subprocess.run([binary,"--test-threads=1"],capture_output=True,text=True,env=env,cwd=p,timeout=25)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
