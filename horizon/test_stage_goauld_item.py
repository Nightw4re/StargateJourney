from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_goauld_item as goauld

JAVA=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"


class GoauldItemTests(unittest.TestCase):
    def test_consume_before_success_requires_review(self):
        read=goauld.source
        def change(path):
            original=read(path)
            if path.name=="GoauldItem.java":
                original=original.replace("if(cap == null", "stack.shrink(1);\n\t\tif(cap == null")
            return original
        with TemporaryDirectory() as tmp,patch.object(goauld,"source",change):
            with self.assertRaisesRegex(ValueError,"consumption order"):
                goauld.stage(JAVA,Path(tmp))

    @unittest.skipUnless(shutil.which("rustc"),"standalone Rust compiler unavailable")
    def test_source_bound_targets_and_rebased_stack_display(self):
        read=goauld.source
        def change(path):
            original=read(path)
            if path.name=="GoauldItem.java":
                original=original.replace("13.0F * getHealth", "17.0F * getHealth").replace("f / 3.0F","f / 5.0F")
            return original
        with TemporaryDirectory() as tmp,patch.object(goauld,"source",change):
            dest=Path(tmp)
            report=goauld.stage(JAVA,dest)
            self.assertEqual(report["mob_host_candidates"],["minecraft:villager","sgjourney:human"])
            test=dest/"src/verify.rs"
            test.write_text('''include!("goauld_item_generated.rs");
#[test]
fn healthy_wounded_and_invalid_stacks() {
    assert_eq!(display(MAX_HEALTH),None);
    assert_eq!(display(0.),None);
    assert_eq!(display(f32::NAN),None);
    assert_eq!(display(MAX_HEALTH/2.),Some((9,0.1)));
    assert!(!MOB_HOSTS.contains(&"minecraft:cow"));
}
''')
            exe=dest/"item_test.exe"
            subprocess.run(["rustc","--test",str(test),"-o",str(exe)],check=True,capture_output=True,timeout=30)
            subprocess.run([str(exe)],check=True,capture_output=True,timeout=30)

