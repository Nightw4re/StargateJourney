from pathlib import Path
from test_stage_engraving import SDK,COMPILER
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_machine_dump as rules

COMMON=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney/common"

class ContainerDump(unittest.TestCase):
    def test_rebased_count_and_original_output_admission(self):
        original=rules.source
        def two(path):
            text=original(path)
            if path.name=="InventoryUtil.java":
                text=text.replace("from.extractItem(fromSlot, 1,", "from.extractItem(fromSlot, 2,")
            return text
        with patch.object(rules,"source",two):
            self.assertIn("source.min(2)",rules.generate(COMMON))
        def altered(path):
            text=original(path)
            if path.name=="AbstractLiquidizerEntity.java":
                text=text.replace("return stack.getCapability(Capabilities.FluidHandler.ITEM) != null;", "return true;")
            return text
        with patch.object(rules,"source",altered),self.assertRaisesRegex(ValueError,"destination"):
            rules.generate(COMMON)

    @unittest.skipUnless(SDK and COMPILER.is_file(), "pinned SDK unavailable")
    def test_actual_transactional_adapter_typechecks(self):
        host=(Path(__file__).parent/"native-dev/src/machines.rs").read_text()
        adapter=host[host.index("fn dump_container("):host.index("struct OpenLiquidizer;")]
        with tempfile.TemporaryDirectory() as temp:
            dest=Path(temp)
            entry=dest/"dump.rs"
            entry.write_text("use mod_api::*;\nconst EMPTY_BUCKET:&str=\"minecraft:bucket\";\nconst BUCKETS:&[(&str,&str)]=&[];\nmod generated {"+rules.generate(COMMON)+"}\n"+adapter)
            cmd=[COMPILER,"--edition=2024","-Awarnings","--emit=metadata","--crate-type=lib","-o",dest/"dump.rmeta"]
            for dependency in (SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"):
                cmd+=["-L","dependency="+str(dependency)]
            result=subprocess.run(cmd+["--extern","mod_api="+str(SDK/"runtime/deps/mod_api.dll"),entry],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)

    @unittest.skipUnless(shutil.which("rustc"),"rustc unavailable")
    def test_original_dump_moves_one_and_preserves_saturated_or_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            test=root/"test.rs"
            test.write_text("mod generated {\n"+rules.generate(COMMON)+"}\n"+"""
fn main(){
    let move_one=generated::dump_counts;
    assert_eq!(move_one(5,63,64,true), Some((4,64)));
    assert_eq!(move_one(2,0,1,true), Some((1,1)));
    assert_eq!(move_one(1,2,3,true), Some((0,3)));
    assert_eq!(move_one(2,3,3,true), None);
    assert_eq!(move_one(1,64,99,true), None);
    assert_eq!(move_one(2,0,64,false), None);
    assert_eq!(move_one(0,0,64,true), None);
    assert_eq!(move_one(2,u32::MAX,u32::MAX,true), None);
}""")
            binary=root/"test.exe"
            subprocess.run(["rustc","--edition=2021",test,"-o",binary],check=True,timeout=20)
            subprocess.run([binary],check=True,timeout=10)
