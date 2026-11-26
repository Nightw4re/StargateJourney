"""Read the vanilla emissive-state rules used by Java's ZPM Hub renderer."""
import hashlib
import re

from stage_mesh import source


def source_release(root, expected):
    manifest = (root / "META-INF/MANIFEST.MF").read_text(encoding="utf-8")
    sections = {}
    for paragraph in manifest.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in paragraph.splitlines() if ": " in line)
        if "Name" in fields:
            sections[fields["Name"]] = fields
    neoform = sections.get("net/neoforged/neoforge/versions/neoform/", {})
    release = neoform.get("Implementation-Version", "")
    if neoform.get("Specification-Version") != expected or not release.startswith(expected + "-"):
        raise ValueError(f"Expected a NeoForm source manifest for Minecraft {expected}")
    neoforge = sections.get("net/neoforged/neoforge/internal/versions/neoforge/", {})
    return {"minecraft": expected, "neoform": release, "neoforge": neoforge.get("Implementation-Version")}


def rules(root):
    files = {
        "blocks": "world/level/block/Blocks.java",
        "behavior": "world/level/block/state/BlockBehaviour.java",
        "sensor": "world/level/block/SculkSensorBlock.java",
        "properties": "world/level/block/state/properties/BlockStateProperties.java",
        "phase": "world/level/block/state/properties/SculkSensorPhase.java",
        "renderer": "client/renderer/LevelRenderer.java",
    }
    paths = {key: root / "net/minecraft" / path for key, path in files.items()}
    java = {key: source(path) for key, path in paths.items()}

    def require(pattern, text):
        match = re.search(pattern, text)
        if not match:
            raise ValueError(f"Review the original vanilla ZPM light source: {pattern}")
        return match

    renderer = require(r"int getLightColor\(BlockAndTintGetter (\w+), BlockState (\w+), BlockPos (\w+)\)\s*\{",
                       java["renderer"])
    level, state, pos = renderer.groups()
    full = require(rf"^\s*if\s*\({state}\.emissiveRendering\({level},\s*{pos}\)\)\s*\{{\s*return (\d+);",
                   java["renderer"][renderer.end():])[1]
    require(r"blockbehaviour\$properties\.emissiveRendering\s*=\s*blockbehaviour\$properties1\.emissiveRendering;",
            java["behavior"].split("Properties ofLegacyCopy(", 1)[-1].split("return blockbehaviour$properties;", 1)[0])
    require(r"SculkSensorPhase getPhase\(BlockState (\w+)\)\s*\{\s*return \1\.getValue\(PHASE\);", java["sensor"])
    key = require(r"\bPHASE\s*=\s*BlockStateProperties\.(\w+);", java["sensor"])[1]
    property_name = require(rf'\b{key}\s*=\s*EnumProperty.create\("([a-z0-9_]+)",\s*SculkSensorPhase.class\)',
                            java["properties"])[1]
    require(r"String getSerializedName\(\)\s*\{\s*return this\.name;", java["phase"])

    registrations = re.split(r'\bpublic static final Block (\w+)\s*=\s*register\(\s*"([a-z0-9_]+)"\s*,', java["blocks"])
    result, copies = {}, []
    parsed = 0
    for field, block, definition in zip(registrations[1::3], registrations[2::3], registrations[3::3]):
        definition = definition.split(";", 1)[0]
        if ".emissiveRendering(" in definition:
            parsed += 1
            if ".emissiveRendering(Blocks::always)" in definition:
                condition = None
            else:
                phase = require(r"\.emissiveRendering\(\s*\((\w+),\s*\w+,\s*\w+\)\s*->\s*"
                                r"SculkSensorBlock\.getPhase\(\1\)\s*==\s*SculkSensorPhase\.(\w+)\)", definition)[2]
                value = require(rf'\b{phase}\("([a-z0-9_]+)"\)', java["phase"])[1]
                condition = (property_name, value)
            result[field] = (f"minecraft:{block}", condition)
        else:
            copy = re.search(r"\.ofLegacyCopy\((\w+)\)", definition)
            if copy:
                copies.append((field, block, copy[1]))
    if not parsed or parsed != java["blocks"].count(".emissiveRendering("):
        raise ValueError("Review unrecognized vanilla emissiveRendering registrations")
    while True:
        additions = {field: (f"minecraft:{block}", result[parent][1])
                     for field, block, parent in copies if parent in result and field not in result}
        if not additions:
            break
        result.update(additions)
    digests = {files[key]: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in paths.items()}
    return int(full), sorted(result.values()), digests
