import json
from pathlib import Path
import shutil
import tempfile
import unittest

from stage_origin_pack import stage
from test_stage_engraving import ROOT


class OriginPacks(unittest.TestCase):
    def test_server_and_client_names_and_existing_textures_stay_separate(self):
        resources=ROOT/"src/main/resources"
        java=ROOT/"src/main/java/net/povstalec/sgjourney"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            assets=root/"resources/assets"
            records=root/"resources/data/sgjourney/sgjourney/point_of_origin"
            records.mkdir(parents=True)
            (records/"source.json").write_text('{"client_point_of_origin":"elsewhere:nested/client"}')
            origin=assets/"elsewhere/sgjourney/point_of_origin/nested/client.json"
            origin.parent.mkdir(parents=True)
            origin.write_text('{"name":"pack.name","texture":"sgjourney:symbol/test"}')
            target=root/"result"
            stage(java,assets,target)
            self.assertEqual((target/"assets"/origin.relative_to(assets)).read_bytes(),origin.read_bytes())
            text=(target/"src/origin_pack_generated.rs").read_text()
            self.assertIn('("sgjourney:source","elsewhere:nested/client","sgjourney:symbol/test","pack.name")',text)

            # Client pack JSON can change independently from a server's configured ID.
            origin.write_text('{"name":"pack.changed","texture":"elsewhere:changed"}')
            stage(java,assets,target)
            self.assertIn('"elsewhere:changed","pack.changed"', (target/"src/origin_pack_generated.rs").read_text())

    def test_all_shipped_client_jsons_are_published_at_the_java_loader_path(self):
        java=ROOT/"src/main/java/net/povstalec/sgjourney"
        assets=ROOT/"src/main/resources/assets"
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)
            stage(java,assets,target)
            rows=(target/"src/origin_pack_generated.rs").read_text()
            for source in (assets/"sgjourney/sgjourney/point_of_origin").rglob("*.json"):
                self.assertEqual(source.read_bytes(),(target/"assets"/source.relative_to(assets)).read_bytes())
                self.assertIn(json.dumps(json.loads(source.read_bytes())["texture"]),rows)
