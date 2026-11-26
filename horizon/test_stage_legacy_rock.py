"""Verify the Rima boulder feature against its source tag membership, including rebases."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from stage_assets import read_json
from stage_legacy_rock import legacy_rock_ground
from test_stage_worldgen import source, worldgen


class LegacyRock(unittest.TestCase):
    def test_rebased_tag_changes_compiled_footing_without_changing_the_rock(self):
        native = {"minecraft:forest_rock":{"type":"minecraft:block_blob","state":"minecraft:mossy_cobblestone",
                  "can_place_on":{"type":"minecraft:matching_block_tag","tag":"minecraft:forest_rock_can_place_on"}}}
        original = read_json(source/"worldgen/configured_feature/rock.json")
        self.assertIsNone(worldgen["migrate_feature"](original,native))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root/"mc.jar"
            with ZipFile(archive,"w") as z:
                z.writestr("version.json",json.dumps({"id":"test-1"}))
                for name, values in (("dirt",["dirt","#minecraft:muddy"]),("muddy",["mud"]),
                                     ("base_stone_overworld",["stone"])):
                    z.writestr("data/minecraft/tags/block/"+name+".json", json.dumps({"values":values}))
            tags=root/"pack"
            before=legacy_rock_ground(tags,archive,"test-1")
            self.assertEqual(before, ["minecraft:dirt","minecraft:mud","minecraft:stone"])
            overlay=tags/"minecraft/tags/block/muddy.json"
            overlay.parent.mkdir(parents=True)
            overlay.write_text('{"replace":true,"values":["sgjourney:changed"]}')
            after=legacy_rock_ground(tags,archive,"test-1")
            feature=worldgen["migrate_feature"](original,native,after)
            self.assertEqual(feature["type"],"minecraft:block_blob")
            self.assertEqual(feature["state"],original["config"]["state"]["Name"])
            self.assertEqual(feature["can_place_on"],{"type":"minecraft:matching_blocks",
                             "blocks":["minecraft:dirt","minecraft:stone","sgjourney:changed"]})
            with self.assertRaisesRegex(ValueError,"Expected Minecraft"):
                legacy_rock_ground(tags,archive,"another-version")
            overlay.write_text('{"values":["#minecraft:dirt"]}')
            with self.assertRaisesRegex(ValueError,"Cyclic"):
                legacy_rock_ground(tags,archive,"test-1")

    def test_real_source_release_keeps_fifteen_eligible_blocks_on_rima(self):
        version,_=worldgen["source_releases"](source.parents[4])
        gradle=Path(os.environ.get("GRADLE_USER_HOME", Path.home()/".gradle"))
        jar=Path(os.environ.get("SGJ_MINECRAFT_JAR",gradle/f"caches/neoformruntime/artifacts/minecraft_{version}_client.jar"))
        if not jar.is_file():
            self.skipTest("Original Minecraft resource archive unavailable")
        ground=legacy_rock_ground(source.parent,jar,version)
        with ZipFile(jar) as zip:
            tags=[json.loads(zip.read("data/minecraft/tags/block/"+tag+".json"))["values"]
                  for tag in ("dirt","base_stone_overworld")]
        self.assertEqual(set(ground),set(tags[0]) | set(tags[1]))
        if version=="1.21.1":
            self.assertEqual(len(ground),15)
            self.assertIn("minecraft:mycelium",ground)
            self.assertNotIn("minecraft:pale_moss_block",ground)
        biome=read_json(source/"worldgen/biome/rima_shattered_plains.json")
        self.assertIn("sgjourney:rock",[f for layer in biome["features"] for f in layer])
