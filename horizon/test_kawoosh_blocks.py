"""Compare real Java destroyBlocks traces with the isolated pinned-SDK Rust block adapter."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_kawoosh_blocks as converter
from stage_mesh import methods
from test_stage_engraving import H,ROOT,SDK,COMPILER


class BlockPulse(unittest.TestCase):
    def test_real_source_guards_and_rebase(self):
        with TemporaryDirectory() as d:
            dest=Path(d)
            report=converter.stage(ROOT,dest)
            self.assertEqual((len(report["protected_column_roots"]),report["drops"],report["immunity_tag"]),
                             (12,False,"sgjourney:kawoosh_immune"))
            self.assertEqual(max(report["depth_by_tick"]),8)
            read=converter.source
            def changed(path):
                return read(path).replace("return 8 * Math.sin(", "return 5 * Math.sin(").replace("width = -1; width <= 1","width = -2; width <= 2")
            with patch.object(converter,"source",changed):
                updated=converter.stage(ROOT,dest)
            self.assertEqual(max(updated["depth_by_tick"]),5)
            self.assertEqual(updated["width"],[-2,2])

    @unittest.skipUnless(SDK and COMPILER.is_file(),"pinned SDK unavailable")
    def test_java_trace_all_orientations_and_ticks(self):
        jdk=shutil.which("java")
        if not jdk:
            self.skipTest("Java source-file launcher unavailable")
        common=ROOT/"src/main/java/net/povstalec/sgjourney/common"
        gate=converter.source(common/"block_entities/stargate/AbstractStargateEntity.java")
        # Preserve the actual Java loop, Math.round and gate check. The test
        # world labels fixed coordinates as protected, air, immune, or solid.
        destroy=next(methods(gate,"destroyBlocks","void"))
        pulse=next(methods(gate,"kawooshFunction","double"))
        with TemporaryDirectory() as d:
            p=Path(d)
            report=converter.stage(ROOT,p)
            oracle=p/"Pulse.java"
            oracle.write_text('''
class Pulse {
    static class StargateConnection {static final int KAWOOSH_DURATION=DURATION;}
    record Direction(int x,int y,int z) {}
    record BlockPos(int x,int y,int z) {
        BlockPos relative(Direction d,int n){return new BlockPos(x+d.x*n,y+d.y*n,z+d.z*n);}
        int kind(){return Math.floorMod(x+2*y+3*z,17);}
    }
    static class AbstractStargateBlock {}
    static class Blocks {static final Object AIR=new Object();}
    static class TagInit {static class Blocks {static final Object KAWOOSH_IMMUNE=new Object();}}
    record BlockState(BlockPos p){
        Object getBlock(){return p.kind()==3? new AbstractStargateBlock():null;}
        boolean is(Object v){return v==Blocks.AIR?p.kind()==6:p.kind()==4;}
    }
    static class Orientation{static Direction getCenterDirection(Direction up,int ignored){return up;}}
    class Level{
        BlockState getBlockState(BlockPos p){return new BlockState(p);}
        void destroyBlock(BlockPos p,boolean drops){if(drops)throw new AssertionError(); put(p.x);put(p.y);put(p.z);}
    }
    Level level=new Level(); Direction up; int trace=0;
    void put(int v){trace=31*trace+v;}
    Direction getDirection(){return up;} int getOrientation(){return 0;}
    BlockPos getCenterPos(){return new BlockPos(2,4,-7).relative(up,3);}
    static double kawooshFunction(int kawooshTime){PULSE}
    void destroyBlocks(double frontMultiplier,Direction axisDirection,Direction direction){DESTROY}
    public static void main(String[] args) {
        Pulse p=new Pulse();
        for(int[] v:new int[][]{FRAMES}) {
            Direction across=new Direction(v[0],v[1],v[2]);p.up=new Direction(v[3],v[4],v[5]);
            Direction front=new Direction(v[6],v[7],v[8]);
            for(int tick=0;tick<=StargateConnection.KAWOOSH_DURATION;tick++){
                p.trace=7;p.destroyBlocks(kawooshFunction(tick),across,front);
                System.out.println(p.trace);
            }
        }
    }
}'''.replace("=DURATION;","="+str(len(report["depth_by_tick"])-1)+";").replace("PULSE",pulse).replace("DESTROY",destroy)
                .replace("FRAMES",self.frames(common)[0]),encoding="utf8")
            # Source-file mode compiles only this small original-method fixture.
            expected=subprocess.run([jdk,oracle],capture_output=True,text=True,timeout=45)
            self.assertEqual(expected.returncode,0,expected.stderr)
            entry=p/"src/tests.rs"
            shutil.copyfile(H/"native-dev/src/kawoosh_living.rs",entry.with_name("kawoosh_living.rs"))
            shutil.copyfile(H/"native-dev/src/kawoosh_blocks.rs",entry.with_name("kawoosh_blocks.rs"))
            living=entry.with_name("kawoosh_living.rs")
            with living.open("a",encoding="utf8") as extra:
                extra.write("""
