import json
from pathlib import Path
import runpy
import tempfile
import unittest


STAGE = runpy.run_path(str(Path(__file__).with_name("stage-data.py")))


class FinalBlockTags(unittest.TestCase):
    def test_optional_entity_ids_survive_staging_for_other_mods(self):
        stage = STAGE["read_tags"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, pack = root / "data", root / "out"
            rel = Path("sgjourney/tags/entity_type/wormhole_ignores.json")
            references = [{"id": "#optional:vehicles", "required": False}, "minecraft:item"]
            STAGE["write_json"](source / rel, {"values": references})
            registered = {"entity_type": {"minecraft:item"}, "entity_type_tags": set()}
            report = {"tags": 0, "skipped_tags": {}}
            stage(source, pack, registered, report, ("entity_type",))
            self.assertEqual(json.loads((pack / rel).read_text())["values"], references)

    def test_job_site_tag_waits_for_the_profession_generator(self):
        write = STAGE["write_json"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, pack, sdk = [root / name for name in ("source", "pack", "sdk")]
            write(sdk / "registries.json", {"minecraft:block": {"entries": {}}})
            rel = Path("data/minecraft/tags/point_of_interest_type/acquirable_job_site.json")
            original = {"values": ["sgjourney:archeologist_poi"]}
            write(source / rel, original)
            (pack / "data").mkdir(parents=True)
            report = {"tags": 0, "skipped_tags": {}}
            STAGE["finish_block_tags"](source, pack, sdk, report)
            self.assertFalse((pack / rel).exists())
            report["villager_professions"] = {"registered_poi": original["values"]}
            STAGE["finish_block_tags"](source, pack, sdk, report)
            self.assertEqual(json.loads((pack / rel).read_text())["values"], original["values"])
            self.assertEqual(report["tags"], 1)
            self.assertEqual(report["skipped_tags"], {})

    def test_required_runtime_registered_block_and_rerun(self):
        write = STAGE["write_json"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, pack, sdk = [root / name for name in ("source", "pack", "sdk")]
            write(sdk / "registries.json", {"minecraft:block": {"entries": {"minecraft:stone": {}}}})
            rel = Path("data/minecraft/tags/block/mineable/pickaxe.json")
            write(source / rel, {"values": ["minecraft:stone", "sgjourney:milky_way_ring"]})
            (pack / "data").mkdir(parents=True)
            report = {"tags": 25, "skipped_tags": {}}
            STAGE["finish_block_tags"](source, pack, sdk, report)
            self.assertFalse((pack / rel).exists())
            self.assertEqual(len(report["skipped_tags"]), 1)
            write(pack / "data/sgjourney/horizon/block/milky_way_ring.json", {"item": False})
            for _ in range(2):
                STAGE["finish_block_tags"](source, pack, sdk, report)
                self.assertEqual(report["tags"], 26)
                self.assertEqual(report["skipped_tags"], {})
                self.assertEqual(json.loads((pack / rel).read_text())["values"],
                                 ["minecraft:stone", "sgjourney:milky_way_ring"])

