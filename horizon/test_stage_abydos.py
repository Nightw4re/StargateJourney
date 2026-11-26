"""Exercise the real pyramid converter on the side-to-corner subtree."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

import nbtlib as nbt

from stage_abydos import ABYDOS, ABYDOS_SET, convert_abydos, identifier_path
from stage_assets import read_json, write_json


original = Path(__file__).resolve().parents[1] / "src/main/resources/data"


class PyramidConnectors(unittest.TestCase):
    def test_source_graph_terminal_piece_and_rebased_orientation(self):
        structure = identifier_path(ABYDOS, "worldgen/structure", ".json")
        structure_set = identifier_path(ABYDOS_SET, "worldgen/structure_set", ".json")
        with TemporaryDirectory() as directory:
            source, staged = (Path(directory) / d for d in ("source", "staged"))
            structure_def = read_json(original / structure)
            # Use the original side and its only child, preserving their boundary coordinates.
            structure_def["start_pool"] = ABYDOS + "/side_pool"
            write_json(source / structure, structure_def)
            write_json(source / structure_set, read_json(original / structure_set))
            templates = {}
            for member in ("side", "corner"):
                pool = identifier_path(ABYDOS + "/" + member + "_pool", "worldgen/template_pool", ".json")
                (source / pool).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original / pool, source / pool)
                name = read_json(original / pool)["elements"][0]["element"]["location"]
                path = identifier_path(name, "structure", ".nbt")
                templates[member] = name
                template = nbt.load(original / path)
                # Room blocks do not change connector discovery. Keep the original palette, size and connectors.
                template["blocks"] = nbt.List[nbt.Compound](b for b in template["blocks"]
                    if template["palette"][b["state"]]["Name"] == "minecraft:jigsaw")
                (staged / path).parent.mkdir(parents=True, exist_ok=True)
                template.save(staged / path)

            def convert():
                report = {"deferred_structure_generation": {structure.as_posix(): "", structure_set.as_posix(): ""},
                          "automatic_gate_structures": [], "converted_gate_templates": {templates["side"]: {}}}
                rust = convert_abydos(source, staged, report)
                self.assertEqual([templates["side"], templates["corner"]], report["abydos_pyramid"]["templates"])
                return rust

            rust = convert()
            self.assertIn("turns: 3,", rust)
            self.assertIn('pos: [30, 30, 30], front: [0, 0, 1], name: "minecraft:empty", '
                          'target: "sgjourney:abydos_pyramid_corner", pool: &[1]', rust)
            terminal = ('pos: [30, 30, 30], front: [1, 0, 0], name: "sgjourney:abydos_pyramid_corner", '
                        'target: "minecraft:empty", pool: &[]')
            self.assertIn(terminal, rust)
            self.assertNotIn('"minecraft:jigsaw"', rust)
            structure_def["rotation"] = "clockwise_90"
            write_json(source / structure, structure_def)
            corner_path = staged / identifier_path(templates["corner"], "structure", ".nbt")
            corner = nbt.load(corner_path)
            block, = corner["blocks"]
            state = corner["palette"][block["state"]]
            state["Properties"]["orientation"] = nbt.String("south_up")
            corner.save()
            rust = convert()
            self.assertIn("turns: 1,", rust)
            self.assertIn(terminal.replace("front: [1, 0, 0]", "front: [0, 0, 1]"), rust)
            block["nbt"]["joint"] = nbt.String("aligned")
            corner.save()
            with self.assertRaisesRegex(ValueError, "different jigsaw attachment rules"):
                convert()
