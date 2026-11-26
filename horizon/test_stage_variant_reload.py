import json
from pathlib import Path
import shutil
import tempfile
import unittest

from stage_gate_variants import catalog
from stage_variant_reload import stage


class VariantPacks(unittest.TestCase):
    def test_winning_resource_location_and_directory_follow_original_loader(self):
        from test_stage_engraving import ROOT
        java = ROOT / "src/main/java/net/povstalec/sgjourney"
        records = catalog(java)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            j = root / "java/net/povstalec/sgjourney"
            for relative in ("client/resourcepack/ResourcepackReloadListener.java",
                             "client/resourcepack/ResourcepackModel.java",
                             "client/models/block_entity/AbstractStargateModel.java",
                             "client/resourcepack/stargate_variant/ClientStargateVariant.java",
                             "client/resourcepack/stargate_variant/GenericStargateVariant.java",
                             "common/misc/ColorUtil.java", "common/misc/ColorCodec.java",
                             "common/sgjourney/PointOfOrigin.java", "common/sgjourney/Symbols.java",
                             "StargateJourney.java"):
                target = j / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(java/relative,target)
            loader = j/"client/resourcepack/ResourcepackReloadListener.java"
            loader.write_text(loader.read_text().replace('"stargate_variant"', '"changed_variant"'))
            model = j/"client/resourcepack/ResourcepackModel.java"
            model.write_text(model.read_text().replace("optionalFieldOf(GLOW, false)", "optionalFieldOf(GLOW, true)")
                .replace("encodedSymbols.orElse(this.engagedSymbols)", "encodedSymbols.orElse(this.idleSymbols)"))
            stock = next(iter(records.values()))
            path = root / "resources/assets/custom/sgjourney/changed_variant" / stock[2] / "sub/graphic.json"
            path.parent.mkdir(parents=True)
            value = json.loads(stock[3].read_text())
            value["symbols"]["permanent_symbols"] = "custom:test_symbols"
            path.write_text(json.dumps(value))
            pkg = root/"pack"
            (pkg/"src").mkdir(parents=True)
            stage(j,pkg,{"custom:variant":(stock[0],"custom:sub/graphic",stock[2],path)})
            self.assertEqual((pkg/"assets"/path.relative_to(root/"resources/assets")).read_bytes(),path.read_bytes())
            output = (pkg/"src/gate_variant_reload_generated.rs").read_text()
            self.assertIn('"sgjourney/changed_variant"',output)
            self.assertIn(f'"custom:{stock[2]}/sub/graphic"',output)
            self.assertIn("custom:test_symbols",output)
            self.assertIn("const DEFAULT_GLOW:bool=true;",output)
            self.assertIn('("encoded_symbols","idle_symbols")',output)


    def test_java_float_color_survives_build_and_keeps_integer_precedence(self):
        from stage_universe_glyphs import styles_and_defaults
        from test_stage_engraving import ROOT
        java = ROOT / "src/main/java/net/povstalec/sgjourney"
        symbols = {"idle_symbols": {"color": {"red": 1.0, "green": 0.5, "blue": 0.0, "alpha": 0.0}, "glow": True}}
        rows = styles_and_defaults(java, {"symbols":symbols}, "MilkyWay")
        self.assertEqual(rows[0].count("(16744192,true,false)"), 8)
        symbols["idle_symbols"]["color"].update(r=1,g=2,b=3)
        self.assertEqual(styles_and_defaults(java, {"symbols":symbols}, "MilkyWay")[0].count("(66051,true,true)"), 8)
        symbols["idle_symbols"]["color"]["a"] = 180
        with self.assertRaisesRegex(ValueError, "vertex alpha"):
            styles_and_defaults(java, {"symbols":symbols}, "MilkyWay")
