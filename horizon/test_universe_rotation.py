"""Isolated native buffer test on actual Universe tick code and Java-derived target and speeds."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_universe_dial as stage
from test_stage_engraving import SDK,COMPILER,H,ROOT
JAVA=ROOT/"src/main/java/net/povstalec/sgjourney"

class Rotation(unittest.TestCase):
    def test_options_follow_java_fields_even_when_keys_differ(self):
        self.assertEqual(stage.rotation_options(JAVA/"common"),(
            ("universe_fast_rotation",True),("universe_stargate_best_direction",True)))
        original=stage.source
        def rebased(path):
            return original(path).replace("universe_best_direction","new_field").replace(
                '"server.universe_stargate_best_direction", true','"server.world_spin", false')
        with patch.object(stage,"source",rebased):
            self.assertEqual(stage.rotation_options(JAVA/"common")[1],("world_spin",False))

    @unittest.skipUnless(SDK and COMPILER.is_file(), "pinned SDK unavailable")
    def test_session_speed_direction_start_and_signed_wrap(self):
        data=stage.motion_values(JAVA,{})
        _,maximum,reset,wait,count,start,stop,sign,fast,slow,target,_=data
        native=(H/"native-dev/src/universe_motion.rs").read_text()
        helpers=native[native.index("pub(crate) const BUFFER"):native.index("    fn draw_glyphs(")]
        code='''
use mod_api::{Compound,Tag};
mod dhd {pub mod gate_policy{
use std::sync::atomic::{AtomicBool,Ordering};
pub static FAST:AtomicBool=AtomicBool::new(true);
pub static BEST:AtomicBool=AtomicBool::new(true);
pub fn universe_fast_rotation()->bool{FAST.load(Ordering::Relaxed)}
pub fn universe_best_direction()->bool{BEST.load(Ordering::Relaxed)}
}}
struct DialAnimation;
impl DialAnimation{fn from_nbt(_:&Compound)->Option<Self>{None} fn started_at(&self)->i64{0} fn outgoing(&self)->bool{false}}
mod manual{pub(crate) fn has_manual(_:&mod_api::Compound)->bool{false}}
mod family{pub(crate) mod motion{
use crate::*;
struct UniverseMotion{speeds:[i32;2],maximum:i32,reset:i32,wait:i32,count:i32,start:i64,stop:i64,sign:i32,target:fn(i32)->i32}
HELPERS
}
fn target(symbol:i32)->i32{TARGET}
pub(crate) fn check(fast:bool){
    use crate::dhd::gate_policy::*;
    use std::sync::atomic::Ordering;
    FAST.store(fast,Ordering::Relaxed);
    let m=UniverseMotion{FIELDS,target};
    let step=if fast{FAST_STEP}else{SLOW_STEP};
    assert_eq!(m.step(),step);
    FAST.store(!fast,Ordering::Relaxed);
    assert_eq!(m.step(),if fast{SLOW_STEP}else{FAST_STEP});
    FAST.store(fast,Ordering::Relaxed);
    let mut b=Compound::from([(BUFFER.into(),Tag::IntArray(vec![1])),(WAIT.into(),Tag::Int(0))]);
    b.insert(ANGLE.into(),Tag::Int(6));
    // Pick an angle where shortest and alternating disagree for the first symbol.
    let t=target(1);
    let from=(t+15).rem_euclid(m.maximum);
    b.insert(ANGLE.into(),Tag::Int(from));
    BEST.store(true,Ordering::Relaxed);
    m.tick(&mut b,1,false,5);
    let angle=m.current(&b);
    assert!(angle<from);
    BEST.store(false,Ordering::Relaxed);
    m.tick(&mut b,2,false,5);
    assert!(m.current(&b)<angle); // mid-symbol settings changes cannot reverse it
    let mut other=Compound::from([(BUFFER.into(),Tag::IntArray(vec![1])),(WAIT.into(),Tag::Int(0)),(ANGLE.into(),Tag::Int(from))]);
    m.tick(&mut other,1,false,5);
    assert!(m.current(&other)>from);
    let mut render=Compound::new();
    m.rotate(&mut render,1,-3);
    assert_eq!(m.current(&render),321);
    assert_eq!(integer(&render,OLD),Some(325));
}
}}
fn main(){family::motion::check(std::env::args().nth(1).as_deref()==Some("fast"));}
'''.replace("HELPERS",helpers).replace("TARGET",target).replace("FIELDS",f"speeds:[{slow},{fast}],maximum:{maximum},reset:{reset},wait:{wait},count:{count},start:{start},stop:{stop},sign:{sign}").replace("FAST_STEP",str(fast)).replace("SLOW_STEP",str(slow))
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder);entry=p/"main.rs";entry.write_text(code);binary=p/"motion.exe"
            libs=[SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]
            cmd=[COMPILER,"--edition=2024","-Awarnings","-C","prefer-dynamic","-o",binary]
            for dep in libs:cmd+=["-L","dependency="+str(dep)]
            res=subprocess.run(cmd+["--extern","mod_api="+str(SDK/"runtime/deps/mod_api.dll"),entry],capture_output=True,text=True,timeout=45)
            self.assertEqual(res.returncode,0,res.stderr)
            env=dict(os.environ,PATH=os.pathsep.join([str(COMPILER.parent),*map(str,reversed(libs)),os.environ["PATH"]]))
            for flag in ("fast","slow"):
                res=subprocess.run([binary,flag],capture_output=True,text=True,env=env,timeout=10)
                self.assertEqual(res.returncode,0,res.stderr)
