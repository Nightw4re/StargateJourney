"""Generate from the live Java registration; run crystal growth scenarios without the game."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from stage_unity_growth import address_table_fields, navigation_fields, preload_field, read_rules, stage, template_fields
from test_stage_explosive_ores import stage_data, BLOCKS
from test_stage_engraving import H, SDK, COMPILER


class GrowthTests(unittest.TestCase):
    def test_address_table_key_and_both_defaults_derive_from_java(self):
        java = (BLOCKS.parent / "sgjourney/SpaceLocation.java").read_text()
        self.assertEqual(address_table_fields(java), ("generate_in_address_tables", "false", "true"))
        changed = java.replace('"generate_in_address_tables"', '"join_local_tables"')
        changed = changed.replace('optionalFieldOf(GENERATED_ADDRESS, false)', 'optionalFieldOf(GENERATED_ADDRESS, true)')
        changed = changed.replace('List.of(), true);', 'List.of(), false);', 1)
        self.assertEqual(address_table_fields(changed), ("join_local_tables", "true", "false"))
        with self.assertRaisesRegex(ValueError, "address table inclusion"):
            address_table_fields(java.replace("if(spaceLocation.generateInAddressTables())", "if(!spaceLocation.generateInAddressTables())"))

    def test_network_and_glyph_keys_follow_original_codecs(self):
        java = (BLOCKS.parent / "sgjourney/SpaceLocation.java").read_text()
        fields, default, unknown = navigation_fields(java)
        self.assertEqual(fields, {"ORIGIN": "point_of_origin", "SYMBOLS": "symbols", "REGION": "address_region",
                                  "ORIGIN_TABLE": "point_of_origin_table", "NETWORK": "in_stargate_network"})
        self.assertEqual((default, unknown), ("true", "true"))
        changed = java.replace('"point_of_origin_table"', '"origin_list"').replace(
            'optionalFieldOf(IN_STARGATE_NETWORK, true)', 'optionalFieldOf(IN_STARGATE_NETWORK, false)').replace(
            'new SpaceLocation(Optional.empty(), true, 0.0', 'new SpaceLocation(Optional.empty(), false, 0.0')
        fields, default, unknown = navigation_fields(changed)
        self.assertEqual(fields["ORIGIN_TABLE"], "origin_list")
        self.assertEqual((default, unknown), ("false", "false"))
        with self.assertRaisesRegex(ValueError, "generated and explicit region precedence"):
            navigation_fields(java.replace("template.templateInfo.generateAddressRegion && Universe.get(server)",
                                           "template.templateInfo.generateAddressRegion || Universe.get(server)"))

    def test_template_resource_keys_and_required_fields_follow_java_codec(self):
        common = BLOCKS.parent
        location = (common / "sgjourney/SpaceLocation.java").read_text()
        galaxy = (common / "sgjourney/Galaxy.java").read_text()
        self.assertEqual(template_fields(location, galaxy), ["prefix", "generate_address_region", "galaxies"])
        modified = location.replace('"generate_address_region"', '"new_region_flag"').replace('"galaxies"', '"region_galaxies"')
        self.assertEqual(template_fields(modified, galaxy), ["prefix", "new_region_flag", "region_galaxies"])
        with self.assertRaisesRegex(ValueError, "TemplateInfo.CODEC"):
            template_fields(location.replace("Codec.BOOL.fieldOf(GENERATE_ADDERSS_REGION)",
                                             "Codec.BOOL.optionalFieldOf(GENERATE_ADDERSS_REGION, false)"), galaxy)
        with self.assertRaisesRegex(ValueError, "Galaxy.RESOURCE_KEY_CODEC"):
            template_fields(location, galaxy.replace("ResourceKey.codec(REGISTRY_KEY)", "RegistryFileCodec.create(REGISTRY_KEY)"))

    def test_java_change_propagates_and_new_predicates_are_reported(self):
        common = BLOCKS.parent
        source = (BLOCKS / "BuddingUnityBlock.java").read_text()
        registry = (common / "init/BlockInit.java").read_text()
        location = (common / "sgjourney/SpaceLocation.java").read_text()
        self.assertEqual(preload_field(location.replace('"preload_stargate_structures"', '"search_tags"')), "search_tags")
        with self.assertRaisesRegex(ValueError, "preload structure tag codec"):
            preload_field(location.replace("TagKey.codec(Registries.STRUCTURE)", "ResourceLocation.CODEC"))
        chance, amount, dynamic, chain = read_rules(
            source.replace("GROWTH_CHANCE = 5", "GROWTH_CHANCE = 9").replace("getAmount() == 8", "getAmount() == 7"),
            registry, location)
        self.assertEqual((chance, amount, dynamic), (9, 7, "true"))
        self.assertEqual(chain, ["sgjourney:" + name for name in
                                  ("small_unity_bud","medium_unity_bud","large_unity_bud","unity_cluster")])
        with self.assertRaisesRegex(ValueError, "bud progression"):
            read_rules(source.replace("== direction", "!= direction"), registry, location)
        with self.assertRaisesRegex(ValueError, "unity growth rule"):
            read_rules(source.replace("if(!SpaceLocation", "if (level.isRaining()) return; if(!SpaceLocation"), registry, location)

    def test_native_growth_stages_and_installed_sdk(self):
        registry = stage_data.registrations(BLOCKS.parent/"init/BlockInit.java",r"=\s*(?:register\w+|BLOCKS\.register)")
        with tempfile.TemporaryDirectory() as folder:
            pack = Path(folder)
            src = pack/"src"
            src.mkdir()
            definition = pack/"data/sgjourney/horizon/block/budding_unity.json"
            definition.parent.mkdir(parents=True)
            definition.write_text('{"properties":{"hardness":0.5}}')
            result = stage(BLOCKS.parent, pack, registry)
            self.assertEqual(result["blocks"], ["sgjourney:budding_unity"])
            self.assertEqual(json.loads(definition.read_text())["properties"], {"random_ticks":True,"hardness":0.5})
            adapter = (H/"native-dev/src/unity_growth.rs").read_text()
            if shutil.which("rustc"):
                direction = adapter[adapter.index("// Minecraft Direction"):adapter.index("struct Budding")]
                checks = adapter[adapter.index("#[cfg(test)]\nmod tests"):]
                (src/"pure.rs").write_text('include!("unity_growth_generated.rs");\n' + direction + checks)
                binary = pack/("check.exe" if os.name=="nt" else "check")
                subprocess.run(["rustc","--edition=2024","-Awarnings","--test",src/"pure.rs","-o",binary],
                               cwd=pack,check=True,capture_output=True,timeout=45)
                subprocess.run([binary],cwd=pack,check=True,capture_output=True,timeout=10)
            if not (SDK and COMPILER.is_file()):
                return
            (src/"unity_growth.rs").write_text(adapter)
            from stage_gate_preload import generate as generate_preload
            generate_preload(BLOCKS.parent, src / "gate_preload_generated.rs")
            shutil.copyfile(H/"native-dev/src/gate_preload.rs", src/"gate_preload.rs")
            entry = src/"lib.rs"
            entry.write_text("""
