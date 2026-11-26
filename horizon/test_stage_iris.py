import subprocess
import shutil
import tempfile
import unittest
from pathlib import Path
from test_stage_engraving import ROOT
from stage_assets import write_json
from stage_iris import stage


class IrisTests(unittest.TestCase):
    def test_interface_hooks_attach_once_per_generated_block(self):
        # Horizon expands a block_entity_part into an attachment for each member block.
        adapter = (ROOT / "horizon/native-dev/src/iris.rs").read_text()
        register = adapter.split("fn register(", 1)[1].split("fn record(", 1)[0]
        import re
        attachments = re.findall(r"\b(block_part|block_entity_part)\s*\([^;{}]*?,\s*Interface\s*[\(\{]", register)
        self.assertEqual(attachments, ["block_entity_part"])

    def test_original_progress_assets_and_host_adapter(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            src=p/"src"
            src.mkdir()
            for name in ("basic_interface","crystal_interface","advanced_crystal_interface"):
                write_json(p/f"data/sgjourney/horizon/block/{name}.json",{})
            write_json(p/"data/sgjourney/horizon/block/milky_way_ring.json",{"state_properties":{"stargate_part":{"values":["left2_above","left2_above5","right2_above","right2_above5"]}},"shapes":{"values":{}}})
            result=stage(ROOT,p)
            self.assertEqual((len(result["items"]),result["shieldCells"],result["bladeCount"]),(11,21,20))
            self.assertTrue((p/"assets/sgjourney/textures/block/iris/iron_iris/19.png").is_file())
            self.assertEqual(set(result["gateFamilies"]),{"sgjourney:"+name+"_stargate" for name in ("milky_way","classic","andromeda","pegasus","universe")})
            self.assertEqual(set(result["comparatorModes"]), {"ring_segment","ring_rotation","chevrons_active","wormhole_active","iris"})
            comparator=(src/"interface_comparator_generated.rs").read_text()
            self.assertIn('"sgjourney:pegasus_stargate"=>Some(Family::Stop(48))', comparator)
            self.assertIn('"sgjourney:universe_stargate"=>Some(Family::Universe(108))', comparator)
            source=(src/"iris_generated.rs").read_text()
            self.assertIn('("above3",0,3,56)',source)
            self.assertIn('1..=7=>CLOSING_REDSTONE',source)
            self.assertIn('"wormhole_active"=>"iris"',source)
            rustc=shutil.which("rustc")
            if rustc:
                (src/"rules.rs").write_text("""
mod iris_generated;
use iris_generated::*;
#[test] fn every_generated_interface_has_one_registration_target() {
    let mut seen = std::collections::BTreeSet::new();
    for &(id, _) in INTERFACES {
        assert!(seen.insert(id), "duplicate iris registration for {id}");
    }
    for id in ["basic_interface", "crystal_interface", "advanced_crystal_interface"] {
        assert!(seen.contains(format!("sgjourney:{id}").as_str()));
    }
}
#[test] fn redstone_edges_and_reversal() {
    let mut position=MAX;
    for _ in 0..MAX {position+=MOTIONS[signal(8) as usize];}
    assert_eq!(position,0);
    for _ in 0..MAX {position+=MOTIONS[signal(1) as usize];}
    assert_eq!(position,MAX);
    for level in 0..=15 {
        assert_eq!(MOTIONS[signal(level) as usize],if level==0{0}else if level<=7{1}else{-1});
    }
    for pair in STAGES.windows(2){assert!(pair[0].1<pair[1].1);}
    assert!(IRIS_FAMILIES.iter().any(|p|p.0=="sgjourney:classic_stargate" && p.3));
    assert!(IRIS_FAMILIES.iter().all(|p|p.0!="sgjourney:tollan_stargate"));
    assert_eq!(CORNERS.len(),4);
    for &(plain,covered,_,_) in CORNERS{assert_ne!(plain,covered);}
}
""")
                exe=p/("iris-rules.exe" if __import__("os").name=="nt" else "iris-rules")
                subprocess.run([rustc,"--edition=2021","--test","-Awarnings",src/"rules.rs","-o",exe],check=True,capture_output=True,cwd=p,timeout=30)
                subprocess.run([exe],check=True,capture_output=True,cwd=p,timeout=10)
            # The connected adapter and its energy, menu and gate dependencies are type-checked
            # together by check-native-metadata.py against the full generated package.
