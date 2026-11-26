"""Check the inherited ArmorItem modifiers of both ordinary armor and the shield emitter."""
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest

from stage_assets import sound_registrations

HORIZON = Path(__file__).resolve().parent
ROOT = HORIZON.parent / "src/main"
JAVA = ROOT / "java/net/povstalec/sgjourney/common/init"
CONVERT = runpy.run_path(str(HORIZON / "stage-data.py"))


class ArmorAttributes(unittest.TestCase):
    def test_original_material_and_rebased_passive_shield_values(self):
        registry = JAVA / "ArmorMaterialInit.java"
        sounds = sound_registrations(JAVA / "SoundInit.java")
        reference = {"minecraft:iron_chestplate": {
            "minecraft:equippable":{"slot":"chest"}, "minecraft:break_sound":"minecraft:entity.item.break"},
            "minecraft:netherite_chestplate":{"minecraft:attribute_modifiers":[
                {"type": "minecraft:" + name, "id":"minecraft:armor.chestplate", "slot":"chest", "operation":"add_value"}
                for name in ("armor", "armor_toughness", "knockback_resistance")]}}
        with TemporaryDirectory() as folder:
            out = Path(folder)
            def components(item_class, material, source):
                init = f"new {item_class}(ArmorMaterialInit.{material}, ArmorItem.Type.CHESTPLATE,"
                materials = CONVERT["armor_materials"](source, JAVA / "ItemInit.java", sounds)
                return CONVERT["convert_armor"](init, materials, ROOT / "resources/assets/sgjourney", out, reference, False)["components"]
            def amounts(info):
                rows = info["minecraft:attribute_modifiers"]
                self.assertEqual({(r["id"], r["slot"], r["operation"]) for r in rows},
                                 {("minecraft:armor.chestplate", "chest", "add_value")})
                return {r["type"].split(":")[1]:r["amount"] for r in rows}
            shield = components("PersonalShieldItem", "PERSONAL_SHIELD", registry)
            self.assertEqual(amounts(shield), {"armor":8, "armor_toughness":2})
            self.assertNotIn("minecraft:max_damage", shield)
            self.assertNotIn("minecraft:enchantable", shield)
            self.assertEqual(amounts(components("ArmorItem", "JAFFA", registry)), {"armor":7, "armor_toughness":0})
            self.assertEqual(amounts(components("ArmorItem", "NAQUADAH", registry)),
                             {"armor":8, "armor_toughness":3, "knockback_resistance":0.2})
            before, shield_source = registry.read_text(encoding="utf8").split("PERSONAL_SHIELD = register", 1)
            changed = out / registry.name
            changed.write_text(before + "PERSONAL_SHIELD = register" + shield_source.replace("CHESTPLATE, 8", "CHESTPLATE, 5")
                               .replace("2.0F, 0.0F", "4.0F, 0.3F"))
            self.assertEqual(amounts(components("PersonalShieldItem", "PERSONAL_SHIELD", changed)),
                             {"armor":5, "armor_toughness":4, "knockback_resistance":0.3})