mod gate_preload;
mod unity_growth;
mod universe {
    pub struct Pattern {pub prefix: &'static str}
    pub struct SpaceLocationTemplate {
        pub id: &'static str, pub unity_crystals_grow: bool, pub parent_gravity: f64,
        pub preload_stargate_structures: &'static [&'static str], pub pattern: Option<Pattern>,
        pub generate_in_address_tables: bool,
        pub in_stargate_network: bool,
        pub point_of_origin: Option<&'static str>, pub symbols: Option<&'static str>,
        pub point_of_origin_table: Option<&'static str>,
        pub address_region: Option<&'static str>,
    }
    pub struct Settings {pub generate_random_address_regions: bool}
    pub fn settings() -> Settings { Settings {generate_random_address_regions:true} }
    pub const DEFAULT_GENERATED_ADDRESS_TABLE: bool = true;
    pub const SPACE_LOCATIONS: &[SpaceLocationTemplate] = &[SpaceLocationTemplate {
        id:"rftools:rftoolsdim", unity_crystals_grow:false, parent_gravity:0.0,
        preload_stargate_structures:&[], pattern:Some(Pattern {prefix:"rftoolsdim:"}),
        generate_in_address_tables:false,
        in_stargate_network:false, point_of_origin: None, symbols: None, point_of_origin_table: None,
        address_region: None,
    }];
    pub fn dimension_template(_: &str) -> Option<&'static SpaceLocationTemplate> {None}
    pub fn registry_resource(_: &str, _: &str) -> Option<String> {None}
    pub fn gate_profile(_: &str) -> Option<()> {None}
    pub fn register_live_reload(_: &mut mod_api::AddServerReloadListenersEvent<'_>) {}
    pub fn refresh_live_regions(_: &dyn mod_api::ServerHost) {}
}
mod milky_way {
    pub type Pos = [i32;3];
    pub mod families {
        pub fn footprint_chunks(_: &dyn mod_api::ServerHost, _: mod_api::LevelRef, _: [i32;3]) -> Option<Vec<[i32;2]>> {None}
    }
}
mod gate_registry {
    pub struct GateRegistry;
    impl GateRegistry {
        pub fn observe_family(&self, _: &mut dyn mod_api::ServerHost, _: mod_api::LevelRef, _: [i32;3]) {}
        pub fn address(&self, _: &str, _: [i32;3]) -> Option<()> {None}
        pub fn list(&self, _: &str) -> Option<Vec<()>> {None}
    }
}
""")
            binary = pack/"growth-and-preload-tests.exe"
            libs = [SDK/"api/deps", SDK/"api/host", SDK/"runtime/deps"]
            args = [COMPILER,"--edition=2024","--test","-C","prefer-dynamic","-Awarnings","-o",binary]
            for directory in libs:
                args.extend(["-L","dependency="+str(directory)])
            args.extend(["--extern",f"mod_api={SDK/'runtime/deps/mod_api.dll'}",entry])
            compiled = subprocess.run(args,capture_output=True,text=True,cwd=pack,timeout=90)
            self.assertEqual(compiled.returncode,0,compiled.stderr)
            env = dict(os.environ, PATH=os.pathsep.join([str(COMPILER.parent), *map(str,reversed(libs)), os.environ.get("PATH","")]))
            run = subprocess.run([binary,"--test-threads=1"],capture_output=True,text=True,cwd=pack,env=env,timeout=15)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
