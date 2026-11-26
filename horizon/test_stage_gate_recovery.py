"""The recovery item and isolated base are derived from Java without a native build."""
import ast
import re
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_assets import read_json, write_json
from stage_gate_recovery import generate

HERE = Path(__file__).resolve().parent
JAVA = HERE.parent / "src/main/java/net/povstalec/sgjourney"


class GateRecoveryConversion(unittest.TestCase):
    def test_one_base_drop_empty_companions_and_visible_original_recovery_faces(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            (stage / "src").mkdir()
            definition = stage / "data/sgjourney/horizon/block/milky_way_stargate.json"
            write_json(definition, {"template": "minecraft:stone", "properties": {"requires_tool": False}})
            converter = runpy.run_path(str(HERE / "stage-milky-way.py"))
            with patch("sys.argv", ["stage-milky-way.py", "--stage", str(stage)]):
                converter["main"]()
            loot = stage / "data/sgjourney/loot_table/blocks"
            self.assertEqual(read_json(loot / "milky_way_stargate.json")["pools"], [
                {"rolls": 1, "entries": [{"type": "minecraft:item", "name": "sgjourney:milky_way_stargate"}]},
            ])
            self.assertEqual(read_json(loot / "milky_way_ring.json")["pools"], [])
            self.assertFalse(read_json(definition)["properties"]["requires_tool"])
            mesh = (stage / "src/milky_way_generated.rs").read_text(encoding="utf-8")
            height = float(re.search(r"CENTER_Y: f32 = ([-.\d]+);", mesh)[1])
            whole, recovery = mesh.split("pub const RECOVERY_BASE_FACES: &[Face] = &[")
            faces = [line.strip() for line in recovery.split("];", 1)[0].splitlines() if line.strip()]
            self.assertTrue(faces, "the base needs some visible geometry when outside an assembled ring")
            for face in faces:
                self.assertIn(face, whole)
                sprite, points = re.search(r'\("([^"]+)", (\[\[.*\]\]),', face).groups()
                texture = stage / "assets/sgjourney/textures" / (sprite.split(":")[1] + ".png")
                self.assertTrue(texture.is_file())
                for x, y, z in ast.literal_eval(points):
                    self.assertTrue(-0.5 <= x <= 0.5 and 0 <= y + height <= 1 and -0.5 <= z <= 0.5)

    def test_java_item_serializer_changes_which_nbt_keys_are_carried(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "gate_recovery_generated.rs"
            keys = generate(JAVA, output)
            self.assertTrue({"9_chevron_address", "energy", "iris_inventory", "variant", "rotation"} <= set(keys))
            self.assertNotIn("connection_state", keys)
            files = ["api/stargate/Stargate.java", "common/blocks/stargate/AbstractStargateBlock.java",
                     "common/block_entities/ProtectedBlockEntity.java", "common/sgjourney/SymbolMap.java",
                     "common/sgjourney/info/IrisInfo.java", "common/sgjourney/info/AddressFilterInfo.java"]
            files += [f"common/block_entities/stargate/{name}StargateEntity.java"
                      for name in ("Abstract", "Iris", "Rotating", "MilkyWay")]
            for relative in files:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(JAVA / relative, path)
            abstract = root / "common/block_entities/stargate/AbstractStargateEntity.java"
            abstract.write_text(abstract.read_text(encoding="utf-8").replace('ENERGY = "energy"',
                                'ENERGY = "updated_energy"'), encoding="utf-8")
            changed = generate(root, output)
            self.assertIn("updated_energy", changed)
            self.assertNotIn("energy", changed)
