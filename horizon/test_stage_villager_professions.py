import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from stage_villager_professions import stage
from test_stage_engraving import ROOT,H,COMPILER,SDK

class VillagerProfessions(unittest.TestCase):
    def test_map_uses_java_offsets_formulas_and_action_bar_styles(self):
        from stage_treasure_maps import search_center,failure_messages
        from stage_generation_config import load_generation_settings
        from stage_mesh import source
        java=ROOT/"src/main/java/net/povstalec/sgjourney/common"
        item=source(java/"items/SchrodingersMapItem.java")
        with tempfile.TemporaryDirectory() as folder:
            config=Path(folder)/"sgjourney-common.toml"
            config.write_text("[server]\nstargate_generation_center_x_chunk_offset = -3\nstargate_generation_center_z_chunk_offset = 4\n")
            settings=load_generation_settings(java,config)
            self.assertEqual(search_center(item,settings),[-48,64])
            self.assertEqual(search_center(item.replace("int xOffset = 16 *", "int xOffset = 4 *"),settings),[-12,64])
            out=Path(folder)/"staged"
            stage(ROOT,out,config)
            generated=(out/"src/treasure_maps_generated.rs").read_text()
            self.assertIn("CENTER: [i32;2] = [-48, 64]",generated)
            key,color=failure_messages(item)["WRONG_DIMENSION"]
            self.assertEqual(color,"dark_red")
            self.assertEqual(failure_messages(item.replace("ChatFormatting.DARK_RED","ChatFormatting.BLUE"))["WRONG_DIMENSION"],(key,"blue"))
            for path in (ROOT/"src/main/resources/assets/sgjourney/lang").glob("*.json"):
                original=json.loads(path.read_text(encoding="utf-8"))
                relevant={k:original[k] for k in (key,"filled_map.sgjourney.chappa_ai","filled_map.sgjourney.archeologist") if k in original}
                if relevant:
                    loaded=json.loads((out/"assets/sgjourney/lang"/path.name).read_text(encoding="utf-8"))
                    self.assertEqual({k:loaded[k] for k in relevant},relevant)
    def test_workstation_tiers_and_trade_economy(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)
            result=stage(ROOT,target)
            self.assertEqual(result["registered_poi"],["sgjourney:archeologist_poi"])
            self.assertEqual(result["ordinary_offers"],12)
            self.assertEqual(result["map_offers"], 3)
            self.assertFalse(result["deferred_map_offers"])
            data=target/"data/sgjourney"
            read=lambda p:json.loads(p.read_text())
            for level,count in [(1,3),(2,3),(3,3),(4,4),(5,1)]:
                trade_set=read(data/f"trade_set/archeologist/level_{level}.json")
                tag=trade_set["trades"].removeprefix("#sgjourney:")
                self.assertEqual(trade_set["amount"],2)
                choices=read(data/f"tags/villager_trade/{tag}.json")["values"]
                self.assertEqual(len(choices),count)
                for offer in choices:
                    self.assertTrue((data/f"villager_trade/{offer.split(':')[1]}.json").exists())
            self.assertEqual(read(data/"villager_trade/archeologist/1/paper_emerald.json"),
                             {"wants":{"id":"minecraft:paper","count":20},"gives":{"id":"minecraft:emerald","count":1},
                              "max_uses":4,"xp":12,"reputation_discount":0.09})
            self.assertTrue((target/"assets/sgjourney/textures/entity/villager/profession/archeologist.png").is_file())
            expected = [("archeologist",1,8,2,True),("archeologist",5,8,1,False),("cartographer",2,13,3,True)]
            for profession,tier,price,uses,skip in expected:
                tag = "on_archeologist_maps" if skip else "stargate_map"
                offer = read(data/f"villager_trade/{profession}/{tier}/{tag}.json")
                self.assertEqual((offer["wants"]["count"],offer["max_uses"],offer["xp"]),(price,uses,80))
                self.assertEqual(offer["additional_wants"], {"id":"minecraft:compass"})
                self.assertEqual(offer["gives"]["id"], "sgjourney:schrodingers_map")
                self.assertEqual(offer["given_item_modifier"], [{"type":"sgjourney:bind_map_dimension"}])
                self.assertEqual(offer["gives"]["components"]["sgjourney:skip_loaded_chunks"],skip)
                loot=read(data/f"loot_table/maps/{tag}_red_x_{int(skip)}.json")
                fn, = loot["pools"][0]["entries"][0]["modifier"]
                self.assertEqual(fn, {"type":"minecraft:exploration_map", "destination":"#sgjourney:"+tag,
                     "zoom":2, "decoration":"minecraft:red_x", "search_radius":150, "skip_existing_chunks":skip})
            self.assertEqual(read(target/"data/minecraft/tags/villager_trade/cartographer/level_2.json"),
                    {"values":["sgjourney:cartographer/2/on_archeologist_maps"]})
            self.assertFalse((target/"data/minecraft/trade_set/cartographer/level_2.json").exists())
            self.assertEqual(read(data/"horizon/item/schrodingers_map.json")["template"], "minecraft:map")
            if not(SDK and COMPILER.is_file()):return
            path=target/"src/villager_professions.rs"
            shutil.copy(H/"native-dev/src/villager_professions.rs",path)
            args=[COMPILER,"--edition=2024","--crate-type=lib","--emit=metadata","-Awarnings","--out-dir",target]
            for d in [SDK/"api/deps",SDK/"api/host",SDK/"runtime/deps"]:args+=["-L","dependency="+str(d)]
            args+=["--extern",f"mod_api={SDK/'runtime/deps/mod_api.dll'}",path]
            r=subprocess.run(args,capture_output=True,text=True,timeout=30,cwd=target)
            self.assertEqual(r.returncode,0,r.stderr)
            map_path=target/'src/treasure_maps.rs'
            shutil.copy(H/'native-dev/src/treasure_maps.rs',map_path)
            r=subprocess.run([*args[:-1],map_path],capture_output=True,text=True,timeout=30,cwd=target)
            self.assertEqual(r.returncode,0,r.stderr)

