"""Exercise registration changes, remote selection, and the source chunk boundary."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_ring_remote as remote


MAIN = Path(__file__).resolve().parents[1] / "src/main"
JAVA = MAIN / "java/net/povstalec/sgjourney"
ASSETS = MAIN / "resources/assets/sgjourney"


class RingRemoteConversion(unittest.TestCase):
    def test_registered_crystals_and_java_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = remote.generate(JAVA, ASSETS, Path(tmp))
            self.assertEqual(report["item"], "sgjourney:goauld_ring_remote")
            self.assertEqual(set(report["holderLimits"]), {
                "sgjourney:memory_crystal", "sgjourney:materialization_crystal",
                "sgjourney:advanced_memory_crystal", "sgjourney:advanced_materialization_crystal",
            })
            self.assertEqual(report["searchBlocks"], 16)

    def test_original_remote_error_delivery_and_colors(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            remote.generate(JAVA,ASSETS,target)
            generated=(target/"src/ring_remote_generated.rs").read_text(encoding="utf-8")
            for key in ("NO_RINGS","BUSY","INVALID"):
                self.assertIn(f'pub const {key}_COLOR: &str="dark_red";',generated)
            read=remote.source
            def changed(path):
                text=read(path)
                return text.replace("player.displayClientMessage(feedback.getMessageComponent(), true);","return;") if path.name=="RingRemoteItem.java" else text
            with patch.object(remote,"source",changed), self.assertRaisesRegex(ValueError,"remote feedback"):
                remote.generate(JAVA,ASSETS,target)

    def test_rebased_range_and_unimplemented_new_mode(self):
        source = remote.source
        def patched(path):
            text = source(path)
            if path.name == "RingRemoteItem.java":
                return text.replace("player.blockPosition(), 16", "player.blockPosition(), 32")
            return text
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(remote, "source", patched):
                self.assertEqual(remote.generate(JAVA, ASSETS, Path(tmp))["searchBlocks"], 32)
            def changed(path):
                return source(path).replace("default -> nearestTransport", "case MATERIALIZATION -> warp(); default -> nearestTransport")
            with patch.object(remote, "source", changed), self.assertRaisesRegex(ValueError, "remote destination modes"):
                remote.generate(JAVA, ASSETS, Path(tmp))

    @unittest.skipUnless(shutil.which("rustc"), "Standalone Rust compiler required")
    def test_generated_selection_and_chunk_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = remote.generate(JAVA, ASSETS, root)
            output = root / report["generatedModule"]
            with output.open("a", encoding="utf-8") as generated:
                generated.write("""
#[test]
fn selection_and_swaps() {
    assert_eq!(next(0, 0), None);
    assert_eq!(next(0, 2), Some(1));
    assert_eq!(next(1, 2), Some(0));
    assert!(reset(4, 3));
    assert!(!reset(2, 3));
    assert_eq!(limit("sgjourney:memory_crystal"), 16);
    assert_eq!(limit("sgjourney:communication_crystal"), 0);
}
#[test]
fn actual_dispatch() {
    assert_eq!(use_mode(false,None),UseMode::Nearest);
    assert_eq!(use_mode(false,Some("sgjourney:advanced_memory_crystal")),UseMode::Memory);
    assert_eq!(use_mode(false,Some("sgjourney:materialization_crystal")),UseMode::Nearest);
    assert_eq!(use_mode(true,Some("sgjourney:memory_crystal")),UseMode::Select);
}
#[test]
fn java_chunk_search() {
    assert_eq!(source_chunks(-1), -2..=0);
    assert_eq!(source_chunks(15), -1..=1);
    assert_eq!(source_chunks(16), 0..=2);
}
""")
            executable = root / ("remote.exe" if os.name == "nt" else "remote")
            subprocess.run(["rustc", "--edition=2021", "--test", str(output), "-o", str(executable)],
                           check=True, capture_output=True, timeout=60)
            subprocess.run([str(executable), "--test-threads=1"], check=True, capture_output=True, timeout=30)

