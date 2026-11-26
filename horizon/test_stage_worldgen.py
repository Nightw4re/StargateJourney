"""Source-drift regression for the Abydos terrain conversion."""
import runpy
import tempfile
import nbtlib
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from stage_assets import read_json, write_json
from stage_vanilla_jigsaws import stage as vanilla_jigsaws


worldgen = runpy.run_path(str(Path(__file__).with_name("stage-worldgen.py")))
source = Path(__file__).resolve().parents[1] / "src/main/resources/data/sgjourney"


class AbydosTerrainConversion(unittest.TestCase):
    def test_pack_rename_retries_only_windows_sharing_errors(self):
        rename = worldgen["rename_pack"]
        source, target = Mock(), Path("worldgen")
        locked = PermissionError("temporary access denial")
        locked.winerror = 5
        source.rename.side_effect = [locked, None]
        with patch.dict(rename.__globals__, sleep=Mock()) as globals_:
            rename(source, target)
            globals_["sleep"].assert_called_once_with(0.05)
        self.assertEqual(source.rename.call_count, 2)
        source.reset_mock()
        source.rename.side_effect = FileNotFoundError("missing pack")
        with self.assertRaises(FileNotFoundError):
            rename(source, target)
        source.rename.assert_called_once_with(target)

    def test_portal_spawn_rule_tracks_every_original_dimension_natural_flag(self):
        files = sorted((source/"dimension_type").glob("*.json"))
        self.assertIn("destiny", {p.stem for p in files})
        attribute = "minecraft:gameplay/nether_portal_spawns_piglin"
        for file in files:
            original = read_json(file)
            with self.subTest(dimension=file.stem):
                for natural in [original["natural"], not original["natural"]]:
                    changed = {**original, "natural":natural}
                    result = worldgen["migrate_type"](changed)["attributes"]
                    self.assertIs(result[attribute], natural)
                    self.assertIs(result["minecraft:gameplay/fast_lava"], original["ultrawarm"])

    def test_missing_world_files_reference_their_converter_reasons(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            inputs = root / "original"
            pack = root / "pack"
            spire = "sgjourney/worldgen/configured_feature/stone_naquadah_spire.json"
            pedestal = "sgjourney/worldgen/structure_set/stargate_pedestal.json"
            unexplained = "sgjourney/dimension/future.json"
            for path in (spire, pedestal, unexplained):
                write_json(inputs / path, {})
            write_json(pack / "data/sgjourney/worldgen/structure_set/horizon_gate_pedestals.json", {})
            report = {"worldgen": {
                "deferred_features": {"configured_feature/sgjourney:stone_naquadah_spire": "No feature worker"},
                "converted_structure_sets": {"sgjourney:stargate_pedestal": "sgjourney:horizon_gate_pedestals"},
            }}
            worldgen["refresh_deferred_data"](report, inputs, pack)
            self.assertEqual(report["deferred_data"], {"worldgen": 1, "dimension": 1})
            details = report["worldgen"]["missing_source_files"]
            self.assertEqual(details[spire], {
                "target": "sgjourney/worldgen/feature/stone_naquadah_spire.json",
                "reason": "No feature worker",
            })
            self.assertNotIn(pedestal, details)
            self.assertEqual(list(report["worldgen"]["deferred_unclassified_source_files"]), [unexplained])
    def test_original_inactive_and_unused_structures_remain_visible_as_port_gaps(self):
        root = source.parent
        pending = {}
        for namespace in ("common_stargates","sgjourney"):
            for kind in ("structure","structure_set"):
                for path in (root/namespace/"worldgen"/kind).rglob("*.json"):
                    pending[path.relative_to(root).as_posix()] = "pending"
        report = {"deferred_structure_generation":pending}
        worldgen["classify_structure_gaps"](root,report)
        states = report["original_structure_availability"]
        self.assertFalse(states["common_stargate_generation_default"])
        self.assertIn("common_stargates/worldgen/structure_set/cartouche.json",states["inactive_resources_requiring_conversion"])
        self.assertNotIn("sgjourney/worldgen/structure_set/cartouche.json",states["inactive_resources_requiring_conversion"])
        self.assertIn("sgjourney/worldgen/structure/stargate/milky_way/temple/great_pyramid.json",states["definitions_without_natural_structure_set"])
        self.assertTrue(all(path in pending for path in states["inactive_resources_requiring_conversion"]))
        enabled = {"deferred_structure_generation":dict.fromkeys(pending,"pending"), "common_stargate_generation":True}
        worldgen["classify_structure_gaps"](root,enabled)
        self.assertFalse(enabled["original_structure_availability"]["inactive_resources_requiring_conversion"])
        self.assertEqual(enabled["deferred_structure_generation"]["common_stargates/worldgen/structure_set/cartouche.json"],"pending")

    def test_standalone_pyramid_preserves_original_unresolved_pool_keys(self):
        root = source.parent
        filename = "sgjourney/worldgen/structure/stargate/milky_way/temple/great_pyramid.json"
        report = {"deferred_biome_tags":{},"deferred_structure_generation":{filename:"pending"}}
        template = nbtlib.load(source/"structure/stargate/milky_way/temple/great_pyramid/great_pyramid_center.nbt")
        catalog = {}
        for state in template["palette"]:
            schema = catalog.setdefault(str(state["Name"]),{"schema":{}})["schema"]
            for k,v in state.get("Properties",{}).items():
                schema.setdefault(k,{"named":[]})["named"].append(str(v))
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder)
            write_json(work/"model-states.json",catalog)
            vanilla_jigsaws(root,work/"data",work,report)
            self.assertEqual(read_json(work/"data"/filename), {**read_json(root/filename),"type":"minecraft:jigsaw"})
            item, = report["vanilla_jigsaw_structures"].values()
            self.assertIsNone(item["natural_set"])
            self.assertEqual(set(item["unresolved_original_child_pools"]),{
                str(b["nbt"]["pool"]) for b in template["blocks"] if "nbt" in b})
            self.assertFalse(report["deferred_structure_generation"])

    def test_source_structure_tags_connect_destiny_to_preload_and_record_missing_members(self):
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/"data"
            prepared=Path(folder)/"prepared"
            write_json(prepared/"worldgen/structures.json",{})
            key="sgjourney:stargate/universe/destiny"
            write_json(target/"sgjourney/worldgen/structure/stargate/universe/destiny.json",{})
            report={}
            worldgen["stage_structure_tags"](source.parent,target,prepared,report)
            lookup=lambda name: read_json(target/"sgjourney/tags/worldgen/structure"/(name+".json"))["values"]
            self.assertIn("#sgjourney:network_stargate",lookup("has_stargate"))
            self.assertIn(key,lookup("network_stargate"))
            self.assertEqual(lookup("has_stargate"),read_json(source/"tags/worldgen/structure/has_stargate.json")["values"])
            self.assertNotIn("sgjourney:stargate/pegasus/pegasus_stargate",lookup("network_stargate"))
            self.assertIn("sgjourney:stargate/pegasus/pegasus_stargate",report["unavailable_structure_tag_members"]["sgjourney:network_stargate"])

    def test_natural_set_audit_reports_unavailable_members_and_rejects_weight_drift(self):
        rel = Path("sgjourney/worldgen/structure_set/group.json")
        available = Path("sgjourney/worldgen/structure/live.json")
        absent = "sgjourney/worldgen/structure/absent.json"
        rows = [{"structure":"sgjourney:absent","weight":2}, {"structure":"sgjourney:live","weight":3}]
        with tempfile.TemporaryDirectory() as folder:
            original, stage = Path(folder)/"original", Path(folder)/"stage"
            write_json(original/rel, {"structures":rows})
            write_json(stage/available, {})
            write_json(stage/rel, {"structures":rows[1:]})
            report = {"deferred_structure_generation":{rel.as_posix():"1/2", absent:"not available"}}
            audit = worldgen["check_natural_sets"]
            audit(original,stage,report)
            self.assertEqual(report["natural_structure_sets"]["sgjourney:group"]["unavailable"],["sgjourney:absent"])
            write_json(stage/rel, {"structures":[{**rows[1],"weight":1}]})
            with self.assertRaisesRegex(ValueError,"weights"):
                audit(original,stage,report)
            write_json(stage/rel, {"structures":[]})
            with self.assertRaisesRegex(ValueError,"members"):
                audit(original,stage,report)

    def test_lantean_seagrass_keeps_decoration_slot_only_when_the_source_mask_is_empty(self):
        placed = {"placement":[{"type":"minecraft:carving_mask","step":"liquid"}]}
        original = {"type":"minecraft:simple_block","config":{"to_place":{
            "type":"minecraft:simple_state_provider","state":{"Name":"minecraft:seagrass"}}}}
        biomes = [read_json(path) for path in (source/"worldgen/biome").glob("*.json")]
        empty = worldgen["empty_carving_mask_feature"]
        self.assertEqual(empty(placed, original, biomes), (
            {"type":"minecraft:simple_block","to_place":{"id":"minecraft:seagrass"}},
            [{"type":"minecraft:count","count":0}],
        ))
        biomes.append({"carvers":{"liquid":["example:underwater_cave"]}})
        self.assertIsNone(empty(placed, original, biomes))
        placed["placement"].insert(0, {"type":"minecraft:rarity_filter","chance":4})
        self.assertIsNone(empty(placed, original, biomes[:-1]))

    def test_rebase_updates_the_noise_router_and_cell_sizes(self):
        name = "sgjourney:abydos"
        original = read_json(source / "worldgen/noise_settings/abydos.json")
        settings, surface, cells = worldgen["migrate_noise"](name, original)
        self.assertEqual((4, 4), cells)
        self.assertEqual(0, settings["sea_level"])
        gradient = settings["noise_router"]["final_density"]["left"]
        self.assertEqual(("minecraft:gradient", 48, 128), (gradient["type"], gradient["from_coordinate"], gradient["to_coordinate"]))
        self.assertEqual(name, settings["material_rule"])
        self.assertEqual("minecraft:sequence", surface["type"])
        original["noise"]["size_horizontal"] = 2
        original["sea_level"] = 17
        original["noise_router"]["final_density"]["argument1"]["from_y"] = 32
        settings, _, cells = worldgen["migrate_noise"](name, original)
        self.assertEqual((8, 4), cells)
        self.assertEqual(17, settings["sea_level"])
        self.assertEqual(32, settings["noise_router"]["final_density"]["left"]["from_coordinate"])
        original["aquifers_enabled"] = True
        with self.assertRaisesRegex(ValueError, "aquifers"):
            worldgen["migrate_noise"](name, original)
