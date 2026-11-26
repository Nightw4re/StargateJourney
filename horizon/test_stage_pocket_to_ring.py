"""Check that both device converters can share a fresh package in build order."""
import hashlib
import runpy
import tempfile
import unittest
from pathlib import Path

from stage_assets import read_json
from stage_ring_panel import generate as generate_ring_panel

PROJECT = Path(__file__).resolve().parents[1]
JAVA = PROJECT / "src/main/java/net/povstalec/sgjourney"
ASSETS = PROJECT / "src/main/resources/assets/sgjourney"


class PocketToRingPackage(unittest.TestCase):
    def test_clean_regeneration_and_shared_translations(self):
        computer = runpy.run_path(str(PROJECT / "horizon/stage-crystal-computer.py"))["convert"]
        with tempfile.TemporaryDirectory() as folder:
            previous = None
            for index in range(2):
                pack = Path(folder) / str(index)
                (pack / "src").mkdir(parents=True)
                ring = generate_ring_panel(pack, JAVA, ASSETS)
                report = {}
                computer(PROJECT, pack, report)
                pocket = report["pocket_crystal_computer"]
                names = pocket["memory_ui"]["convertedScreens"]
                self.assertIn("PocketCrystalComputerSaveScreen", names)
                self.assertEqual(pocket["deferred_java_screens"], [])
                self.assertTrue((pack / pocket["memory"]["generatedModule"]).is_file())
                self.assertTrue((pack / "src/ring_memory_generated.rs").is_file())
                translations = read_json(pack / "assets/sgjourney/lang/en_us.json")
                self.assertIn(ring["memory_page"]["labels"]["INVALID_ID"], translations)
                self.assertTrue(set(pocket["memory_presentation"]["tooltipKeys"]) <= translations.keys())
                hashes = {p.relative_to(pack): hashlib.sha256(p.read_bytes()).digest()
                          for p in pack.rglob("*") if p.is_file()}
                if previous is not None:
                    self.assertEqual(hashes, previous)
                previous = hashes

