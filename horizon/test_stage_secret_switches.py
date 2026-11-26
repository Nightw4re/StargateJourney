"""Check both original switch registrations and type-check the engine adapter alone."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_secret_switches import stage
from test_stage_engraving import ROOT, H, COMPILER, SDK


class SecretSwitch(unittest.TestCase):
    def test_original_rules_and_weak_signal(self):
        java = ROOT / "src/main/java/net/povstalec/sgjourney/common"
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            src = target / "src"
            src.mkdir()
            self.assertEqual(stage(java,target),["sgjourney:sandstone_switch","sgjourney:red_sandstone_switch"])
            source = (src/"secret_switches_generated.rs").read_text()
            test = src/"logic.rs"
            test.write_text("mod source {" + source + """
                #[test] fn toggle() {
                    assert_eq!((FLAG,UPDATE),("powered",3));
                    assert_eq!(signal(true),15);
                    assert_eq!(signal(false),0);
                }
            }""")
            binary = target/"switch-test.exe"
            subprocess.run(["rustc","--edition=2021","--test","-Awarnings",test,"-o",binary],check=True)
            subprocess.run([binary],check=True,capture_output=True)
            if not SDK or not COMPILER.is_file():
                return
            shutil.copy(H/"native-dev/src/secret_switches.rs",src)
            (src/"lib.rs").write_text("""mod milky_way {
                pub fn property<'a>(_:&'a str,_:&str)->Option<&'a str>{None}
            }
            mod secret_switches;""")
            args = [COMPILER,"--edition=2024","--crate-type=lib","--emit=metadata","-Awarnings"]
            for path in (SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"):
                args += ["-L","dependency="+str(path)]
            for lib in ("mod_api","mod_vocab"):
                args += ["--extern",f"{lib}={SDK/'runtime/deps'/(lib+'.dll')}"]
            run = subprocess.run([*args,"--out-dir",target,src/"lib.rs"],cwd=target,capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)

