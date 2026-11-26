"""Project the registered Java sky effects onto the pinned dimension/timeline codecs."""

import copy
from pathlib import Path
import re

from stage_assets import read_json, write_json


EFFECTS = Path("net/povstalec/sgjourney/client/render/level/SGJourneyDimensionSpecialEffects.java")
CLOUD_HEIGHT = "minecraft:visual/cloud_height"
CLOUD_COLOR = "minecraft:visual/cloud_color"
SUNRISE = "minecraft:visual/sunrise_sunset_color"


def registrations(source):
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
    identifiers = dict(re.findall(r'(\w+)\s*=\s*StargateJourney\.sgjourneyLocation\("([^"]+)"\)', source))
    declarations = list(re.finditer(r"class\s+(\w+)\s+extends\s+SGJourneyDimensionSpecialEffects\b", source))
    classes = {}
    for index, match in enumerate(declarations):
        end = declarations[index + 1].start() if index + 1 < len(declarations) else len(source)
        body = source[match.end():end]
        cloud = re.search(r"super\(\s*(Float\.NaN|[+-]?\d+(?:\.\d+)?[fF]?)\s*,\s*true\s*,\s*DimensionSpecialEffects\.SkyType\.NORMAL\s*,\s*false\s*,\s*false\s*\)", body)
        renderer = re.search(r"skyRenderer\s*=\s*new\s+PlanetSkyRenderers\.(\w+)\(\)", body)
        if not cloud or not renderer:
            raise ValueError(f"Unsupported dimension sky constructor in {match[1]}")
        sunrise = re.search(r"getSunriseColor\s*\([^)]*\)\s*\{([^{}]*)\}", body)
        if "getSunriseColor" in body and (not sunrise or sunrise[1].strip() != "return null;"):
            raise ValueError(f"Unsupported sunrise calculation in {match[1]}")
        classes[match[1]] = (None if cloud[1] == "Float.NaN" else float(cloud[1].rstrip("fF")), renderer[1], bool(sunrise))
    entries = re.findall(r"event\.register\(\s*SGJourneyDimensionSpecialEffects\.(\w+)\s*,\s*new\s+SGJourneyDimensionSpecialEffects\.(\w+)\(\)\s*\)", source)
    if len(entries) != len(re.findall(r"event\.register\s*\(", source)):
        raise ValueError("Unsupported dimension sky registration")
    return {"sgjourney:" + identifiers[key]: classes[name] for key, name in entries}


def celestial_layers(java):
    """Inventory the bodies actually selected by each unmodified Java renderer."""
    source = re.sub(r"/\*.*?\*/|//[^\n]*", "", java, flags=re.S)
    matches = list(re.finditer(r"class\s+(\w+)\s+extends\s+SGJourneySkyRenderer\s*\{", source))
    result = {}
    for index, match in enumerate(matches):
        body = source[match.end():matches[index + 1].start() if index + 1 < len(matches) else len(source)]
        seed = re.search(r"super\(\s*(-?\d+)L\s*,\s*(\d+)\s*\)", body)
        render = re.search(r"void\s+renderCelestials\s*\([^)]*\)\s*\{([^{}]*)\}", body)
        if not seed or not render:
            raise ValueError(f"Unrecognized celestial geometry in {match[1]}")
        textures = dict(re.findall(r'(\w+)\s*=\s*StargateJourney.sgjourneyLocation\("([^"]+)"\)', body))
        bodies = []
        for statement in filter(None, (s.strip() for s in render[1].split(";"))):
            call = re.fullmatch(r"this\.render(Sun|Moon|BlackHole)\(tesselator,\s*modelViewMatrix,\s*(.+)\)", statement)
            if not call:
                raise ValueError(f"Unrecognized celestial draw in {match[1]}: {statement}")
            args = [value.strip() for value in call[2].split(",")]
            layer = {"kind": call[1]}
            if call[1] == "Sun":
                layer["texture"] = textures[args.pop(0)]
            layer["size"] = float(args.pop(0).rstrip("fF"))
            if call[1] == "Moon":
                if args.pop(0) != "level.getMoonPhase()":
                    raise ValueError(f"Unrecognized moon phase in {match[1]}")
            if args:
                if len(args) != 2:
                    raise ValueError(f"Unrecognized celestial axes in {match[1]}")
                def degrees(value):
                    angle = re.fullmatch(r"\(float\)\s*Math\.toRadians\(([-\d.]+)\)", value)
                    if angle:
                        return float(angle[1])
                    if float(value.rstrip("fF")) == 0:
                        return 0.0
                    raise ValueError(f"Unrecognized radian literal in {match[1]}")
                layer["rotation_degrees"] = list(map(degrees, args))
            bodies.append(layer)
        result[match[1]] = {"renderer": match[1], "star_seed": int(seed[1]), "star_count": int(seed[2]), "bodies": bodies}
    return result


