"""Exercise original interface item placement with actual component bindings and SDK tags."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_stage_engraving import SDK,COMPILER,H,ROOT
from stage_interface_energy import stage


@unittest.skipUnless(SDK and COMPILER.is_file(), "pinned SDK unavailable")
class InterfacePlacementTests(unittest.TestCase):
    def test_crafted_and_saved_interface_stacks(self):
        with tempfile.TemporaryDirectory() as folder:
            pack=Path(folder)
            src=pack/"src"
            src.mkdir()
            stage(ROOT/"src/main/java/net/povstalec/sgjourney",pack)
            shutil.copyfile(H/"native-dev/src/interface_placement.rs",src/"interface_placement.rs")
            entry=src/"main.rs"
            entry.write_text('''
#[derive(Clone,Copy)]
struct Profile {capacity:i64,receive:i64,forward:i64}
include!("interface_energy_generated.rs");
mod placement {
    include!("fixture.rs");
    pub fn check() {
        let run=|data:Option<Tag>,energy:Option<Tag>,target:Option<Tag>|setup_patch(|name|match name{
            "minecraft:block_entity_data"=>data.clone(),"sgjourney:energy"=>energy.clone(),
            "sgjourney:energy_target"=>target.clone(),_=>panic!("unexpected component")
        });
        // A standard result from each of the two retaining shaped recipes.
        let unique:std::collections::BTreeSet<_>=INTERFACE_ITEM_TYPES.iter().map(|(i,_)|i).collect();
        assert_eq!(unique.len(),3);
        for &(item,entity) in INTERFACE_ITEM_TYPES {
            let patch=run(None,Some(Tag::Long(900)),None);
            let state=format!("{item}[facing=north]");
            assert!(place(&state,entity,patch.clone(),|p|p==patch));
            let mut calls=0;
            assert!(!place(&state,entity,patch.clone(),|_|{calls+=1;false}));
            assert_eq!(calls,1);
            assert!(!place(&state,"minecraft:chest",patch.clone(),|_|panic!("wrong entity")));
            assert!(!place("minecraft:chest",entity,patch.clone(),|_|panic!("wrong block")));
        }
        for charge in [0,50_000,i64::MAX] {
            let patch=run(None,Some(Tag::Long(charge)),Some(Tag::Long(-1)));
            assert_eq!(patch.get(&ENERGY_KEY.into()),Some(&Tag::Long(charge)));
            assert_eq!(patch.get(&TARGET_KEY.into()),Some(&Tag::Long(-1)));
        }
        let equal=Compound::from([(ENERGY_KEY.into(),Tag::Long(0)),(TARGET_KEY.into(),Tag::Long(DEFAULT_TARGET))]);
        assert!(run(Some(Tag::Compound(equal)),Some(Tag::Long(42)),None).is_empty());
        assert!(run(Some(Tag::Compound(Compound::new())),Some(Tag::Long(42)),None).is_empty());
        let changed=Compound::from([(ENERGY_KEY.into(),Tag::Long(300))]);
        let patch=run(Some(Tag::Compound(changed)),Some(Tag::Long(600)),None);
        assert_eq!(patch,Compound::from([(ENERGY_KEY.into(),Tag::Long(600))]));
        assert!(run(None,Some(Tag::Int(100)),None).is_empty());
        assert!(run(None,None,None).is_empty());
    }
}
fn main(){placement::check()}
''', encoding="utf8")
            source=(src/"interface_placement.rs").read_text()
            (src/"fixture.rs").write_text("\n".join(l for l in source.splitlines() if not l.startswith("//!")))
            libs=[SDK/"api/deps", SDK/"api/host", SDK/"runtime/deps"]
            binary=pack/"test.exe"
            args=[COMPILER,"--edition=2024","-Awarnings","-C","prefer-dynamic","-o",binary]
            for path in libs:args+=["-L","dependency="+str(path)]
            compile=subprocess.run(args+["--extern","mod_api="+str(SDK/"runtime/deps/mod_api.dll"),entry],capture_output=True,text=True,timeout=90)
            self.assertEqual(compile.returncode,0,compile.stderr)
            env=dict(os.environ, PATH=os.pathsep.join([str(COMPILER.parent),*map(str,reversed(libs)),os.environ["PATH"]]))
            subprocess.run([binary],check=True,env=env,timeout=15)
