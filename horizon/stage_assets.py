"""Copy original sound and translation assets into a Horizon pack."""

import json
import re
from pathlib import Path
from shutil import copyfile


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def structure_source(path):
    """Read upstream worldgen JSON with the source pack's whole-line comments."""
    import re
    return json.loads(re.sub(r"^[ \t]*//[^\r\n]*", "", path.read_text(encoding="utf-8-sig"), flags=re.M))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def stage_translations(assets, pack, keys, *, all_languages=False):
    keys = sorted(set(keys))
    languages = sorted((assets/"lang").glob("*.json")) if all_languages else [assets/"lang"/f"{name}.json" for name in ("en_us","cs_cz")]
    for language in languages:
        path = pack / "lang" / language.name
        names = read_json(path) if path.is_file() else {}
        original = read_json(language)
        selected = {key: original[key] for key in keys if key in original}
        if all_languages and not selected:
            continue
        names.update(selected)
        write_json(path, names)


def sound_registrations(path):
    from stage_mesh import source
    text = source(path)
    fields = re.findall(r"DeferredHolder<SoundEvent,\s*SoundEvent>\s+(\w+)\s*=", text)
    found = dict(re.findall(r'DeferredHolder<SoundEvent,\s*SoundEvent>\s+(\w+)\s*=\s*registerSoundEvent\("([^"]+)"\)\s*;', text))
    if not fields or set(found) != set(fields) or "SoundEvent.createVariableRangeEvent" not in text:
        raise ValueError("Review Java sound registration and event range")
    return {field: "sgjourney:" + name for field, name in found.items()}


def stage_sound_catalog(assets, pack, registrations):
    definitions = read_json(assets / "sounds.json")
    names = {"sgjourney:" + name for name in definitions}
    missing = set(registrations.values()) - names
    if missing:
        raise ValueError(f"Registered Java sounds missing from sounds.json: {sorted(missing)}")
    external = set()
    clips = stage_sounds(assets, pack, names, all_languages=True, external=external)
    return {"java_registrations": len(registrations), "definitions": len(definitions), "original_ogg": clips,
            "deferred_external_sound_dependencies": {
                f"{kind}/{name}": "The original definition resolves this reference from another resource namespace."
                for kind, name in sorted(external)
            }}


def stage_sounds(assets, pack, events, *, all_languages=False, external=None):
    original_catalog = read_json(assets / "sounds.json")
    catalog_path = pack / "sounds.json"
    catalog = read_json(catalog_path) if catalog_path.is_file() else {}
    clips, subtitles = set(), set()
    pending = sorted(set(events))
    visited = set()
    while pending:
        event = pending.pop()
        if event in visited:
            continue
        visited.add(event)
        namespace, name = event.split(":", 1)
        if namespace != "sgjourney":
            raise ValueError(f"Expected a Stargate Journey sound event: {event}")
        definition = original_catalog[name]
        catalog[name] = definition
        if definition.get("subtitle"):
            subtitles.add(definition["subtitle"])
        for sample in definition.get("sounds", []):
            identifier = sample["name"] if isinstance(sample, dict) else sample
            prefix, separator, suffix = identifier.partition(":")
            sample_namespace = (prefix or "minecraft") if separator else "minecraft"
            path = suffix if separator else identifier
            kind = sample.get("type", "file") if isinstance(sample, dict) else "file"
            if sample_namespace != "sgjourney":
                # The runtime resolves other namespaces from its resource packs.
                if external is not None and sample_namespace != "minecraft":
                    external.add((kind, f"{sample_namespace}:{path}"))
                continue
            if kind == "event":
                pending.append(identifier)
                continue
            clips.add(Path("sounds") / (path + ".ogg"))
    for relative in sorted(clips):
        destination = pack / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        copyfile(assets / relative, destination)
    write_json(catalog_path, catalog)
    stage_translations(assets, pack, subtitles, all_languages=all_languages)
    return len(clips)
