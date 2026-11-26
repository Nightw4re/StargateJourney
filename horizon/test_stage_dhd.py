import importlib.util
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from stage_dhd_crystals import stage_crystals

HERE = Path(__file__).resolve().parent
MAIN = HERE.parent / "src/main"
JAVA = MAIN / "java/net/povstalec/sgjourney"
ASSETS = MAIN / "resources/assets/sgjourney"
SPEC = importlib.util.spec_from_file_location("stage_dhd_ui", HERE / "stage-dhd-ui.py")
dhd = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dhd)


class DHDConversionTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.java = self.work / "java"
        self.stage = self.work / "stage"

    def copy_sources(self, *names):
        for name in names:
            target = self.java / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(JAVA / name, target)

    def edit(self, name, old, new):
        target = self.java / name
        text = target.read_text(encoding="utf-8-sig")
        self.assertEqual(text.count(old), 1)
        target.write_text(text.replace(old, new), encoding="utf-8")

    def test_original_panels_crystals_and_world_specific_glyph_pixels(self):
        report = dhd.generate(MAIN, self.stage)
        self.assertIn("call_forwarding", report["deferred_runtime"])
        module = (self.stage / "src/dhd_ui_generated.rs").read_text()
        drawer = (self.stage / "src/dhd_crystals_generated.rs").read_text()
        forwarding = (self.stage / "src/call_forwarding_generated.rs").read_text()
        self.assertIn('DRAWER_ITEM: &str = "sgjourney:call_forwarding_device"', forwarding)
        output = self.stage / "assets/sgjourney"
        for _, key, _ in dhd.THEMES:
            self.assertIn(f'block: "sgjourney:{key}_dhd"', module)
            self.assertIn(f'"sgjourney:{key}_dhd"', drawer)
        self.assertIn("DEFAULT_REGIONS: [Button; 39]", module)
        self.assertIn("ANDROMEDA_REGIONS: [Button; 42]", module)
        menu = self.stage / "data/sgjourney/horizon/menu/dhd_crystals.json"
        self.assertEqual(json.loads(menu.read_text())["slots"], 11)
        # Test a mod-owned world and two compatibility registries that use
        # the same local path. Each source origin must reach its own atlas.
        for dimension in ("minecraft:overworld", "sgjourney:abydos", "ad_astra:venus", "stellaris:venus", "rftools:rftoolsdim"):
            namespace, name = dimension.split(":")
            row = re.search(r'GlyphSet \{ dimension: "' + re.escape(dimension) + r'", ([^\n]+)', module)
            self.assertIsNotNone(row, dimension)
            location = MAIN / f"resources/data/{namespace}/sgjourney/space_location/{name}.json"
            origin_id = json.loads(location.read_text())["point_of_origin"]
            self.assertIn(f'origin: "{origin_id}"', row[1], dimension)
            atlas_id = re.search(r'atlas: "sgjourney:([^"]+)"', row[1])
            self.assertIsNotNone(atlas_id, dimension)
            origin = origin_id.split(":")[1]
            definition = json.loads((ASSETS / f"sgjourney/point_of_origin/{origin}.json").read_text())
            texture = definition["texture"].split(":")[1]
            with Image.open(ASSETS / f"textures/{texture}.png") as original, Image.open(output / f"textures/{atlas_id[1]}.png") as atlas:
                glyph = atlas.crop((1, 1, original.width + 1, original.height + 1))
                self.assertEqual(glyph.tobytes(), original.convert("RGBA").tobytes(), dimension)

        for family in ("abydos","chulak"):
            base=output/"textures/gui/dhd/horizon_glyphs_sgjourney"
            with Image.open(base/(family+".png")) as unique, Image.open(base/(family+"_shared.png")) as shared:
                self.assertNotEqual(unique.tobytes(),shared.tobytes())
                origin=json.loads((ASSETS/f"sgjourney/point_of_origin/{family}.json").read_text())["texture"].split(":")[1]
                with Image.open(ASSETS/f"textures/{origin}.png") as original:
                    for atlas in [unique,shared]:
                        self.assertEqual(atlas.crop((1,1,1+original.width,1+original.height)).tobytes(),original.convert("RGBA").tobytes())

    def test_crystal_effects_limits_and_slot_changes_from_java(self):
        menu = "common/menu/dhd/DHDCrystalMenu.java"
        config = "common/config/CommonCrystalConfig.java"
        zpm = "common/config/CommonZPMConfig.java"
        communication = "common/items/crystals/CommunicationCrystalItem.java"
        self.copy_sources(menu, config, zpm, communication, "client/screens/dhd/DHDCrystalScreen.java",
                          "common/block_entities/dhd/CrystalDHDEntity.java", "common/block_entities/dhd/AbstractDHDEntity.java",
                          "common/init/ItemInit.java", "common/items/crystals/ControlCrystalItem.java", "common/init/DataComponentInit.java")
        self.edit(menu, "crystalHandler, 1, 80, 17", "crystalHandler, 1, 79, 19")
        self.edit(config, '"server.energy_crystal_energy_target_increase", 50_000L', '"server.energy_crystal_energy_target_increase", 62_500L')
        self.edit(communication, "int ADVANCED_RANGE_INCREASE = 32;", "int ADVANCED_RANGE_INCREASE = 47;")
        self.edit(zpm, '"server.dhd_holds_zpm", true', '"server.dhd_holds_zpm", false')
        holder = "common/block_entities/dhd/CrystalDHDEntity.java"
        self.edit(holder, "for(int i = 1; i < 9; i++)", "for(int i = 2; i < 8; i++)")
        report = stage_crystals(self.java, ASSETS, self.stage)
        self.assertIn("slots 2..8", report["deferred_runtime"]["call_forwarding"])
        module = (self.stage / "src/dhd_crystals_generated.rs").read_text()
        self.assertIn("[79.0, 19.0]", module)
        self.assertIn("EFFECT_SLOTS: std::ops::Range<u32> = 2..8", module)
        self.assertIn("ENERGY_TARGETS: [i64; 2] = [62500, 100000]", module)
        self.assertIn("COMMUNICATION_BONUSES: [i32; 2] = [16, 47]", module)
        self.assertNotIn('"sgjourney:zero_point_module"', module)
        self.assertIn('"sgjourney:advanced_communication_crystal"', module)
        self.edit(menu, "crystalHandler, 1, 79, 19", "crystalHandler, 0, 79, 19")
        with self.assertRaisesRegex(ValueError, "crystal slot structure changed"):
            stage_crystals(self.java, ASSETS, self.stage)

    def test_panel_layout_and_canonical_symbol_order_follow_widget(self):
        screen = "client/screens/dhd/MilkyWayDHDScreen.java"
        symbol = "client/widgets/dhd/MilkyWayDHDSymbolButton.java"
        self.copy_sources(screen, symbol, "client/widgets/dhd/MilkyWayDHDBigButton.java", "client/screens/config/ConfigScreenClientDHD.java","client/screens/config/ConfigList.java")
        self.edit(screen, "Dialing(leftPos + 69, topPos + 69", "Dialing(leftPos + 71, topPos + 72")
        self.edit(symbol, "CANON_SYMBOLS = {0, 12, 18,", "CANON_SYMBOLS = {0, 18, 12,")
        generic = dhd.source(JAVA / "client/widgets/dhd/GenericDHDSymbolButton.java")
        rows = dhd.parse_buttons(generic)
        config = dhd.source(JAVA / "common/config/ClientDHDConfig.java")

        def convert():
            return dhd.stage_theme(self.java, ASSETS, self.stage, [192, 192], rows, "DEFAULT_REGIONS", 27, config,
                                   "MilkyWay", "milky_way", "Milky Way DHD", dhd.dhd_sound_events(JAVA, "MilkyWay"))

        module = convert()
        self.assertIn("center_dst: [71.0, 72.0, 54.0, 54.0]", module)
        self.assertIn("canon_symbols: &[0, 18, 12,", module)
        self.assertIn("canon_when_enabled:true",module)
        self.edit(symbol,"? canonSymbol : symbol;","? symbol : canonSymbol;")
        self.assertIn("canon_when_enabled:false",convert())
        self.edit(symbol, "CANON_SYMBOLS = {0, 18, 12,", "CANON_SYMBOLS = {0, 18, 18,")
        with self.assertRaisesRegex(ValueError, "canonical layout"):
            convert()

    def test_the_original_display_switch_and_shift_condition_are_regenerated(self):
        from unittest.mock import patch
        real=dhd.source
        def edited(path):
            code=real(path)
            if path.name=="ClientDHDConfig.java":
                code=re.sub(r'("client\.dhd_symbols_numbers",\s*)true',r'\g<1>false',code)
            if path.name=="DHDSymbolButton.java":
                code=code.replace("dhd_symbols_numbers.get() ==","dhd_symbols_numbers.get() !=")
            return code
        normal=dhd.button_view(JAVA,ASSETS,self.stage)
        with patch.object(dhd,"source",edited):
            after=dhd.button_view(JAVA,ASSETS,self.stage)
        self.assertIn('["gui.sgjourney.symbols", "gui.sgjourney.numbers"],0,',normal)
        self.assertIn('["gui.sgjourney.symbols", "gui.sgjourney.numbers"],1,',after)
        self.assertIn("configured != shift",normal)
        self.assertIn("configured == shift",after)

    def test_incomplete_glyph_set_fails_with_source_identifier(self):
        resources = self.work / "assets/sgjourney"
        for key, value in (("point_of_origin/origin", {"texture": "sgjourney:unused"}),
                           ("symbols/incomplete", {"textures": []})):
            path = resources / "sgjourney" / (key + ".json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "incomplete provides 1 of 42"):
            dhd.stage_glyph_atlas(resources, self.stage, 42, "bad", "origin", "incomplete", "sgjourney:broken")
