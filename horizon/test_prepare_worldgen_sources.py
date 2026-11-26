import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import prepare_worldgen_sources as sources
from test_stage_worldgen import worldgen
from stage_legacy_rock import legacy_rock_ground


def archive(entries):
    buf = io.BytesIO()
    with ZipFile(buf,"w") as jar:
        for name,value in entries.items():
            jar.writestr(name,value if isinstance(value,str) else json.dumps(value))
    return buf.getvalue()


class WorldgenSources(unittest.TestCase):
    def test_clean_checkout_selects_exact_release_and_reuses_verified_archives_offline(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"gradle.properties").write_text("minecraft_version=mc-test\nneo_version=neo-test\n")
            mc,neo=sources.versions(root)
            names=sources.filenames(mc,neo)
            blobs={names[0]:archive({"version.json":{"id":mc},"data/minecraft/tags/block/dirt.json":{"values":["dirt"]},
                                     "data/minecraft/tags/block/base_stone_overworld.json":{"values":["stone"]}}),
                   names[1]:archive({"META-INF/neoforge.mods.toml":'version = "neo-test"',
                                     "data/c/tags/worldgen/biome/is_hot.json":{"values":["minecraft:desert"]}})}
            lock={k:{"url":k,"sha256":hashlib.sha256(v).hexdigest()} for k,v in blobs.items()}
            opens=[]
            def fetch(url,timeout):
                opens.append(url)
                return io.BytesIO(blobs[url])
            sources.prepare(root,fetch,lock)
            self.assertEqual(tuple(opens),names)
            paths=sources.discover(root,root/"empty_gradle_home",mc,neo)
            self.assertTrue(all(p.parent==root/"horizon/target/source-archives" for p in paths))
            self.assertEqual(legacy_rock_ground(root,paths[0],mc),["minecraft:dirt","minecraft:stone"])
            self.assertEqual(worldgen["read_neoforge_biome_tags"](paths[1],neo,["c:is_hot"]),
                             {"c:is_hot":{"values":["minecraft:desert"]}})
            sources.prepare(root,lambda *a,**kw:self.fail("A warm cache must work offline"),lock)
            with patch.dict("os.environ",{"SGJ_MINECRAFT_JAR":str(paths[0])}):
                self.assertEqual(worldgen["source_archive"](None,"SGJ_MINECRAFT_JAR",None),paths[0])
            paths[0].write_bytes(b"old")
            with self.assertRaisesRegex(ValueError,"Checksum mismatch"):
                sources.prepare(root,lambda *a,**kw:io.BytesIO(b"corrupt download"),lock)
            self.assertEqual(paths[0].read_bytes(),b"old")
            self.assertEqual(set(p.name for p in paths[0].parent.iterdir()),set(names))
            (root/"gradle.properties").write_text("minecraft_version=new-release\nneo_version=neo-test\n")
            with self.assertRaisesRegex(ValueError,"new-release"):
                sources.prepare(root,fetch,lock)
