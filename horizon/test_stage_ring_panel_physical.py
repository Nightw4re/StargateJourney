"""Exercise source-driven ring panel support, harvest and native callbacks without a game."""
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
import os

from stage_ring_panel_physical import generate, rules
from stage_mesh import source
from test_stage_engraving import ROOT,H,SDK,COMPILER


class PanelPhysical(unittest.TestCase):
    java=ROOT/"src/main/java/net/povstalec/sgjourney"
    assets=ROOT/"src/main/resources/assets/sgjourney"

    def test_upstream_policy_and_empty_loot_carrier(self):
        folder=self.java/"common/blocks/transporter_controller"
        controller=source(folder/"TransporterControllerBlock.java")
        panel=source(folder/"GoauldRingPanelBlock.java")
        registry=source(self.java/"common/init/BlockInit.java")
        self.assertEqual(rules(controller,panel.replace("getY() + 0.5D","getY() + 0.25D"),registry)[1], [0.5,0.25,0.5])
        for ctrl,block in ((controller.replace("direction.getOpposite()","direction"),panel),
                           (controller,panel.replace("!player.isCreative()","player.hasCorrectToolForDrops(state)"))):
            with self.assertRaises(ValueError): rules(ctrl,block,registry)
        with TemporaryDirectory() as tmp:
            path=Path(tmp);(path/"src").mkdir()
            block=path/"data/sgjourney/horizon/block/goauld_ring_panel.json"
            block.parent.mkdir(parents=True)
            block.write_text('{"template":"minecraft:white_glazed_terracotta","components":{"fixture":1}}')
            rule=generate(path,self.java,self.assets)
            self.assertEqual(json.loads(block.read_text())["components"],
                             {"minecraft:max_stack_size":1,"minecraft:rarity":"rare","fixture":1})
            self.assertEqual(rule["block"],"sgjourney:goauld_ring_panel")
            self.assertEqual(json.loads((path/"data/sgjourney/loot_table/blocks/goauld_ring_panel.json").read_text())["pools"],[])

    def test_looking_order_face_priority_and_native_bridge(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp);src=path/"src";src.mkdir()
            generate(path,self.java,self.assets)
            for name in ("ring_panel_facing.rs","ring_panel_physical.rs"):
                shutil.copy(H/"native-dev/src"/name,src/name)
            if shutil.which("rustc"):
                source_file=src/"directions.rs"
                source_file.write_text("""
include!("ring_panel_facing.rs");
#[test] fn horizontally_ranked_supported_faces() {
    let all=[true;4]; let floor=[0,1,0];
    for (yaw,expected) in [(0.,"north"),(90.,"east"),(-90.,"west"),(180.,"south")] {
        assert_eq!(select(yaw,floor,false,all),Some(expected));
    }
    assert_eq!(select(0.,[1,0,0],false,all),Some("east"));
    assert_eq!(select(0.,[1,0,0],true,all),Some("north"));
    assert_eq!(select(0.,[1,0,0],false,[true,false,false,false]),Some("north"));
    assert_eq!(select(0.,floor,true,[false;4]),None);
    for angle in -360..361 {
        let order=facing_order(angle as f32,floor,true);
        for i in 0..4 {
            let mut support=[false;4];support[i]=true;
            assert_eq!(select(angle as f32,floor,true,support),Some(FACES[i]));
            assert_eq!(order.iter().filter(|side|**side==i).count(),1);
        }
    }
}
""")
                binary=path/("faces.exe" if os.name=="nt" else "faces")
                subprocess.run(["rustc","--edition=2024","--test","-Awarnings",source_file,"-o",binary],
                               cwd=path,check=True,capture_output=True,timeout=45)
                subprocess.run([binary],cwd=path,check=True,capture_output=True,timeout=10)
            if not (SDK and COMPILER.is_file()):return
            entry=src/"lib.rs"
            entry.write_text("mod ring_panel_physical; mod milky_way{pub fn property<'a>(_: &'a str,_:&str)->Option<&'a str>{None}}")
            args=[COMPILER,"--edition=2024","--crate-type=lib","--emit=metadata","-Awarnings","--out-dir",path]
            for directory in [SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]:
                args.extend(["-L","dependency="+str(directory)])
            args.extend(["--extern",f"mod_api={SDK/'runtime/deps/mod_api.dll'}",entry])
            result=subprocess.run(args,capture_output=True,text=True,cwd=path,timeout=45)
            self.assertEqual(result.returncode,0,result.stderr)
