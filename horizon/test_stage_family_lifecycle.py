"""Exercise family placement and harvesting on an in-memory block grid without starting Horizon."""
import json
import runpy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_gate_break_policy import rules as gate_break_rules
from stage_gate_frames import native_frames
from stage_iris import shielded_corners
from stage_manual_dial import stage as write_manual_dial
from stage_gate_models import write_family_layout

HERE = Path(__file__).resolve().parent
JAVA = HERE.parent / "src/main/java/net/povstalec/sgjourney"
NATIVE = HERE / "native-dev/src"


def section(source, first, after):
    return source[source.index(first):source.index(after, source.index(first))]


class FamilyLifecycle(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_generated_families_assemble_rollback_retry_and_harvest(self):
        registrations = runpy.run_path(str(HERE / "stage-data.py"))["registrations"](
            JAVA / "common/init/BlockInit.java", r"=\s*(?:register\w+|BLOCKS\.register)")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "src"
            src.mkdir()
            self.assertEqual(len(write_family_layout(JAVA, root, registrations)), 5)
            write_manual_dial(JAVA, root)
            (src / "mining_rules.rs").write_text(gate_break_rules(JAVA / "common"))
            mw = runpy.run_path(str(HERE / "stage-milky-way.py"))["original_parts"](JAVA)
            (src / "mw_layout.rs").write_text("const PARTS:&[(&str,i32,i32)]=&[" +
                ",".join(f"({json.dumps(part)},{x},{y})" for part,x,y in mw) + "];")
            shutil.copy(HERE / "test_fixtures/gate_break.rs", src / "mining_host.rs")
            adapter = (NATIVE / "gate_break_protection.rs").read_text()
            (src / "gate_break_protection.rs").write_text(adapter.replace(
                "use mod_api::{Flow, ", "use crate::Flow;\nuse crate::mining_host::{"))
            ring = root / "data/sgjourney/horizon/block/milky_way_ring.json"
            ring.parent.mkdir(parents=True, exist_ok=True)
            corners = ("left2_above", "left2_above5", "right2_above", "right2_above5")
            ring.write_text(json.dumps({"state_properties": {"stargate_part": {"values": corners}},
                                        "shapes": {"values": {}}}))
            iris = (NATIVE / "iris.rs").read_text()
            (src / "corners.rs").write_text(shielded_corners(JAVA / "common", root) + "\n" +
                                            section(iris, "pub(super) fn unshielded(", "fn paint("))
            manual = (NATIVE / "manual_dial.rs").read_text()
            (src / "input.rs").write_text(
                section(manual, "struct Profile", "const MODE:") +
                section(manual, "struct Sample", "static ACTIVE:") +
                section(manual, "fn anchor(", "pub(crate) fn spinning(").replace(
                    "#[mod_api::horizon_part]", "") +
                section(manual, "enum Edge{", "}").rstrip() + "}")
            (src / "gate_frames_generated.rs").write_text(native_frames(JAVA))
            for path in ("gate_frame.rs", "gate_assembly.rs"):
                shutil.copy(NATIVE / path, src / path)
            family = (NATIVE / "gate_families.rs").read_text()
            shared = (NATIVE / "milky_way.rs").read_text()
            (src / "family.rs").write_text(
                section(family, "struct Family {", "pub(crate) fn clear()")
                + section(family, "fn plan(", "pub(super) fn part_offset(")
                + section(family, "pub(super) fn part_offset(", "pub(crate) fn footprint_chunks")
                + section(family, "pub(crate) fn changed(", "#[cfg(test)]"))
            (src / "shared.rs").write_text(
                section(shared, "pub(crate) fn property", "fn cells(")
                + section(shared, "fn base_flag(", "fn assemble(")
                + section(shared, "struct PlacementWorld", "#[derive(Default)]"))
            shutil.copy(HERE / "test_fixtures/family_lifecycle.rs", src / "main.rs")
            exe = root / "test.exe"
            subprocess.run(["rustc", "--edition=2024", "-Awarnings", str(src / "main.rs"),
                            "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)

