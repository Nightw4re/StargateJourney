"""Source fidelity of the sound catalog and armor material equipment sounds."""
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest

from stage_assets import read_json, sound_registrations, stage_sound_catalog, stage_sounds, write_json

HORIZON = Path(__file__).resolve().parent
ROOT = HORIZON.parent / "src/main"
ASSETS = ROOT / "resources/assets/sgjourney"
JAVA = ROOT / "java/net/povstalec/sgjourney/common/init"
CONVERT = runpy.run_path(str(HORIZON / "stage-data.py"))


class ArmorSounds(unittest.TestCase):
    def test_complete_source_bank_and_subtitles(self):
        with TemporaryDirectory() as folder:
            pack = Path(folder)
            sounds = sound_registrations(JAVA / "SoundInit.java")
            summary = stage_sound_catalog(ASSETS, pack, sounds)
            source = read_json(ASSETS / "sounds.json")
            self.assertEqual(read_json(pack / "sounds.json"), source)
            self.assertEqual(summary["definitions"], len(source))
            samples = {sample if isinstance(sample, str) else sample["name"]
                       for event in source.values() for sample in event.get("sounds", [])
                       if isinstance(sample, str) or sample.get("type", "file") == "file"}
            clips = {Path("sounds", name.split(":", 1)[1] + ".ogg")
                     for name in samples if name.startswith("sgjourney:")}
            self.assertEqual(summary["original_ogg"], len(clips))
            self.assertEqual({p.relative_to(pack) for p in pack.rglob("*.ogg")}, clips)
            for clip in clips:
                self.assertEqual((pack / clip).read_bytes(), (ASSETS / clip).read_bytes())
            subtitles = {d["subtitle"] for d in source.values() if "subtitle" in d}
            for language in (ASSETS / "lang").glob("*.json"):
                selected = {k:v for k,v in read_json(language).items() if k in subtitles}
                if selected:
                    self.assertEqual(read_json(pack / "lang" / language.name), selected)

    def test_material_selects_registered_event_again_after_rebase(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            materials = JAVA / "ArmorMaterialInit.java"
            sounds = JAVA / "SoundInit.java"
            original = materials.read_text(encoding="utf8")
            data = {"minecraft:iron_helmet":{"minecraft:equippable":{"slot":"head"}, "minecraft:break_sound":"minecraft:entity.item.break"}}
            data["minecraft:netherite_helmet"] = {"minecraft:attribute_modifiers": [
                {"type": "minecraft:" + kind, "operation": "add_value", "id": "minecraft:armor.helmet", "slot": "head"}
                for kind in ("armor", "armor_toughness", "knockback_resistance")]}
            def sound_for(field, material_path, registrations_path):
                table = CONVERT["armor_materials"](material_path, JAVA / "ItemInit.java", sound_registrations(registrations_path))
                init = f"new ArmorItem(ArmorMaterialInit.{field}, ArmorItem.Type.HELMET,"
                return CONVERT["convert_armor"](init, table, ASSETS, out, data, False)["components"]["minecraft:equippable"]["equip_sound"]
            self.assertEqual(sound_for("TRINIUM", materials, sounds), "sgjourney:equip_naquadah_armor")
            changed = original.index("TRINIUM = register")
            materials = out / materials.name
            materials.write_text(original[:changed] + original[changed:].replace("SoundInit.EQUIP_NAQUADAH_ARMOR", "SoundInit.EQUIP_TRINIUM_ARMOR", 1))
            renamed = out / sounds.name
            renamed.write_text(sounds.read_text(encoding="utf8").replace('"equip_trinium_armor"', '"updated_trinium"'))
            self.assertEqual(sound_for("TRINIUM", materials, renamed), "sgjourney:updated_trinium")
            self.assertEqual(sound_for("JAFFA", materials, renamed), "sgjourney:equip_naquadah_armor")
            with self.assertRaisesRegex(ValueError, "updated_trinium"):
                stage_sound_catalog(ASSETS, out, sound_registrations(renamed))

    def test_sound_event_reference_is_resolved_without_treating_it_as_an_ogg(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original, pack = root / "original", root / "pack"
            definitions = {"alias":{"sounds":[{"name":"sgjourney:other","type":"event"}]},
                           "other":{"sounds":["minecraft:item/armor/equip_iron1"]}}
            write_json(original / "sounds.json", definitions)
            for language in ("en_us", "cs_cz"):
                write_json(original / "lang" / (language + ".json"), {})
            self.assertEqual(stage_sounds(original, pack, ["sgjourney:alias"]), 0)
            self.assertEqual(read_json(pack / "sounds.json"), definitions)

    def test_vanilla_shorthand_and_other_namespaces_keep_the_original_references(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            original, pack = root / "original", root / "pack"
            definitions = {"equip": {"sounds": ["item/armor/equip_iron1", ":item/armor/equip_iron2",
                {"name": "addon:suit/equip", "type": "event", "volume": 0.7}, "addon:suit/click"]}}
            write_json(original / "sounds.json", definitions)
            summary = stage_sound_catalog(original, pack, {"EQUIP_TEST": "sgjourney:equip"})
            self.assertEqual(summary["original_ogg"], 0)
            self.assertEqual(set(summary["deferred_external_sound_dependencies"]),
                             {"event/addon:suit/equip", "file/addon:suit/click"})
            self.assertEqual(read_json(pack / "sounds.json"), definitions)
