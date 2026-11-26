"""Exercise the actual Java Common schema and the hostless retaining recipe on the pinned ABI."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from stage_zpm_settings import convert, schema
from test_stage_engraving import H, COMPILER, SDK
from test_stage_retaining_recipes import JAVA, MAIN, retaining


class ZpmSettings(unittest.TestCase):
    def test_original_nested_config_preserves_longs_and_refuses_ambiguous_or_invalid_imports(self):
        common = JAVA / "common"
        spec, owners = schema(common)
        key, = owners
        self.assertEqual(spec.rows[key][2:], (1, 2**63-1))
        heading = '["Stargate Journey Common Config"."ZPM Config".server]'
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "config.toml"
            target = Path(folder) / "zpm-common.tsv"
            for text in (f"[server]\n{key}=0", f"{heading}\n{key}=true",
                         f"[server]\n{key}=4\n{heading}\n{key}=5"):
                source.write_text(text, encoding="utf8")
                with self.assertRaises(ValueError):
                    convert(common, source, target)
                self.assertFalse(target.exists())
            source.write_text(f"{heading}\n{key}={2**63-1}", encoding="utf8")
            convert(common, source, target)
            self.assertEqual(target.read_text(), f"{key}\t{2**63-1}\n")
            with self.assertRaises(FileExistsError):
                convert(common, source, target)

    @unittest.skipUnless(SDK and COMPILER.is_file(), "pinned Horizon SDK unavailable")
    def test_retained_charge_uses_authority_and_explicit_zero_survives(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            retaining.generate(JAVA, MAIN/"resources", out, {})
            src = out/"src"
            for name in ("common_config.rs", "zpm_settings.rs", "retaining_recipes.rs"):
                shutil.copy(H/"native-dev/src"/name, src/name)
            spec, owners = schema(JAVA/"common")
            default = spec.rows[next(iter(owners))][1]
            (src/"zpm_settings_generated.rs").write_text(spec.rust(), encoding="utf8")
            (src/"lib.rs").write_text("""
mod common_config;
mod energy_items {
    pub const LEVEL_ENERGY: i64 = DEFAULT_VALUE;
    pub(crate) mod zpm_settings {
        include!("settings_body.rs");
        pub(crate) fn simulate(server: Option<i64>, client: Option<i64>) {
            *SERVER.lock().unwrap() = server;
            *CLIENT_SYNCED.lock().unwrap() = client;
        }
    }
}
mod retaining_recipes {
    include!("recipe_body.rs");
    #[test] fn configured_retaining_charge() {
        use crate::energy_items::{LEVEL_ENERGY, zpm_settings::*};
        let amount = |patch: Option<&Compound>| retained_input(ZPM_ITEMS[0], patch, None).unwrap().0;
        simulate(Some(i64::MAX), Some(53));
        assert_eq!(amount(None), i64::MAX);
        for value in [0, 13] {
            assert_eq!(amount(Some(&Compound::from([(ENERGY_COMPONENT.into(), Tag::Long(value))]))), value);
        }
        stop();
        assert_eq!(amount(None), 53);
        clear_client();
        assert_eq!(amount(None), LEVEL_ENERGY);
    }
}
""".replace("DEFAULT_VALUE", str(default)), encoding="utf8")
            for source, dest in (("zpm_settings.rs","settings_body.rs"), ("retaining_recipes.rs","recipe_body.rs")):
                (src/dest).write_text((src/source).read_text(encoding="utf8").replace("//!", "//"), encoding="utf8")
            libs = [SDK/"api/deps", SDK/"api/host", SDK/"runtime/deps"]
            args = [str(COMPILER),"--edition=2024","--test","-Awarnings","-C","prefer-dynamic"]
            for path in libs:
                args += ["-L","dependency="+str(path)]
            args += ["--extern",f"mod_api={libs[-1]/'mod_api.dll'}","-o",str(out/"check.exe"), str(src/"lib.rs")]
            env = os.environ.copy()
            env["PATH"] = os.pathsep.join(str(p) for p in [COMPILER.parent, *reversed(libs)]) + os.pathsep + env["PATH"]
            for command in (args,[str(out/"check.exe"),"retaining_recipes::configured_retaining_charge","--exact"]):
                run = subprocess.run(command, cwd=out, capture_output=True, text=True, env=env, timeout=90)
                self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
