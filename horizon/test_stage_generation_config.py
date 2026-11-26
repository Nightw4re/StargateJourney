"""Verify that Java worldgen registrations determine the native generation settings."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_buried_gates import buried_bounds
from stage_gate_structures import obstructed_selection, placement_defaults
from stage_generation_config import load_generation_settings, stargate_axes


HORIZON = Path(__file__).resolve().parent
ROOT = HORIZON.parent
JAVA = ROOT / "src/main/java/net/povstalec/sgjourney/common"
DATA = ROOT / "src/main/resources/data"
SPEC = importlib.util.spec_from_file_location("generation_pipeline", HORIZON / "stage-worldgen.py")
pipeline = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pipeline)


class GenerationConfiguration(unittest.TestCase):
    def test_neoforge_toml_applies_to_surface_buried_and_pool_selection(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, clear=True):
            config = Path(folder) / "sgjourney-common.toml"
            config.write_text(
                "[server]\n"
                "stargate_generation_center_x_chunk_offset = -23\n"
                "stargate_generation_x_bound = 17\n"
                "buried_stargate_generation_x_bound = 9\n"
                "generate_obstructed_stargates = false\n"
                "common_stargate_generation = true\n",
                encoding="utf-8",
            )
            settings = load_generation_settings(JAVA, config)
            self.assertEqual(placement_defaults(DATA, settings), [[-23, 17], [0, 64]])
            self.assertEqual(buried_bounds(JAVA, settings), [[-23, 9], [0, 64]])
            self.assertEqual(obstructed_selection(JAVA, settings), (True, False))
            self.assertTrue(pipeline.configured_common_generation(JAVA, settings))
            with patch.dict(os.environ, {"SGJ_GENERATE_OBSTRUCTED_STARGATES": "true",
                                         "SGJ_COMMON_STARGATE_GENERATION": "false"}):
                self.assertEqual(obstructed_selection(JAVA, settings), (True, True))
                self.assertFalse(pipeline.configured_common_generation(JAVA, settings))

    def test_rebased_key_and_source_range_drive_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("world/UniqueStructurePlacement.java", "config/CommonGenerationConfig.java"):
                target = root / name
                target.parent.mkdir()
                text = (JAVA / name).read_text(encoding="utf-8-sig")
                target.write_text(text.replace(
                    '"server.stargate_generation_x_bound", 64, 0, 64',
                    '"server.rebased_gate_bound", 18, 0, 35',
                ), encoding="utf-8")
            self.assertEqual(stargate_axes(root, load_generation_settings(root)), [[0, 18], [0, 64]])
            config = root / "sgjourney-common.toml"
            config.write_text("[server]\nrebased_gate_bound = 35\n", encoding="utf-8")
            self.assertEqual(stargate_axes(root, load_generation_settings(root, config)), [[0, 35], [0, 64]])
            config.write_text("[server]\nrebased_gate_bound = 36\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"server.rebased_gate_bound must be an integer from 0 to 35"):
                load_generation_settings(root, config)
