import json
import tempfile
import unittest
from pathlib import Path

from stage_living_entities import living_registrations, stage_goauld_mesh


class LivingEntities(unittest.TestCase):
    def test_original_living_hierarchy_and_structure_spawn_bindings(self):
        source = Path(__file__).resolve().parents[1] / "src/main"
        records = living_registrations(source/"java/net/povstalec/sgjourney", source/"resources/data")
        self.assertEqual(set(records), {"sgjourney:"+k for k in ("jaffa", "human", "goauld", "mastadge", "abydos_lizard")})
        goauld = records["sgjourney:goauld"]
        self.assertEqual(goauld["inheritance"], ["Goauld", "AgeableMob"])
        self.assertEqual(goauld["renderer"], "GoauldRenderer")
        self.assertEqual(goauld["dimensions"], [0.4,0.4])
        self.assertEqual(goauld["attributes"]["minecraft:max_health"],6)
        jaffa = records["sgjourney:jaffa"]
        self.assertEqual(jaffa["attribute_builder_base"],"AgeableMob")
        self.assertEqual(jaffa["attributes"]["minecraft:attack_damage"],2)
        self.assertEqual(jaffa["attributes"]["minecraft:max_health"],20)
        house, = jaffa["structure_spawns"]["sgjourney:jaffa_house"]
        self.assertEqual((house["weight"],house["minCount"],house["maxCount"],house["bounding_box"]), (1,1,5,"piece"))
        self.assertEqual(goauld["structure_spawns"],{})

    def test_segment_poses_skins_faces_and_uvs(self):
        main = Path(__file__).resolve().parents[1] / "src/main"
        java, assets = main/"java/net/povstalec/sgjourney", main/"resources/assets/sgjourney"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            result = stage_goauld_mesh(java, assets, root, {"renderer": "GoauldRenderer"})
            self.assertEqual(result["segment_poses"][:2],[[0,22,-3.5],[0,22,-0.5]])
            self.assertEqual(result["segment_poses"][-1],[0,23,13])
            self.assertEqual(set(result["animation_expressions"]),{"yRot","x"})
            for i in range(7):
                mesh = json.loads((root/f"models/entity/goauld/segment_{i}.json").read_bytes())["elements"][0]
                self.assertEqual(len(mesh["faces"]),6)
                self.assertEqual(result["deferred_texture_assets"], ["textures/entity/goauld/goauld_larva.png"])
                for age in result["textures"]:
                    wrapper=json.loads((root/f"models/entity/goauld/{age}_{i}.json").read_bytes())
                    skin = wrapper["textures"]["skin"].split(":")[1]
                    texture = Path("textures")/(skin+".png")
                    self.assertEqual((root/texture).read_bytes(), (assets/texture).read_bytes())
