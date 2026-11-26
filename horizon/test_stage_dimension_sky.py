"""Behavior and rebase coverage for generated planet atmospheres."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from stage_assets import read_json, write_json
from stage_dimension_sky import apply_skies, CLOUD_COLOR, CLOUD_HEIGHT, EFFECTS, registrations, SUNRISE


SOURCE = Path(__file__).resolve().parents[1] / "src/main/resources/data"
JAVA = (SOURCE.parents[1] / "java" / EFFECTS).read_text(encoding="utf-8")


class DimensionSkyConversion(unittest.TestCase):
    def test_constructor_changes_follow_registration(self):
        modified = JAVA.replace("386.0F", "412.5F").replace("sgjourneyLocation(\"lantea\")", "sgjourneyLocation(\"renamed\")")
        self.assertEqual(registrations(modified)["sgjourney:renamed"], (412.5, "LanteaSkyRenderer", False))
        with self.assertRaisesRegex(ValueError, "constructor"):
            registrations(JAVA.replace("386.0F", "dynamicHeight()"))
        with self.assertRaisesRegex(ValueError, "sunrise"):
            registrations(JAVA.replace("return null;", "return super.getSunriseColor(timeOfDay, partialTicks);"))

    def test_pack_uses_source_clouds_and_removes_only_destiny_sunrise(self):
        defs = {"sgjourney:" + path.stem: read_json(path) for path in (SOURCE / "sgjourney/dimension_type").glob("*.json")}
        result = {key: {"attributes": {}, "timelines": "#minecraft:in_overworld"} for key in defs}
        report = {}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            vanilla = root / "data/minecraft"
            write_json(vanilla / "dimension_type/overworld.json", {"attributes": {CLOUD_COLOR: "#ccffffff"}})
            write_json(vanilla / "timeline/day.json", {"tracks": {SUNRISE: {}, CLOUD_COLOR: {"modifier": "multiply"}}})
            entries = ["minecraft:moon", "minecraft:day", "#minecraft:universal"]
            write_json(vanilla / "tags/timeline/in_overworld.json", {"values": entries})
            apply_skies(SOURCE, root, root, defs, result, report)
            self.assertEqual(set(report["dimension_sky_effects"]), {name for name, d in defs.items() if d.get("effects", "").startswith("sgjourney:")})
            self.assertEqual(result["sgjourney:lantea"]["attributes"][CLOUD_HEIGHT], 386.33)
            self.assertEqual(result["sgjourney:abydos"]["attributes"][CLOUD_COLOR], "#ccffffff")
            self.assertEqual(result["sgjourney:unitas"]["attributes"], {CLOUD_COLOR: "#00ffffff"})
            self.assertEqual(report["dimension_sky_effects"]["sgjourney:rima"]["celestial"]["renderer"], "TollanSkyRenderer")
            abydos = report["dimension_sky_effects"]["sgjourney:abydos"]["celestial"]
            self.assertEqual((abydos["star_seed"], abydos["star_count"]), (28843,1500))
            self.assertEqual([body["kind"] for body in abydos["bodies"]], ["Sun","Moon","Moon","Moon"])
            self.assertEqual(abydos["bodies"][0]["texture"], "textures/environment/star/nut.png")
            self.assertEqual(abydos["bodies"][1]["rotation_degrees"], [-120,170])
            self.assertEqual(report["dimension_sky_effects"]["sgjourney:destiny"]["celestial"]["bodies"], [])
            self.assertFalse(any("deferred_celestial_renderer" in effect for effect in report["dimension_sky_effects"].values()))
            self.assertEqual(result["sgjourney:destiny"]["timelines"], "#sgjourney:no_sunrise")
            self.assertEqual(result["sgjourney:destiny"]["attributes"][SUNRISE], "#00000000")
            self.assertEqual(read_json(root / "sgjourney/tags/timeline/no_sunrise.json")["values"],
                             ["minecraft:moon", "sgjourney:day_without_sunrise", "#minecraft:universal"])
            self.assertEqual(read_json(root / "sgjourney/timeline/day_without_sunrise.json")["tracks"],
                             {CLOUD_COLOR: {"modifier": "multiply"}})
            self.assertEqual(result["sgjourney:milky_way_planet"]["attributes"], {})