pub(super) fn verify() {
    for first in [Some(false),Some(true),None] {
        let mut trace=Vec::new();
        hit(|kind,amount| { assert_eq!(amount,f32::MAX); trace.push(kind.to_string()); first });
        assert_eq!(trace,["sgjourney:kawoosh","minecraft:generic_kill"]);
    }
    for kind in ["minecraft:armor_stand","minecraft:ender_dragon","thirdparty:mob"] {assert!(!standard_kill(kind));}
    for kind in ["minecraft:player","minecraft:zombie"] {assert!(standard_kill(kind));}
    for n in 0..FRONTS.len() {
        let sine=(std::f64::consts::PI*n as f64/40.).sin()*8.;
        assert!((FRONTS[n]-sine.min(7.)).abs()<1e-12);
    }
    assert_eq!(bounds([1.,2.,3.],[1,0,0],[0,1,0],[0,0,-1],7.),[[-1.25,-0.25,3.],[3.25,4.25,-4.]]);
    assert_eq!(bounds([1.,2.,3.],[0,0,1],[1,0,0],[0,1,0],0.),[[-1.25,2.,0.75],[3.25,2.,5.25]]);
}
""")
            entry.write_text('''
use mod_api::LevelRef;
type Pos=[i32;3];
#[derive(Clone,Copy)] struct Facing;
impl Facing {fn name(&self)->&str{"north"} fn up(&self)->[f64;3]{[0.,1.,0.]} fn forward(&self)->[f64;3]{[0.,0.,-1.]}}
mod dhd{pub mod gate_policy{pub fn kawoosh_blocks()->bool{true} pub fn kawoosh_living()->bool{true}}}
mod dial_animation{pub struct DialAnimation; impl DialAnimation{
pub fn from_nbt(_:&mod_api::Compound)->Option<Self>{None}
pub fn shows_kawoosh(&self)->bool{true}pub fn kawoosh_at(&self)->i64{0}}}
mod milky_way{pub(crate) fn portal_center(_:&dyn mod_api::ServerHost,_:mod_api::LevelRef,_:[i32;3],_:crate::Facing)->Option<[f64;3]>{None}
pub(crate) fn connected_facing(_:&dyn mod_api::ServerHost,_:mod_api::LevelRef,_:[i32;3])->Option<crate::Facing>{None}
pub mod iris{pub fn is_closed(_:&dyn mod_api::ServerHost,_:mod_api::LevelRef,_:[i32;3])->bool{false}}}
mod kawoosh{
include!("pulse_no_doc.rs");
struct Mock(i32);
fn kind(p:Pos)->i32{(p[0]+2*p[1]+3*p[2]).rem_euclid(17)}
impl World for Mock{
fn gate_at(&self,p:Pos)->Option<bool>{Some(kind(p)==3)}
fn destroy_unless_immune(&mut self,p:Pos){if !matches!(kind(p),4|6) {for n in p{self.0=self.0.wrapping_mul(31).wrapping_add(n)}}}
}
pub fn run(){
living::verify();
for (along_x,up,front) in [FRAMES] {
    for tick in 0..DEPTHS.len(){let mut w=Mock(7);sweep(&mut w,[2,4,-7],along_x,up,front,tick as i64);println!("{}",w.0);}
    for tick in [-1,DEPTHS.len() as i64]{let mut w=Mock(7);sweep(&mut w,[2,4,-7],along_x,up,front,tick);assert_eq!(w.0,7);}
}
}}
fn main(){kawoosh::run()}
'''.replace("FRAMES",self.frames(common)[1]),encoding="utf8")
            src=entry.with_name("kawoosh_blocks.rs").read_text(encoding="utf8")
            entry.with_name("pulse_no_doc.rs").write_text("\n".join(x for x in src.splitlines() if not x.startswith("//!")),encoding="utf8")
            libs=[SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]
            binary=p/"sweep.exe"
            cmd=[COMPILER,"--edition=2024","-Awarnings","-C","prefer-dynamic","-o",binary]
            for dep in libs:cmd+=["-L","dependency="+str(dep)]
            result=subprocess.run(cmd+["--extern","mod_api="+str(SDK/"runtime/deps/mod_api.dll"),entry],capture_output=True,text=True,timeout=90)
            self.assertEqual(result.returncode,0,result.stderr)
            env=dict(os.environ,PATH=os.pathsep.join([str(COMPILER.parent),*map(str,reversed(libs)),os.environ["PATH"]]))
            got=subprocess.run([binary],capture_output=True,text=True,env=env,timeout=20)
            self.assertEqual(got.returncode,0,got.stderr)
            self.assertEqual(got.stdout.splitlines(),expected.stdout.splitlines())

    @staticmethod
    def frames(common):
        from stage_gate_frames import axes
        java=[]; rust=[]
        for (direction,_),(_,up,front) in axes(common/"blockstates").items():
            along=direction in ("east","west")
            across=(0,0,1) if along else (1,0,0)
            java.append("{"+",".join(map(str,across+up+front))+"}")
            rust.append(f"({str(along).lower()},{list(up)},{list(front)})")
        return ",".join(java),",".join(rust)
