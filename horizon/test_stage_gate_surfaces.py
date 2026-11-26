import json
from pathlib import Path
import tempfile
import unittest

from stage_gate_defaults import stock
from stage_gate_variants import catalog
from stage_variant_reload import stage
from test_stage_engraving import ROOT


class LiveSurfaces(unittest.TestCase):
    def test_baseline_uses_current_java_default_and_both_complete_objects(self):
        java = ROOT / "src/main/java/net/povstalec/sgjourney"
        assets = ROOT / "src/main/resources/assets/sgjourney"
        expected = stock(java, assets, "MilkyWay")
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            (pkg/"src").mkdir()
            stage(java, pkg, catalog(java))
            lines=(pkg/"src/gate_variant_reload_generated.rs").read_text().splitlines()
            field_line=next(row for row in lines if row.startswith("const SURFACE_FIELDS:"))
            fields=json.loads(field_line.split("=",1)[1][:-1])
            self.assertEqual(fields,["wormhole","shiny_wormhole"])
            encoded=next(row for row in lines if row.startswith("const STOCK_SURFACE:"))
            self.assertEqual(json.loads(json.loads(encoded.split("=",1)[1][:-1])),
                             [expected[key] for key in fields])
