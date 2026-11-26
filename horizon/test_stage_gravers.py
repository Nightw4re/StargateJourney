import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import stage_gravers

ROOT=Path(__file__).resolve().parents[1]


class GraverTests(unittest.TestCase):
    def test_graver_ability_follows_upstream_registration(self):
        name = ROOT / "src/main/java/net/povstalec/sgjourney/common/items/GraverItem.java"
        java = name.read_text(encoding="utf-8")
        self.assertEqual(stage_gravers.graver_ability(java), "graver_engrave")
        self.assertEqual(stage_gravers.graver_ability(java.replace('"graver_engrave"', '"engrave_stone"')),
                         "engrave_stone")
        with self.assertRaisesRegex(ValueError, "ability set"):
            stage_gravers.graver_ability(java.replace("ofItemAbilities(GRAVER_ENGRAVE)",
                                                     "ofItemAbilities(GRAVER_ENGRAVE, OTHER_ABILITY)"))

    def test_transformation_sequence_follows_java(self):
        source=(ROOT/"src/main/java/net/povstalec/sgjourney/common/items/GraverItem.java").read_text(encoding="utf-8")
        self.assertEqual(stage_gravers.transform_steps(source), ["Sound","Write","Notify","PlacedCriterion","Wear"])
        write=next(line for line in source.splitlines() if "level.setBlock(" in line)
        sound=next(line for line in source.splitlines() if "level.playSound(" in line)
        changed=source.replace(write,"<moved>").replace(sound,write).replace("<moved>",sound)
        self.assertEqual(stage_gravers.transform_steps(changed)[:3], ["Write","Sound","Notify"])
        with self.assertRaisesRegex(ValueError,"Unsupported graver"):
            stage_gravers.transform_steps(source.replace(write,write+"\n\t\t\t\tlevel.newBehavior();"))

    def test_rebased_transformations(self):
        def parse(rows):
            return stage_gravers.rules("DEFAULT_ENGRAVABLE = "+rows+".build()",{"TARGET":"new_target"})
        self.assertEqual(parse(".put(Blocks.GLASS, BlockInit.TARGET.get().defaultBlockState())"),
                         {"minecraft:glass":"sgjourney:new_target"})
        with self.assertRaises(ValueError):
            parse(".put(Blocks.GLASS, customState())")

    @unittest.skipUnless(shutil.which("rustc"), "requires standalone Rust compiler")
    def test_generated_tier_precedence_and_resources(self):
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)
            items=out/"data/sgjourney/horizon/item"
            items.mkdir(parents=True)
            tiers=["wooden","stone","iron","golden","diamond","netherite","naquadah","trinium"]
            for tier, uses in zip(tiers,[59,2,250,32,1561,2031,3200,512]):
                (items/(tier+"_graver.json")).write_text(json.dumps({
                    "components":{"minecraft:max_damage":uses,"minecraft:damage":0}}))
            before = {f:f.read_bytes() for f in items.glob("*.json")}
            report=stage_gravers.stage(ROOT,out)
            self.assertEqual(before,{f:f.read_bytes() for f in before})
            self.assertEqual(report["item_ability"], "graver_engrave")
            self.assertIn('ABILITY: &str = "graver_engrave"', (out / "src/gravers_generated.rs").read_text())
            self.assertEqual(len(report["transformations"]),4)
            self.assertEqual(report["transformations"]["minecraft:smooth_sandstone"],"sgjourney:sandstone_hieroglyphs")
            self.assertEqual(report["gravers"]["sgjourney:trinium_graver"],512)
            self.assertEqual(json.loads((items/"stone_graver.json").read_text())["components"]["minecraft:max_damage"],2)
            self.assertIn("sgjourney:milky_way_ring",report["specialBlocks"])
            self.assertNotIn("sgjourney:pegasus_ring",report["specialBlocks"])
            self.assertTrue((out/"assets/sgjourney/sounds.json").is_file())
            module=out/"src/gravers_generated.rs"
            with module.open("a",encoding="utf-8") as rust:
                rust.write("""
#[test] fn tags() {
    assert!(allowed("WOOD",false,|_|false));
    assert!(!allowed("IRON",false,|_|true));
    assert!(allowed("DIAMOND",false,|_|true));
    assert!(allowed("IRON",false,|tag|tag.ends_with("needs_iron_graver")));
    assert!(!allowed("WOOD",false,|tag|tag.ends_with("needs_stone_graver")));
    assert!(allowed("TRINIUM",true,|_|true));
    assert!(!allowed("UNREGISTERED",true,|_|false));
}
""")
            exe=out/("graver.exe" if os.name=="nt" else "graver")
            subprocess.run(["rustc","--edition=2021","--test",str(module),"-o",str(exe)],
                           check=True,capture_output=True,timeout=60)
            subprocess.run([str(exe)],check=True,capture_output=True,timeout=30)

