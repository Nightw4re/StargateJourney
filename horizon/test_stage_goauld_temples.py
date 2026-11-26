import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_assets import read_json, write_json
from stage_cartouches import ring_fuel
from stage_gate_structures import identifier_path
from stage_goauld_temples import SET, generate, rigid_graph
import nbtlib

SOURCE = Path(__file__).resolve().parents[1] / "src/main/resources/data"


class GoauldTemples(unittest.TestCase):
    def test_source_templates_spawn_data_loot_and_registered_set(self):
        key = identifier_path(SET, "worldgen/structure_set", ".json")
        definition = read_json(SOURCE/key)
        pending = {identifier_path(e["structure"],"worldgen/structure",".json").as_posix(): "pending"
                   for e in definition["structures"]}
        pending[key.as_posix()] = "pending"
        report = {"deferred_structure_generation":pending, "deferred_biome_tags": {}}
        def palette(t, resources, id, mods):
            return {str(s["Name"]) for s in t["palette"]}
        with tempfile.TemporaryDirectory() as tmp, patch("stage_goauld_temples.supported_states",side_effect=palette):
            dest = Path(tmp)
            write_json(dest / "registries.json",{"minecraft:block_entity_type":{"entries":{"minecraft:mob_spawner":{}}},
                                                "minecraft:entity_type":{"entries":{"minecraft:spider":{},"minecraft:husk":{}}}})
            rust = generate(SOURCE,dest,dest,SOURCE,report)
            name = "sgjourney:goauld_temple/jungle_pyramid/jungle_pyramid"
            meta = report["goauld_temples"][name]
            self.assertEqual(meta["size"],[47,21,47])
            self.assertEqual(meta["chests"],6)
            self.assertEqual(meta["chest_loot"],["sgjourney:chests/jungle_pyramid_loot_room"])
            self.assertGreater(rust.count('"LootTable".into()'),12)
            self.assertIn('sgjourney:goauld_ring_panel',rust)
            self.assertIn('sgjourney:goauld_transport_rings',rust)
            ziggurat = "sgjourney:goauld_temple/badlands_ziggurat/badlands_ziggurat"
            z = report["goauld_temples"][ziggurat]
            self.assertEqual(z["templates"],[ziggurat, ziggurat+"_entrance"])
            self.assertEqual(z["chest_loot"],["sgjourney:chests/badlands_ziggurat_loot_room"])
            self.assertIn('pos:[21, 10, 0], front:[0, 0, -1]',rust)
            self.assertIn('pos:[21, 10, 18], front:[0, 0, 1]',rust)
            self.assertIn('pool:&[1]',rust)
            abandoned = "sgjourney:goauld_temple/desert_pyramid/abandoned/desert_pyramid_abandoned"
            details = report["goauld_temples"][abandoned]
            self.assertEqual(details["spawner_mobs"],["minecraft:husk","minecraft:spider"])
            self.assertEqual(len(details["templates"]), 6)
            challenge_pool = details["pool_weights"][abandoned+"_corridor_end_pool"]
            self.assertEqual(challenge_pool, [abandoned+"_challenge_room_husk", abandoned+"_challenge_room_spider"])
            self.assertIn('"RequiredPlayerRange".into(), Tag::Short(16)',rust)
            self.assertEqual(read_json(dest/key)["structures"], definition["structures"])
            self.assertFalse(pending)
            occupied = "sgjourney:goauld_temple/desert_pyramid/desert_pyramid"
            source = read_json(SOURCE / identifier_path(occupied, "worldgen/structure", ".json"))
            staged = read_json(dest / identifier_path(occupied, "worldgen/structure", ".json"))
            self.assertEqual(staged["spawn_overrides"]["creature"], {"bounding_box":"piece", "spawns":[]})
            deferred, = report["deferred_structure_spawns"][occupied]
            self.assertEqual({k: deferred[k] for k in ("type","weight","minCount","maxCount")},
                             source["spawn_overrides"]["creature"]["spawns"][0])
            self.assertGreater(len(report["goauld_temples"][occupied]["templates"]),1)
            self.assertIn('"sgjourney:sandstone_switch"',rust)

    def test_house_roots_saved_inventories_and_source_spawn_bounds(self):
        house = "sgjourney:jaffa_house"
        definition = read_json(SOURCE / identifier_path(house, "worldgen/structure", ".json"))
        pool = read_json(SOURCE / identifier_path(definition["start_pool"], "worldgen/template_pool", ".json"))
        roots = [entry["element"]["location"] for entry in pool["elements"] for _ in range(entry["weight"])]
        entities, items = {}, {}
        for name in roots:
            for block in nbtlib.load(SOURCE / identifier_path(name, "structure", ".nbt"))["blocks"]:
                entity = block.get("nbt", {})
                if entity and entity["id"] != "minecraft:bed":
                    entities[str(entity["id"])] = {}
                for stack in entity.get("Items", []):
                    items[str(stack["id"])] = {}
        report = {"deferred_biome_tags":{}, "deferred_structure_generation":{
            identifier_path(house, category, ".json").as_posix(): "pending"
            for category in ("worldgen/structure", "worldgen/structure_set")}}
        with tempfile.TemporaryDirectory() as tmp, patch("stage_goauld_temples.supported_states",
                side_effect=lambda t,*args: {str(s["Name"]) for s in t["palette"]}):
            dest = Path(tmp)
            write_json(dest/"registries.json", {"minecraft:block_entity_type":{"entries":entities},
                "minecraft:item":{"entries":items}, "minecraft:entity_type":{"entries":{}}})
            rust = generate(SOURCE, dest, dest, SOURCE, report, set_id=house)
            self.assertEqual(report["jaffa_houses"][house]["pool_weights"][house], roots)
            self.assertEqual(report["jaffa_houses"][house]["source_connector_count"], 0)
            self.assertNotIn("terrain_difference", report["jaffa_houses"][house])
            self.assertIn("roots: &[0, 1, 2]", rust)
            self.assertIn('"count".into(), Tag::Int(2)', rust)
            self.assertIn('"front_text".into()', rust)
            self.assertNotIn('"Count".into()', rust)
            self.assertNotIn('"minecraft:bed".into()', rust)
            self.assertEqual(report["deferred_structure_spawns"][house][0]["maxCount"], 5)
            result = read_json(dest / identifier_path(house, "worldgen/structure_set", ".json"))
            self.assertEqual(result, read_json(SOURCE / identifier_path(house, "worldgen/structure_set", ".json")))
            self.assertFalse(report["deferred_structure_generation"])

    def test_junction_diagnostic_follows_joinable_original_nbt_and_adjustment(self):
        house = "sgjourney:jaffa_house"
        definition = read_json(SOURCE/identifier_path(house,"worldgen/structure",".json"))
        pool = definition["start_pool"]
        first = read_json(SOURCE/identifier_path(pool,"worldgen/template_pool",".json"))["elements"][0]["element"]["location"]
        template_path = SOURCE/identifier_path(first,"structure",".nbt")
        original_load = nbtlib.load
        def injected(path):
            raw = original_load(path)
            if path == template_path:
                marker = next(b for b in raw["blocks"] if int(b["pos"][0]) == 0 and "nbt" not in b)
                marker["state"] = nbtlib.Int(len(raw["palette"]))
                raw["palette"].append(nbtlib.Compound({"Name":nbtlib.String("minecraft:jigsaw"),
                    "Properties":nbtlib.Compound({"orientation":nbtlib.String("west_up")})}))
                marker["nbt"] = nbtlib.Compound({k:nbtlib.String(v) for k,v in
                    {"joint":"rollable","name":"test:join","target":target,"pool":pool,"final_state":"minecraft:air"}.items()})
            return raw
        with tempfile.TemporaryDirectory() as tmp, patch.object(nbtlib,"load",side_effect=injected), patch(
                "stage_goauld_temples.supported_states",side_effect=lambda t,*args:{str(s["Name"]) for s in t["palette"]}), patch(
                "stage_goauld_temples.migrate_house_entity"):
            folder = Path(tmp)
            write_json(folder/"registries.json",{"minecraft:block_entity_type":{"entries":{}}})
            for target,adaptation,depth,expected in (("test:join","beard_thin",4,True),
                    ("test:absent","beard_thin",4,False),("test:join","none",4,False),("test:join","beard_thin",0,False)):
                _, details = rigid_graph(nbtlib,SOURCE,{**definition,"terrain_adaptation":adaptation,"size":depth},folder,SOURCE)
                self.assertEqual(details["source_connector_count"], 1)
                self.assertEqual("terrain_difference" in details, expected)

    def test_rotated_source_rooms_and_weighted_end_rooms(self):
        native = SOURCE.parents[3] / "horizon/native-dev/src"
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            write_json(dest / "registries.json", {"minecraft:block_entity_type":{"entries":{"minecraft:mob_spawner":{}}},
                                                  "minecraft:entity_type":{"entries":{"minecraft:spider":{},"minecraft:husk":{}}}})
            def geometry(template, name, height, blocks, terrain_matching=False):
                return f'Pedestal {{id:{json.dumps(name)},size:{list(map(int,template["size"]))},terrain_matching:{str(terrain_matching).lower()}}},'
            graphs = []
            with patch("stage_goauld_temples.render_pedestal",side_effect=geometry), patch("stage_goauld_temples.supported_states",return_value={}):
                for name in ["goauld_temple/badlands_ziggurat/badlands_ziggurat","goauld_temple/desert_pyramid/abandoned/desert_pyramid_abandoned",
                             "city/abydos_city"]:
                    path = identifier_path("sgjourney:"+name, "worldgen/structure", ".json")
                    graph,_ = rigid_graph(nbtlib,SOURCE,read_json(SOURCE/path),dest,SOURCE)
                    graphs.append(graph)
            harness = (Path(__file__).parent/"test_rigid_jigsaw.rs.in").read_text()
            harness = harness.replace("GEOMETRY",json.dumps((native/"structure_geometry.rs").as_posix()))
            harness = harness.replace("LAYOUT",json.dumps((native/"rigid_jigsaw.rs").as_posix()))
            test = dest / "layout.rs"
            test.write_text(harness.replace("ORIGINAL_GRAPHS",",\n".join(graphs)),encoding="utf-8")
            binary = dest/"rooms.exe"
            subprocess.run(["rustc","--edition=2021","--test","-Awarnings",test,"-o",binary],check=True)
            subprocess.run([binary],check=True)

    def test_fuel_recipe_comes_from_java_item_setup(self):
        code = "\n".join(ring_fuel(SOURCE.parents[1]/"java/net/povstalec/sgjourney/common"))
        self.assertIn("RING_FUEL_DIVISOR: i32 = 3",code)
        self.assertIn('RING_FLUID: &str = "sgjourney:liquid_naquadah"',code)
        self.assertIn('"sgjourney:goauld_ring_panel"',code)
        self.assertIn('"sgjourney:ancient_transport_rings"',code)

