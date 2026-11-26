"""Port the source release's BlockBlobFeature footing predicate to 26.3 block_blob."""
import json
from zipfile import ZipFile


def legacy_rock_ground(source, minecraft_jar, version):
    """Feature.isDirt/isStone test DIRT and BASE_STONE_OVERWORLD in 1.21.1."""
    with ZipFile(minecraft_jar) as archive:
        if json.loads(archive.read("version.json"))["id"] != version:
            raise ValueError(f"Expected Minecraft {version} block tags")

        def members(name, active):
            if name in active:
                raise ValueError(f"Cyclic forest rock footing tag {name}")
            ns, path = name.split(":", 1)
            rel = f"{ns}/tags/block/{path}.json"
            overlays = []
            try:
                overlays.append(json.loads(archive.read("data/"+rel)))
            except KeyError:
                pass
            if (source/rel).is_file():
                overlays.append(json.loads((source/rel).read_bytes()))
            if not overlays:
                raise ValueError(f"Missing forest rock footing tag {name}")
            rows = []
            for overlay in overlays:
                if overlay.get("replace", False):
                    rows.clear()
                rows.extend(overlay["values"])
            result = set()
            for row in rows:
                if not isinstance(row, str):
                    raise ValueError(f"Review conditional block membership of forest rock footing {name}: {row}")
                if row.startswith("#"):
                    tag = row[1:]
                    result.update(members(tag if ":" in tag else "minecraft:"+tag, active | {name}))
                else:
                    result.add(row if ":" in row else "minecraft:"+row)
            return result

        return sorted(members("minecraft:dirt", set()) | members("minecraft:base_stone_overworld", set()))
