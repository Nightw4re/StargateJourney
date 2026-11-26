"""Exercise original Common registrations, per-world import, and the native settings adapter."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from stage_battery_settings import convert, schemas
from stage_machine_harvest import stage
from test_stage_engraving import ROOT, H, SDK, COMPILER

JAVA = ROOT / "src/main/java/net/povstalec/sgjourney"
COMMON = JAVA/"common"


class BatterySettings(unittest.TestCase):
    def test_real_common_paths_partial_values_and_invalid_input(self):
        with TemporaryDirectory() as d:
            tmp = Path(d)
            original, out = tmp/"common.toml", tmp/"world.tsv"
            original.write_text('["Stargate Journey Common Config"."Tech Config".server]\n'
                                'large_naquadah_battery_capacity=9223372036854775807\n'
                                '["Stargate Journey Common Config"."ZPM Config".server]\n'
                                'tech_uses_zero_point_energy=false\n')
            convert(COMMON,original,out)
            self.assertEqual(out.read_text().splitlines(),["large_naquadah_battery_capacity\t9223372036854775807",
                                                         "tech_uses_zero_point_energy\tfalse"])
            with self.assertRaises(FileExistsError):
                convert(COMMON,original,out)
            for value in ("0","true","9223372036854775808"):
                original.write_text("[server]\nlarge_naquadah_battery_max_transfer="+value)
                with self.assertRaisesRegex(ValueError,"max_transfer"):
                    convert(COMMON,original,tmp/"bad")
                self.assertFalse((tmp/"bad").exists())
            original.write_text('[server]\nlarge_naquadah_battery_capacity=17\n'
                                '["Stargate Journey Common Config"."Tech Config".server]\n'
                                'large_naquadah_battery_capacity=18\n')
            with self.assertRaisesRegex(ValueError,"Ambiguous"):
                convert(COMMON,original,tmp/"bad")

    def test_java_key_and_category_rename_are_imported_after_rebase(self):
        with TemporaryDirectory() as d:
            common = Path(d)/"common"
            for path in ("init/BlockInit.java", "block_entities/tech/BatteryBlockEntity.java",
                         "block_entities/tech/EnergyBlockEntity.java","config/StargateJourneyConfig.java",
                         "config/CommonTechConfig.java","config/CommonZPMConfig.java"):
                dest = common/path
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(COMMON/path,dest)
            tech=common/"config/CommonTechConfig.java"
            tech.write_text(tech.read_text().replace('"server.large_naquadah_battery_capacity"','"server.new_limit"'))
            cfg=common/"config/StargateJourneyConfig.java"
            cfg.write_text(cfg.read_text().replace('push("Tech Config")','push("New Tech")'))
            rows, names, _=schemas(common)
            self.assertEqual(names["CAPACITY"],"new_limit")
            self.assertEqual(rows.rows["new_limit"],("Number",1_000_000_000,1,2**63-1))
            source,out=common/"config.toml",common/"new.tsv"
            source.write_text('["Stargate Journey Common Config"."New Tech".server]\nnew_limit=7000000000\n')
            convert(common,source,out)
            self.assertEqual(out.read_text(),"new_limit\t7000000000\n")

    @unittest.skipUnless(SDK and COMPILER.is_file(),"pinned SDK unavailable")
    def test_isolated_native_world_merging_and_local_client_capacity(self):
        with TemporaryDirectory() as d:
            dest=Path(d)
            stage(JAVA,ROOT/"src/main/resources",dest)
            path=dest/"src"
            for name in ("common_config.rs","battery_settings.rs"):
                shutil.copyfile(H/"native-dev/src"/name,path/name)
            entry=path/"lib.rs"
            entry.write_text('mod common_config;\ninclude!("battery_generated.rs");\nmod battery_settings;\n')
            binary=dest/"battery_settings.exe"
            libs=[SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]
            args=[COMPILER,"--edition=2024","-Awarnings","-C","prefer-dynamic","--test","-o",binary]
            for lib in libs: args+=["-L","dependency="+str(lib)]
            args+=["--extern","mod_api="+str(SDK/"runtime/deps/mod_api.dll"),entry]
            result=subprocess.run(args,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            env=dict(os.environ,PATH=os.pathsep.join([str(COMPILER.parent),*map(str,reversed(libs)),os.environ["PATH"]]))
            result=subprocess.run([binary,"--test-threads=1"],capture_output=True,text=True,env=env)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
