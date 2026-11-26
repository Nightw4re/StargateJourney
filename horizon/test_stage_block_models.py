"""Test placeable block and inventory assets against the original sources."""
import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path

from stage_block_states import UnsupportedBlockState, read_block_state_port, uses_default_dispenser

SCRIPT = Path(__file__).with_name("stage-data.py")
SPEC = importlib.util.spec_from_file_location("stage_data", SCRIPT)
converter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(converter)
MAIN = SCRIPT.parents[1] / "src/main"
ASSETS = MAIN / "resources/assets/sgjourney"
COMMON = MAIN / "java/net/povstalec/sgjourney/common"


class BlockModelConversion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registrations = converter.registrations(
            COMMON / "init/BlockInit.java", r"=\s*(?:register\w+|BLOCKS\.register)")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_golden_idol_collision_tracks_the_placed_model_axis(self):
        # GoldenIdolBlock.getShape uses one head and three body/arm cuboids.
        java_blocks=ASSETS.parents[2]/"java/net/povstalec/sgjourney/common/blocks"
        port=read_block_state_port("() -> new GoldenIdolBlock(props)",java_blocks)
        shapes=port.definition["shapes"]["values"]
        self.assertEqual(port.definition["default_state"]["facing"],"north")
        self.assertEqual(shapes["north"],shapes["south"])
        self.assertEqual(shapes["east"],shapes["west"])
        self.assertEqual(len(shapes["north"]),4)
        self.assertEqual(shapes["north"][0],[6/16,12/16,6/16,10/16,1.,10/16])
        rotated=[[z0,y0,x0,z1,y1,x1] for x0,y0,z0,x1,y1,z1 in shapes["north"]]
        self.assertCountEqual(rotated,shapes["east"])

    def test_ring_panel_default_ejection_tracks_java_registrations(self):
        port = read_block_state_port(self.registrations["goauld_ring_panel"], COMMON / "blocks")
        self.assertFalse(port.deferred_behavior)
        registrations = self.directory / "Compatibility.java"
        registrations.write_text("final class Compatibility {}", encoding="utf-8")
        self.assertTrue(uses_default_dispenser(self.directory))
        registrations.write_text(
            "DispenserBlock.registerBehavior(BlockInit.GOAULD_RING_PANEL.asItem(), behavior);",
            encoding="utf-8",
        )
        self.assertFalse(uses_default_dispenser(self.directory))

    def test_original_idol_and_liquidizer_properties(self):
        for name in ("golden_idol", "naquadah_liquidizer", "heavy_naquadah_liquidizer"):
            port = read_block_state_port(self.registrations[name], COMMON/"blocks")
            *_,state = self.convert(name)
            expected = {"push_reaction":"PUSH_PULL", "sounds":"minecraft:stone", "map_color":6}
            if name == "golden_idol":
                expected.update(occludes=False, sounds="minecraft:gold_block", map_color=30)
                self.assertIn("shape-based face occlusion", port.deferred_behavior)
            else:
                self.assertFalse(port.deferred_behavior)
            self.assertEqual(state["properties"], expected)

    def test_java_faces_obj_dependencies_and_state_defaults(self):
        _, _, golden, _, _ = self.convert("golden_idol")
        idol = Path("models/block/golden_idol.json")
        original = json.loads((ASSETS / idol).read_text())
        self.assertEqual(golden[idol]["elements"],original["elements"])
        self.assertNotIn("texture_size",golden[idol])
        _, _, output, _, states = self.convert("universe_stargate_chevron")
        obj = Path("models/block/universe_stargate_chevron.obj")
        self.assertEqual(output[obj],(ASSETS / obj).read_bytes())
        self.assertEqual(output[obj.with_suffix(".mtl")], (ASSETS / obj.with_suffix(".mtl")).read_bytes())
        self.assertGreater(sum(line.startswith(b"f ") for line in output[obj].splitlines()),1)
        self.assertEqual(states["default_state"]["orientation"],"up_north")
        _,_,gyro,_,defaults = self.convert("naquadah_generator_mark_i")
        self.assertEqual(defaults["default_state"],{"active":"false","orientation":"north_up"})
        self.assertEqual(len(gyro[Path("blockstates/naquadah_generator_mark_i.json")]["variants"]),24)

    def test_idle_gates_have_original_atlas_and_full_size_geometry(self):
        for kind in ("classic", "tollan", "universe", "andromeda", "pegasus"):
            with self.subTest(kind=kind):
                name = kind + "_stargate"
                _, states, output, _, defaults = self.convert(name)
                obj = Path("models/block") / (name + ".obj")
                name_default=kind+"_back_chevron" if kind in ("pegasus","andromeda") else kind
                snapshot=json.loads((ASSETS/f"sgjourney/stargate_variant/{kind}/{name_default}.json").read_text())
                atlas = Path(snapshot["texture"].split(":")[1])
                self.assertEqual(output[atlas], (ASSETS / atlas).read_bytes())
                self.assertEqual(states["facing"], {"east", "north", "south", "west"})
                self.assertEqual(defaults["default_state"]["facing"], "north")
                self.assertEqual(defaults["default_state"]["assembled"], "false")
                self.assertEqual(states["connected"], {"true","false"})
                self.assertEqual(defaults["default_state"]["connected"],"false")
                self.assertEqual(len(defaults["shapes"]["values"]),12)
                variants=output[Path("blockstates") / (name+".json")]["variants"]
                self.assertEqual(len(variants),36 * len(states.get("skin", {"stock"})))
                skin=",skin=stock" if "skin" in states else ""
                for pose in ("regular","upward","downward"):
                    model_id=variants[f"facing=north,orientation={pose},assembled=false{skin}"]["model"]
                    recovered=output[Path("models") / (model_id.split(":")[1]+".obj")]
                    self.assertGreater(recovered.count(b"\nf "),0)
                    self.assertLess(recovered.count(b"\nf "),20)
                mesh = output[obj].decode().splitlines()
                positions = [list(map(float, line[2:].split())) for line in mesh if line.startswith("v ")]
                self.assertGreater(max(v[1] for v in positions), 5.5)
                self.assertLess(min(v[1] for v in positions), 0.2)
                self.assertGreater(max(v[0] for v in positions)-min(v[0] for v in positions), 5.8)
                self.assertEqual(len(positions), 4 * sum(line.startswith("f ") for line in mesh))
                self.assertEqual(len(positions), sum(line.startswith("vt ") for line in mesh))
                converter.convert_block_item("sgjourney:"+name, ASSETS, self.directory, output)
                self.assertEqual(output[obj.with_suffix(".json")]["loader"], "neoforge:obj")

    def test_tollan_assembly_mesh_shape_and_original_footprint(self):
        from stage_gate_models import write_family_layout
        _, _, output, _, spec = self.convert("tollan_stargate")
        states = output[Path("blockstates/tollan_stargate.json")]["variants"]
        self.assertEqual(len(states),36)
        self.assertEqual(spec["default_state"]["assembled"],"false")
        self.assertEqual(len(spec["shapes"]["values"]),12)
        for pose in ("regular","upward","downward"):
            for assembled, count in (("true",144),("false",4)):
                key=f"facing=north,orientation={pose},assembled={assembled}"
                if assembled=="true": key+=",connected=false"
                model=states[key]["model"].split(":")[1]
                obj = output[Path("models")/(model+".obj")].decode().splitlines()
                self.assertEqual(sum(line.startswith("f ") for line in obj),count)
                points=[list(map(float,line.split()[1:])) for line in obj if line.startswith("v ")]
                if assembled=="true" and pose!="regular":
                    self.assertLess(max(p[1] for p in points)-min(p[1] for p in points),1)
                    self.assertGreater(max(p[2] for p in points)-min(p[2] for p in points),5.8)
        (self.directory/"src").mkdir()
        summary=write_family_layout(COMMON.parent,self.directory,self.registrations)
        self.assertEqual(summary["tollan_stargate"],{"base":"tollan_stargate","ring":"tollan_ring","cells":22})
        self.assertEqual(set(summary), {name+"_stargate" for name in ("classic","pegasus","andromeda","universe","tollan")})
        for name,shell in summary.items():
            self.assertEqual(shell["cells"],22 if name=="tollan_stargate" else 24)
        source=(self.directory/"src/gate_layouts_generated.rs").read_text()
        source=next(line for line in source.splitlines() if '"sgjourney:tollan_stargate"' in line)
        self.assertIn('("above5", 0, 5)',source)
        self.assertNotIn('"above6"',source)
        for kind in ("classic","pegasus","andromeda","universe","tollan"):
            profile=(self.directory/f"src/{kind}_portal_generated.rs").read_text()
            self.assertIn(f'base: "sgjourney:{kind}_stargate"',profile)
            self.assertIn(f"sgjourney:entity/stargate/{kind}/baked",profile)
        from PIL import Image
        for kind in ("andromeda","pegasus"):
            asset=json.loads((ASSETS/f"sgjourney/stargate_variant/{kind}/{kind}_back_chevron.json").read_text())
            shiny=ASSETS/asset["shiny_wormhole"]["event_horizon"]["front"]["texture"].split(":")[1]
            prepared=self.directory/f"assets/sgjourney/textures/entity/stargate/{kind}/baked/stable_front_0.png"
            with Image.open(shiny) as atlas, Image.open(prepared) as frame:
                xy=(frame.width//2,frame.height//2)
                self.assertEqual(frame.getpixel(xy)[:3],atlas.convert("RGBA").getpixel(xy)[:3])
        classic=(self.directory/"src/classic_portal_generated.rs").read_text()
        self.assertIn("dynamic:Some((RING,CHEVRON,LIT))",classic)
        self.assertNotIn(chr(92)+"n(",classic)
        self.assertIn("sgjourney:entity/stargate/classic/baked/lit_0",classic)
        for kind,count in (("pegasus",36),("andromeda",42)):
            generated=(self.directory/f"src/{kind}_portal_generated.rs").read_text()
            self.assertIn("stationary:true",generated)
            self.assertEqual(generated.split("const GLYPHS:",1)[1].split("fn glyph_sprite",1)[0].count("[["),count+1)
            live=generated.split("live_unlit:",1)[1].split(", universe:",1)[0]
            self.assertIn(f"{kind}_stargate_back_chevron",live)
            self.assertIn(f'{kind}_stargate"',live)
            self.assertIn("None",live)  # some original faces have nonrectangular UVs
            variants=self.convert(kind+"_stargate")[2][Path("blockstates")/(kind+"_stargate.json")]["variants"]
            for key,entry in variants.items():
                if "assembled=true,connected=false" in key:
                    self.assertEqual(entry["model"],variants[key.replace("connected=false","connected=true")]["model"])
        portal=(self.directory/"src/tollan_portal_generated.rs").read_text()
        # Java draws the 144-face shell and then nine seven-face chevrons (207 total).
        faces=portal.split("const CHEVRON:",1)[1].split("];",1)[0].count('("sgjourney:')
        self.assertEqual(144+9*faces,207)
        self.assertIn("RECEIVE_TICKS:i64=72",portal)
        self.assertIn("LIMIT: usize = 9",portal)
        atlas=self.directory/"assets/sgjourney/textures/entity/stargate/tollan/baked"
        for status in ("stable","unstable"):
            for side in ("front","back"):
                field=f"{status}_{side}".upper()
                refs=re.search(r"const "+field+r":&\[&str\]=&\[([^;]+)\];",portal)[1]
                sprites=json.loads("["+refs+"]")
                self.assertEqual(len(sprites),32)
                for sprite in sprites:
                    namespace,path=sprite.split(":")
                    self.assertTrue((self.directory/"assets"/namespace/"textures"/(path+".png")).is_file(),sprite)
        self.assertEqual(len(list(atlas.glob("disconnect_[0-9]*.png"))),46)
        self.assertEqual(len(list(atlas.glob("disconnect_back_*.png"))),46)

    def test_material_and_cable_geometry(self):
        _,_,output,_,defs = self.convert("small_naquadah_cable")
        multipart = output[Path("blockstates/small_naquadah_cable.json")]["multipart"]
        self.assertEqual(len(multipart),108)
        self.assertEqual(len(defs["shapes"]["values"]),729)
        closed = next(p for p in multipart if p["when"]=={"north":"block"})
        segment = Path("models")/(closed["apply"]["model"].split(":")[1]+".obj")
        self.assertEqual(sum(l.startswith(b"f ") for l in output[segment].splitlines()),5)
        self.assertEqual(len(defs["shapes"]["values"][",".join(["none"]*6)]),1)
        self.assertEqual(len(defs["shapes"]["values"][",".join(["cable"]*6)]),7)
        self.assertIn(Path("textures/item/small_naquadah_cable.png"),output)
        for n in ("sandstone_cartouche","sandstone_symbol"):
            # Vanilla texture references are satisfied by the prepared resource bundle.
            for name in ("sandstone","sandstone_top"):
                tex = self.directory / f"assets/minecraft/textures/block/{name}.png"
                tex.parent.mkdir(exist_ok=True,parents=True)
                tex.touch()
            _,_,out,_,_ = self.convert(n)
            self.assertTrue(any(isinstance(v,dict) and v.get("elements") for v in out.values()))

    def test_zpm_model_uses_both_source_perspectives(self):
        self.assertTrue(converter.separate_display_item("zero_point_module",ASSETS,self.directory,self.directory))
        item = json.loads((self.directory/"items/zero_point_module.json").read_text())["model"]
        self.assertEqual(item["fallback"]["model"],"sgjourney:item/zpm")
        self.assertEqual({c["when"] for c in item["cases"]},{"fixed","ground","gui"})
        for tex in ("zpm","zpm_inventory"):
            resource = Path(f"textures/item/{tex}.png")
            self.assertEqual((self.directory/resource).read_bytes(),(ASSETS/resource).read_bytes())

    def convert(self, name, path=None):
        initializer = self.registrations[name]
        state_port = read_block_state_port(initializer, COMMON / "blocks")
        return converter.convert_blockstates(path or ASSETS / f"blockstates/{name}.json",
                                             ASSETS, self.directory, initializer, state_port=state_port, java_blocks=COMMON / "blocks")

    def test_original_dhd_models_include_all_horizontal_rotations_and_textured_geometry(self):
        names = [name for name, source in self.registrations.items()
                 if re.search(r"\bnew \w+DHDBlock\(", source)]
        self.assertIn("classic_dhd", names)
        self.assertIn("milky_way_dhd", names)
        for name in names:
            with self.subTest(dhd=name):
                template, allowed, output, _, _ = self.convert(name)
                self.assertEqual(template, "minecraft:white_glazed_terracotta")
                self.assertEqual(allowed["facing"], {"north", "east", "south", "west"})
                source = converter.read_json(ASSETS / f"blockstates/{name}.json")
                variants = output[Path(f"blockstates/{name}.json")]["variants"]
                self.assertEqual(variants, source["variants"])
                for variant in variants.values():
                    model = output[Path("models") / (variant["model"].split(":")[1] + ".json")]
                    if name == "classic_dhd":
                        self.assertEqual(model["parent"], "block/cube")
                        self.assertTrue({"north", "south", "east", "west", "up", "down"} <= model["textures"].keys())
                    else:
                        self.assertTrue(any(element["faces"] for element in model["elements"]))

    def test_naquadria_ore_items_resolve_to_the_original_block_and_texture(self):
        for name in ("naquadria_ore", "nether_naquadria_ore", "deepslate_naquadria_ore"):
            with self.subTest(ore=name):
                _, allowed, output, _, definition = self.convert(name)
                self.assertEqual(allowed["excitement"], {str(value) for value in range(16)})
                self.assertEqual(definition["default_state"], {"excitement": "0", "unstable": "false"})
                self.assertTrue(converter.convert_block_item("sgjourney:" + name, ASSETS, self.directory, output))
                item = output[Path(f"items/{name}.json")]["model"]
                self.assertEqual(item, {"type": "minecraft:model", "model": f"sgjourney:item/{name}"})
                block_id = output[Path(f"models/item/{name}.json")]["parent"]
                block_model = output[Path("models") / (block_id.split(":")[1] + ".json")]
                self.assertEqual(block_model["parent"].split(":")[-1], "block/cube_all")
                texture = Path("textures") / (block_model["textures"]["all"].split(":")[1] + ".png")
                self.assertEqual(output[texture], (ASSETS / texture).read_bytes())

    def test_rebased_rotation_is_preserved_and_empty_variant_is_rejected(self):
        name = "milky_way_dhd"
        path = self.directory / f"{name}.json"
        state = converter.read_json(ASSETS / "blockstates" / path.name)
        state["variants"]["facing=east"]["y"] = 270
        path.write_text(json.dumps(state), encoding="utf-8")
        output = self.convert(name, path)[2]
        self.assertEqual(output[Path("blockstates") / path.name]["variants"]["facing=east"]["y"], 270)
        state["variants"]["facing=east"] = []
        path.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaisesRegex(converter.Unsupported, "empty model list"):
            self.convert(name, path)

    def test_both_liquidizers_use_four_orientations_and_original_front_textures(self):
        for name in ("naquadah_liquidizer", "heavy_naquadah_liquidizer"):
            with self.subTest(machine=name):
                template, states, files, _, definition = self.convert(name)
                self.assertEqual(template, "minecraft:white_glazed_terracotta")
                self.assertEqual(states["facing"], {"north", "east", "south", "west"})
                self.assertEqual(definition["default_state"], {"facing": "north"})
                model = files[Path(f"models/block/{name}.json")]
                self.assertEqual(model["parent"], "minecraft:block/orientable")
                self.assertEqual(model["textures"]["front"], f"sgjourney:block/{name}_front")
                texture = Path(f"textures/block/{name}_front.png")
                self.assertEqual(files[texture], (ASSETS / texture).read_bytes())
                variants = files[Path(f"blockstates/{name}.json")]["variants"]
                self.assertEqual([variants[f"facing={direction}"].get("y", 0)
                                  for direction in ("north", "east", "south", "west")], [0, 90, 180, 270])

    def test_new_liquidizer_subclass_follows_parent_default_and_refuses_different_placement(self):
        tech = self.directory / "tech"
        tech.mkdir()
        variant = (COMMON / "blocks/tech/NaquadahLiquidizerBlock.java").read_text(encoding="utf-8")
        (tech / "UpstreamLiquidizer.java").write_text(
            variant.replace("NaquadahLiquidizerBlock", "UpstreamLiquidizer"), encoding="utf-8")
        original = (COMMON / "blocks/tech/AbstractLiquidizerBlock.java").read_text(encoding="utf-8")
        parent = tech / "AbstractLiquidizerBlock.java"
        parent.write_text(original.replace("Direction.NORTH", "Direction.WEST"), encoding="utf-8")
        initializer = self.registrations["naquadah_liquidizer"].replace("NaquadahLiquidizerBlock", "UpstreamLiquidizer")
        port = read_block_state_port(initializer, self.directory)
        self.assertEqual(port.definition["default_state"]["facing"], "west")
        parent.write_text(original.replace("getHorizontalDirection().getOpposite()", "getHorizontalDirection()"),
                          encoding="utf-8")
        with self.assertRaisesRegex(UnsupportedBlockState, "placement or shape"):
            read_block_state_port(initializer, self.directory)

    def test_crystallizer_block_items_supply_models_for_all_placed_variants(self):
        for name in ("crystallizer", "advanced_crystallizer"):
            with self.subTest(block=name):
                output = {}
                self.assertTrue(converter.convert_block_item("sgjourney:" + name, ASSETS, self.directory, output))
                variants = converter.read_json(ASSETS / f"blockstates/{name}.json")["variants"]
                for variant in variants.values():
                    key = Path("models") / (variant["model"].split(":")[1] + ".json")
                    model = output[key]
                    self.assertEqual(model, converter.read_json(ASSETS / key))
                    self.assertEqual(model["parent"], "minecraft:block/orientable")
                    for resource in model["textures"].values():
                        texture = Path("textures") / (resource.split(":")[1] + ".png")
                        self.assertEqual(output[texture], (ASSETS / texture).read_bytes())
