import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path

import nbtlib

from stage_assets import read_json, write_json
from stage_gate_structures import (
    BASE, DHD, DHD_MARKER, GATE_MARKER, NATIVE_SET, PEDESTAL_SET,
    convert_pedestals, identifier_path,
)


class PedestalConversionTest(unittest.TestCase):
    def test_classic_legacy_payload_and_modern_pegasus_offsets(self):
        from stage_gate_structures import (CLASSIC_BASE,CLASSIC_RING,CLASSIC_DHD,PEGASUS_BASE,PEGASUS_DHD,
                                          convert_gate_template,unique_entry)
        source=Path(__file__).resolve().parents[1]/"src/main/resources/data"
        cases=[("sgjourney:stargate/classic/pedestal/stargate_pedestal",CLASSIC_BASE,CLASSIC_DHD),
               ("sgjourney:stargate/pegasus/pegasus_stargate",PEGASUS_BASE,PEGASUS_DHD)]
        with tempfile.TemporaryDirectory() as folder:
            stage=Path(folder)
            for id,props in [(CLASSIC_BASE,("facing","orientation","assembled","connected")),(CLASSIC_DHD,("facing",)),
                             (CLASSIC_RING,("facing","orientation","stargate_part","waterlogged")),(PEGASUS_BASE,("connected",))]:
                write_json(stage/identifier_path(id,"horizon/block",".json"),{"default_state":dict.fromkeys(props,"")})
            for name,gate_id,console_id in cases:
                report={"converted_gate_templates":{}}
                t,_,_,identifier=convert_gate_template(source,stage,report,nbtlib,name,staged_data=stage)
                gate=unique_entry(t["blocks"],t["palette"],gate_id)
                panel=unique_entry(t["blocks"],t["palette"],console_id)
                self.assertEqual(t["palette"][int(gate["state"])]["Properties"]["assembled"],"true")
                self.assertEqual(report["converted_gate_templates"][identifier]["ring_segments"],23)
                if gate_id==CLASSIC_BASE:
                    raw=nbtlib.load(source/identifier_path(identifier,"structure",".nbt"))
                    self.assertEqual(gate["nbt"],unique_entry(raw["blocks"],raw["palette"],gate_id)["nbt"])
                    self.assertEqual(panel["nbt"],unique_entry(raw["blocks"],raw["palette"],console_id)["nbt"])
                    self.assertNotIn("chevrons_active",t["palette"][int(gate["state"])]["Properties"])
                else:
                    self.assertEqual(list(gate["nbt"][GATE_MARKER]["dhd_offset"]),
                                     [-int(v) for v in panel["nbt"][DHD_MARKER]["gate_offset"]])
                    self.assertEqual(gate["nbt"][GATE_MARKER]["primary"],1)

    def test_optional_glacio_preserves_the_selected_source_pool_and_skips_absent_ad_astra(self):
        source = Path(__file__).resolve().parents[1] / "src/main/resources/data"
        structure = "sgjourney:stargate/milky_way/pedestal/stargate_pedestal_glacio"
        path = identifier_path(structure, "worldgen/structure", ".json")
        original_set = identifier_path(PEDESTAL_SET, "worldgen/structure_set", ".json")
        definition = read_json(source/path)
        external = {"ad_astra:"+name for name in ("glacio_stone_bricks","chiseled_glacio_stone_bricks",
                    "glacio_pillar","glacio_stone_brick_stairs","glacio_stone_brick_slab")}
        for obstructed in (False, True):
            for mode in ("absent","compiled","staged","partial","incompatible"):
                installed = mode in ("compiled", "staged")
                key = "obstructed_start_pool" if obstructed else "start_pool"
                entry, = read_json(source/identifier_path(definition[key], "worldgen/template_pool", ".json"))["elements"]
                location = entry["element"]["location"]
                original_path = identifier_path(location, "structure", ".nbt")
                template = nbtlib.load(source/original_path)
                catalog = {}
                for state in template["palette"]:
                    name = str(state["Name"])
                    schema = catalog.setdefault(name, {"schema":{}})["schema"]
                    for k, v in state.get("Properties", {}).items():
                        schema.setdefault(k, {"named":[]})["named"].append(str(v))
                report = {"deferred_structure_generation":{path.as_posix():"pending",original_set.as_posix():"pending"},
                          "converted_gate_templates":{}}
                def read(path):
                    result = read_json(path)
                    if path == source/original_set:
                        result["structures"] = [row for row in result["structures"] if row["structure"] == structure]
                    return result
                with tempfile.TemporaryDirectory() as folder, patch("stage_gate_structures.read_json",side_effect=read), patch.dict(
                        "os.environ", {"SGJ_GENERATE_OBSTRUCTED_STARGATES":str(obstructed).lower()}):
                    tmp = Path(folder)
                    # Simulate real dependency descriptors from another installed package.
                    # The test derives their supported states from actual upstream NBT.
                    staged = tmp/"staged"
                    catalog["minecraft:stone"] = {"schema":{}}
                    if mode != "compiled":
                        for block in sorted(external):
                            schema = catalog.pop(block)["schema"]
                            if mode == "absent" or (mode == "partial" and block.endswith("pillar")):
                                continue
                            props = {k: {"type":"enum","values":sorted(set(v["named"]))} for k,v in schema.items()}
                            if mode == "incompatible" and block.endswith("pillar"):
                                props["axis"] = {"type":"enum","values":["unsupported"]}
                            write_json(staged/identifier_path(block,"horizon/block",".json"),
                                       {"template":"minecraft:stone","state_properties":props})
                    write_json(tmp/"model-states.json", catalog)
                    code = convert_pedestals(source,tmp,report,tmp,staged_data=staged)
                    matrix = report["external_pedestal_blocks"][structure]
                    self.assertEqual(set(matrix), {"start_pool","obstructed_start_pool"})
                    for pool_key, records in matrix.items():
                        pool = read_json(source/identifier_path(definition[pool_key], "worldgen/template_pool", ".json"))
                        expected, = [row["element"]["location"] for row in pool["elements"]]
                        self.assertEqual(list(records),[expected])
                        row = records[expected]
                        self.assertEqual(set(row["required"]), external)
                        self.assertEqual(set(row["missing"]), external if mode=="absent" else
                                         {"ad_astra:glacio_pillar"} if mode=="partial" else set())
                        self.assertEqual(set(row["incompatible"]), {"ad_astra:glacio_pillar"} if mode=="incompatible" else set())
                    actual = read_json(tmp/identifier_path(NATIVE_SET,"worldgen/structure_set",".json"))["structures"]
                    self.assertEqual([row["structure"] for row in actual],[structure] if installed else [])
                    self.assertEqual((tmp/path).is_file(),installed)
                    if installed:
                        self.assertIn(structure, report["automatic_gate_structures"])
                        self.assertEqual(template["size"],nbtlib.load(tmp/original_path)["size"])
                        self.assertIn("ad_astra:glacio_stone_bricks",code)
                    else:
                        reason = report["deferred_structure_generation"][path.as_posix()]
                        for block in matrix[key][location]["missing"] + list(matrix[key][location]["incompatible"]):
                            self.assertIn(block,reason)

    def test_buried_templates_use_upward_frames_and_reciprocal_dhd_links(self):
        from stage_gate_structures import inspect_buried_layouts
        from stage_gate_frames import axes
        source = Path(__file__).resolve().parents[1] / "src/main/resources/data"
        frames = axes(source.parents[1] / "java/net/povstalec/sgjourney/common/blockstates")
        self.assertEqual(len(frames),12)
        for (facing,orientation), (across, up, front) in frames.items():
            self.assertEqual(sum(a*b for a,b in zip(front,up)),0)
            self.assertEqual(sum(a*b for a,b in zip(across,up)),0)
            self.assertEqual(sum(a*b for a,b in zip(across,front)),0)
            if orientation == "downward":
                self.assertEqual(front, (0,-1,0))
        report = {}
        inspect_buried_layouts(source,report,nbtlib)
        self.assertEqual(len(report["buried_gate_layouts"]),3)
        for label, layout in report["buried_gate_layouts"].items():
            self.assertEqual(layout["orientation"], "upward")
            self.assertEqual(layout["forward_axis"], (0,1,0))
            self.assertEqual(layout["ring_cells"],23)
        members = read_json(source/identifier_path("sgjourney:buried_stargate", "worldgen/structure_set", ".json"))["structures"]
        from stage_gate_structures import convert_gate_template
        with tempfile.TemporaryDirectory() as tmp:
            for member in members:
                converted = {"converted_gate_templates":{}}
                template,_,_,identifier = convert_gate_template(source, Path(tmp), converted, nbtlib, member["structure"])
                states = [state for state in template["palette"] if state["Name"] in {BASE,"sgjourney:milky_way_ring"}]
                self.assertTrue(all(s["Properties"]["orientation"] == "upward" for s in states))
                self.assertEqual(converted["converted_gate_templates"][identifier]["ring_segments"],23)

    def test_generated_rima_keeps_ring_and_panel_payloads(self):
        source = Path(__file__).resolve().parents[1] / "src/main/resources/data"
        structure = "sgjourney:stargate/milky_way/pedestal/stargate_pedestal_rima"
        original_set = identifier_path(PEDESTAL_SET, "worldgen/structure_set", ".json")
        members = read_json(source / original_set)["structures"]
        definition = read_json(source / identifier_path(structure, "worldgen/structure", ".json"))
        pool = read_json(source / identifier_path(definition["start_pool"], "worldgen/template_pool", ".json"))
        location = pool["elements"][0]["element"]["location"]
        template_path = identifier_path(location, "structure", ".nbt")
        pending = {identifier_path(entry["structure"], "worldgen/structure", ".json").as_posix(): ""
                   for entry in members}
        pending[original_set.as_posix()] = ""
        report = {"deferred_structure_generation": pending, "converted_gate_templates": {}}
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            (stage / template_path).parent.mkdir(parents=True)
            convert_pedestals(source, stage, report)
            staged_set = read_json(stage / identifier_path(NATIVE_SET, "worldgen/structure_set", ".json"))
            self.assertIn(next(e for e in members if e["structure"] == structure), staged_set["structures"])
            def entities(path):
                return {str(block["nbt"]["id"]): (list(block["pos"]), block["nbt"])
                        for block in nbtlib.load(path)["blocks"] if "nbt" in block}
            original, generated = entities(source / template_path), entities(stage / template_path)
            for kind in ("sgjourney:goauld_transport_rings", "sgjourney:goauld_ring_panel"):
                self.assertEqual(original[kind], generated[kind])
            self.assertIn(GATE_MARKER, generated[BASE][1])
            self.assertIn(DHD_MARKER, generated[DHD][1])

    def test_root_pools_use_upstream_weights_height_rotation_and_biomes(self):
        source = Path(__file__).resolve().parents[1] / "src/main/resources/data"
        original_set = identifier_path(PEDESTAL_SET, "worldgen/structure_set", ".json")
        members = read_json(source / original_set)["structures"]
        pending = {identifier_path(entry["structure"], "worldgen/structure", ".json").as_posix(): ""
                   for entry in members}
        pending[original_set.as_posix()] = ""
        root = "sgjourney:stargate/milky_way/pedestal/stargate_pedestal"
        pool_path = source / identifier_path(root, "worldgen/template_pool", ".json")
        weighted = read_json(pool_path)
        weighted["elements"][1]["weight"] = 5
        deferred = root + "_jungle"
        definition = lambda name: identifier_path(name, "worldgen/structure", ".json")
        missing = read_json(source / definition(deferred))["biomes"][1:]
        report = {"deferred_structure_generation": pending, "converted_gate_templates": {},
                  "deferred_biome_tags": {missing: ["required:missing"]}}
        with tempfile.TemporaryDirectory() as directory, patch(
            "stage_gate_structures.read_json", side_effect=lambda path: weighted if path == pool_path else read_json(path)
        ):
            stage = Path(directory)
            rust = convert_pedestals(source, stage, report)
            choices = []
            for entry in weighted["elements"]:
                template = entry["element"]["location"]
                choices.append(f'("{root}@{template}", {entry["weight"]})')
                relative = identifier_path(template, "structure", ".nbt")
                original, generated = nbtlib.load(source / relative), nbtlib.load(stage / relative)
                self.assertEqual(original["size"], generated["size"])
                self.assertEqual([(b["pos"], b["state"]) for b in original["blocks"]],
                                 [(b["pos"], b["state"]) for b in generated["blocks"]])
                self.assertTrue(report["converted_gate_templates"][template]["automatic_placement"])
            self.assertIn(f'("{root}", None, &[{", ".join(choices)}])', rust)
            terra = "sgjourney:stargate/milky_way/terra_stargate"
            self.assertIn(f'id: "{terra}",', rust)
            self.assertIn('start_height: -20,\n        beard: false,', rust)
            cavum = root + "_cavum_tenebrae"
            self.assertIn(f'("{cavum}", Some(0), &[("{cavum}", 1)])', rust)
            for name in (root, cavum, terra):
                staged = read_json(stage / definition(name))
                original = read_json(source / definition(name))
                self.assertEqual(staged["biomes"], original["biomes"])
                self.assertEqual(staged.get("terrain_adaptation"), original.get("terrain_adaptation"))
            self.assertFalse((stage / definition(deferred)).exists())
            self.assertIn(missing, report["deferred_structure_generation"][definition(deferred).as_posix()])