def no_sunrise_timeline(vanilla, output):
    tag = copy.deepcopy(read_json(vanilla / "tags/timeline/in_overworld.json"))
    day = copy.deepcopy(read_json(vanilla / "timeline/day.json"))
    if tag["values"].count("minecraft:day") != 1 or SUNRISE not in day["tracks"]:
        raise ValueError("Pinned overworld timeline no longer supplies the sunrise color")
    day["tracks"].pop(SUNRISE)
    tag["values"][tag["values"].index("minecraft:day")] = "sgjourney:day_without_sunrise"
    write_json(output / "timeline/day_without_sunrise.json", day)
    write_json(output / "tags/timeline/no_sunrise.json", tag)


def apply_skies(source, prepared, data, definitions, converted, report):
    skies = registrations((source.parents[1] / "java" / EFFECTS).read_text(encoding="utf-8"))
    vanilla = prepared / "data/minecraft"
    overworld = read_json(vanilla / "dimension_type/overworld.json")["attributes"]
    source_renderers = celestial_layers((source.parents[1] / "java" / EFFECTS.with_name("PlanetSkyRenderers.java")).read_text(encoding="utf-8"))
    applied = {}
    for name, original in definitions.items():
        effect = original.get("effects", "minecraft:overworld")
        if effect.startswith("minecraft:"):
            continue
        if effect not in skies:
            raise ValueError(f"{name} uses unrecognized Java sky effect {effect}")
        cloud, renderer, no_sunrise = skies[effect]
        dimension = converted[name]
        attributes = dimension["attributes"]
        if cloud is None:
            attributes[CLOUD_COLOR] = "#00ffffff"
        else:
            # Java 1.21 LevelRenderer.renderClouds adds 0.33 to the effect's height.
            attributes[CLOUD_HEIGHT] = round(cloud + 0.33, 6)
            attributes[CLOUD_COLOR] = overworld[CLOUD_COLOR]
        if no_sunrise:
            if dimension["timelines"] != "#minecraft:in_overworld":
                raise ValueError(f"Unknown sunrise timeline for {name}")
            no_sunrise_timeline(vanilla, data / "sgjourney")
            dimension["timelines"] = "#sgjourney:no_sunrise"
            attributes[SUNRISE] = "#00000000"
        applied[name] = {"effect": effect, "cloud_height": attributes.get(CLOUD_HEIGHT),
                         "suppress_sunrise": no_sunrise, "celestial": source_renderers[renderer]}
    if applied:
        report["celestial_renderer_api"] = (
            "SGJourneyDimensionSpecialEffects.renderSky replaces the sky and returns true. "
            "Pinned Horizon 2b77287 exposes noncancellable render_level_stage starting at AfterSky. "
            "WorldRenderView supplies camera position, partial tick and game time. The mod API "
            "does not expose a replacement sky pass with projection and sky fog controls. "
            "The optional OptiFine pack layer maps Dim::Extra to overworld world0 "
            "(game/interface/custom_sky.rs::custom_sky_frame). Polytone pack_environments "
            "(game/runtime/resource_tables.rs) loads attribute overlays for overworld, "
            "the_nether and the_end only; it cannot replace the registered custom dimension skies."
        )
    report["dimension_sky_effects"] = applied
