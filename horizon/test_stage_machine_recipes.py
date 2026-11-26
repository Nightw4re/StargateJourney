"""Regression tests for the source-driven machine recipe catalog."""

import importlib.util
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from stage_assets import read_json, write_json


SPEC = importlib.util.spec_from_file_location(
    "stage_machine_recipes", Path(__file__).with_name("stage-machine-recipes.py"),
)
CONVERTER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONVERTER)


class MachineRecipeTests(unittest.TestCase):
    def test_java_automation_changes_follow_side_handler_and_local_slot_limit(self):
        java = CONVERTER.JAVA / "common"
        menu = CONVERTER.java_source(java / "menu/LiquidizerMenu.java")
        entity = CONVERTER.java_source(java / "block_entities/tech/AbstractLiquidizerEntity.java")
        roles = ("itemInputSlotIndex", "fluidItemInputSlotIndex", "fluidItemOutputSlotIndex",
                 "fluidItemOutputDumpSlotIndex", "fluidItemInputDumpSlotIndex", "energySlotIndex")
        faces, limits = CONVERTER.automation_layout(entity, menu, roles)
        self.assertEqual(faces, {"up": [0], "down": [3, 4], "default": [1, 2]})
        self.assertEqual(limits[2], (1, True))
        changed = entity.replace("return lazyInputHandler.get();", "return lazyFluidOutputHandler.get();")
        changed = changed.replace("return input ? 1 : 64;", "return input ? 2 : 12;")
        faces, limits = CONVERTER.automation_layout(changed, menu, roles)
        self.assertEqual(faces["up"], [3, 4])
        self.assertEqual(limits[2], (2, True))
        self.assertEqual(limits[3], (12, True))
        with self.assertRaisesRegex(ValueError, "Unsupported Java machine capability branch"):
            CONVERTER.automation_layout(changed.replace("Direction.UP", "lookupSide()"), menu, roles)

    def test_current_catalog_preserves_every_machine_recipe_payload(self):
        with TemporaryDirectory() as directory:
            stage = Path(directory)
            source = CONVERTER.ROOT / "src/main/resources"
            report = CONVERTER.generate(CONVERTER.JAVA, source, stage)
            catalog = read_json(stage / report["catalog"])
            self.assertEqual(report["recipe_types"], {
                "sgjourney:crystallizing": 18,
                "sgjourney:advanced_crystallizing": 6,
                "sgjourney:naquadah_liquidizing": 1,
                "sgjourney:naquadah_heavy_liquidizing": 1,
            })
            self.assertFalse(report["runtime_available"])
            self.assertFalse((stage / "data").exists())
            originals = source / "data/sgjourney/recipe"
            for identifier, recipe in catalog["recipes"].items():
                _, path = identifier.split(":", 1)
                self.assertEqual(recipe["data"], read_json(originals / f"{path}.json"))
            heavy = catalog["types"]["sgjourney:naquadah_heavy_liquidizing"]
            self.assertEqual(heavy["fields"]["output_fluid"]["default"], {
                "id": "sgjourney:heavy_liquid_naquadah", "amount": 200,
            })
            depletable = catalog["ingredient_codecs"]["CrystallizingIngredient.DEPLETABLE_CODEC"]
            self.assertTrue(depletable["deplete"]["default"])
            self.assertEqual(report["recipes"], len(catalog["recipes"]))

    def test_rebase_picks_up_new_recipe_serializer_and_java_default(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            java = root / "java"
            original = CONVERTER.JAVA
            shutil.copytree(original / "common/recipe", java / "common/recipe")
            for relative in ("StargateJourney.java", "common/init/FluidInit.java", "common/init/RecipeTypeInit.java"):
                destination = java / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original / relative, destination)
            file = java / "common/init/RecipeTypeInit.java"
            file.write_text(
                file.read_text(encoding="utf-8-sig").replace(
                    'SERIALIZERS.register("naquadah_heavy_liquidizing"',
                    'SERIALIZERS.register("new_heavy_serializer"',
                ),
                encoding="utf-8",
            )
            file = java / "common/recipe/LiquidizingRecipe.java"
            file.write_text(
                file.read_text(encoding="utf-8-sig").replace(
                    "FluidInit.HEAVY_LIQUID_NAQUADAH_SOURCE.get(), 200",
                    "FluidInit.HEAVY_LIQUID_NAQUADAH_SOURCE.get(), 275",
                ),
                encoding="utf-8",
            )
            path = root / "resources/data/sgjourney/recipe/a_fresh_path/fuel.json"
            recipe = {
                "type": "sgjourney:new_heavy_serializer",
                "ingredient": {"item": "sgjourney:pure_naquadah"},
                "neoforge:conditions": [{"type": "neoforge:true"}],
            }
            write_json(path, recipe)
            report = CONVERTER.generate(java, root / "resources", root / "stage")
            catalog = read_json(root / "stage" / report["catalog"])
            type_id = "sgjourney:naquadah_heavy_liquidizing"
            self.assertEqual(catalog["recipes"]["sgjourney:a_fresh_path/fuel"], {
                "recipe_type": type_id, "data": recipe,
            })
            self.assertEqual(catalog["types"][type_id]["fields"]["output_fluid"]["default"]["amount"], 275)

    def test_incomplete_ingredient_fails_with_resource_and_field(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "resources"
            original = CONVERTER.ROOT / "src/main/resources/data/sgjourney/recipe/crystallizing/energy_crystal.json"
            recipe = read_json(original)
            recipe["primary_ingredient"].pop("amount")
            write_json(source / "data/sgjourney/recipe/new_crystal.json", recipe)
            with self.assertRaisesRegex(ValueError, r"sgjourney:new_crystal\.primary_ingredient:.*amount"):
                CONVERTER.generate(CONVERTER.JAVA, source, root / "stage")

    def test_liquidizer_stage_exposes_only_the_two_runtime_recipes(self):
        with TemporaryDirectory() as directory:
            stage = Path(directory)
            source = CONVERTER.ROOT / "src/main/resources"
            report = {"machine_recipes": CONVERTER.generate(CONVERTER.JAVA, source, stage)}
            CONVERTER.stage_liquidizers(CONVERTER.JAVA, source, stage, report)
            recipes = stage / "data/sgjourney/recipe"
            self.assertEqual(len(list(recipes.rglob("*.json"))), 2)
            self.assertTrue(report["machine_recipes"]["runtime_available"])
            self.assertEqual(report["machine_recipes"]["deferred_recipe_types"], [
                "sgjourney:advanced_crystallizing", "sgjourney:crystallizing",
            ])
            menus = stage / "data/sgjourney/horizon/menu"
            for block in ("naquadah_liquidizer", "heavy_naquadah_liquidizer"):
                self.assertEqual(read_json(menus / f"{block}.json"), {"slots": 6, "data_slots": 252})

    def test_crystallizers_stage_original_variants_and_preserve_output_components(self):
        with TemporaryDirectory() as directory:
            stage = Path(directory)
            source = CONVERTER.ROOT / "src/main/resources"
            report = {"machine_recipes": CONVERTER.generate(CONVERTER.JAVA, source, stage)}
            definitions = stage / "data/sgjourney/horizon/block"
            write_json(definitions / "crystallizer.json", {"template": "minecraft:stone"})
            write_json(definitions / "advanced_crystallizer.json", {
                "template": "minecraft:white_glazed_terracotta",
                "state_properties": {"facing": {"type": "enum", "values": ["north", "east", "south", "west"]}},
            })
            CONVERTER.stage_liquidizers(CONVERTER.JAVA, source, stage, report)
            CONVERTER.stage_crystallizers(CONVERTER.JAVA, source, stage, report)
            state = report["machine_recipes"]
            self.assertEqual(state["deferred_recipe_types"], [])
            self.assertEqual(len(state["runtime_recipes"]), 26)
            recipe = "data/sgjourney/recipe/crystallizing/milky_way_upgrade_crystal.json"
            self.assertEqual(read_json(stage / recipe), read_json(source / recipe))
            for block in ("crystallizer", "advanced_crystallizer"):
                menu = read_json(stage / "data/sgjourney/horizon/menu" / f"{block}.json")
                self.assertEqual(menu, {"slots": 7, "data_slots": 252})
                model = f"assets/sgjourney/blockstates/{block}.json"
                self.assertEqual(read_json(stage / model), read_json(source / model))
                definition = read_json(definitions / f"{block}.json")
                self.assertEqual(definition["default_state"], {"facing": "north"})
                self.assertEqual("facing" in definition["state_properties"], block == "crystallizer")
            self.assertEqual(state["tank_control_anchors"], {"liquidizers": [62, 17], "crystallizers": [71, 17]})
            self.assertEqual(
                [(control["tank"], control["button_id"], control["button_rect"])
                 for control in state["tank_controls"]["liquidizers"]],
                [("input", 0, [52, 60, 10, 10]), ("output", 1, [78, 60, 10, 10])],
            )
            self.assertEqual(state["tank_controls"]["crystallizers"][0]["button_rect"], [52, 16, 10, 10])
            self.assertEqual(
                (stage / "assets/sgjourney/textures/gui/widgets.png").read_bytes(),
                (source / "assets/sgjourney/textures/gui/widgets.png").read_bytes(),
            )
            for module, backgrounds in (
                ("machines_generated.rs", ("naquadah_liquidizer_gui", "heavy_naquadah_liquidizer_gui")),
                ("crystallizers_generated.rs", ("crystallizer_gui", "advanced_crystallizer_gui")),
            ):
                generated = (stage / "src" / module).read_text(encoding="utf-8")
                self.assertIn('button_sprite: "sgjourney:gui/widgets"', generated)
                for background in backgrounds:
                    self.assertIn(f'texture: "sgjourney:gui/{background}"', generated)
                    self.assertTrue((stage / f"assets/sgjourney/textures/gui/{background}.png").is_file())


if __name__ == "__main__":
    unittest.main()
