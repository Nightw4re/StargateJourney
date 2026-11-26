"""The same Java registries and original indexed pixels feed all client renderers."""
import json
from pathlib import Path
import re
import tempfile
import unittest

from stage_symbols_pack import stage
from test_stage_engraving import ROOT


class SymbolPacks(unittest.TestCase):
    def test_all_original_registry_files_and_indexed_texture_donors(self):
        assets = ROOT / "src/main/resources/assets"
        java = ROOT / "src/main/java/net/povstalec/sgjourney"
        data = assets.parent / "data/sgjourney/sgjourney/symbols"
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            stage(java,assets,target)
            code=(target/"src/symbols_pack_generated.rs").read_text()
            rows={}
            for path in data.rglob("*.json"):
                server = "sgjourney:" + path.relative_to(data).with_suffix("").as_posix()
                client = json.loads(path.read_bytes())["client_symbols"]
                ns,name = client.split(":")
                record = json.loads((assets/ns/"sgjourney/symbols"/(name+".json")).read_bytes())
                common = record["textures"]
                if shared:=record.get("symbol_set"):
                    ns,name=shared.split(":")
                    common = json.loads((assets/ns/"sgjourney/symbol_set"/(name+".json")).read_bytes())["textures"]
                rows[server] = (record["textures"],common)
            # Every raw sprite is routed to exactly that position in a baked source list.
            actual={}
            for raw,server,number,unique in re.findall(r'"([^"]+)"=>\("([^"]+)",(\d+),(true|false)\)',code):
                self.assertEqual(raw,rows[server][unique=="false"][int(number)-1])
                actual[raw]=server
            self.assertEqual(set(actual),{raw for a,b in rows.values() for refs in (a,b) for raw in refs})
            for directory in ("symbols","symbol_set"):
                for f in (assets/"sgjourney/sgjourney"/directory).rglob("*.json"):
                    self.assertEqual(f.read_bytes(),(target/"assets"/f.relative_to(assets)).read_bytes())
