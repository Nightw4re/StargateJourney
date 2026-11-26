"""Verify the floating-point Java rule regenerated after an upstream comparison changes."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from stage_mesh import body

ROOT=Path(__file__).resolve().parents[1]
JAVA=ROOT/"src/main/java/net/povstalec/sgjourney/common/sgjourney/CopperWeatheringRules.java"

class SharedCopperWeathering(unittest.TestCase):
    @unittest.skipUnless((os.environ.get("SGJ_JAVA2RUST") or shutil.which("new-java2rust"))
                         and shutil.which("rustc"),"Standalone converter and Rust required")
    def test_upstream_formula_and_strict_random_threshold(self):
        translator=os.environ.get("SGJ_JAVA2RUST") or shutil.which("new-java2rust")
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            for changed in (False, True):
                text=JAVA.read_text(encoding="utf8")
                if changed:
                    text=text.replace("modifier * modifier * chanceModifier","modifier * chanceModifier")
                java=p/JAVA.name
                java.write_text(text,encoding="utf8")
                generated=subprocess.run([translator,java],check=True,capture_output=True,timeout=45).stdout.decode("utf8")
                # All four functions are numeric. Compile their actual emitted bodies in isolation
                # so this test does not rebuild the converter's Java collections support.
                methods=[]
                for name in ["younger","older","chance","passes"]:
                    matched=re.search(r"pub fn "+name+r"\s*\([^{};]*?\)\s*->\s*(?:bool|f32)\s*\{",generated)
                    self.assertIsNotNone(matched,name)
                    methods.append(matched[0]+body(generated,matched.end()-1)[0]+"}")
                expected="0.25" if changed else "0.125"
                rust=p/"check.rs"
                rust.write_text("\n".join(methods)+"""
fn main(){
    assert!(younger(0,1)); assert!(!younger(1,1));
    assert!(older(2,1)); assert!(!older(0,1));
    assert!(passes(0.499,0.5)); assert!(!passes(0.5,0.5));
    assert_eq!(chance(0,0,0.5),0.5); assert_eq!(chance(1,1,0.0),0.0);
    assert_eq!(chance(0,1,0.5),EXPECTED);
}
""".replace("EXPECTED",expected),encoding="utf8")
                bin=p/("copper.exe" if os.name=="nt" else "copper")
                subprocess.run(["rustc","--edition=2021",rust,"-o",bin],check=True,capture_output=True,timeout=30)
                subprocess.run([bin],check=True,capture_output=True,timeout=15)
