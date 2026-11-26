"""Stage the original datapack's banner pattern registry, tags and matching client layers."""
import json
import re
import shutil
from pathlib import Path

from stage_assets import write_json


def stage(resources, package):
    registry = resources / "data/sgjourney/banner_pattern"
    patterns, missing, tags = [], [], []
    missing_layer_sources = {}
    asset_root = resources / "assets"
    for path in sorted(registry.rglob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        namespace, image = entry["asset_id"].split(":", 1)
        if not re.fullmatch(r"[a-z0-9_.-]+", namespace) or not re.fullmatch(r"[a-z0-9_./-]+", image) or any(
                part in ("", ".", "..") for part in [namespace, *image.split("/")]):
            raise ValueError(f"Invalid upstream banner asset path {entry['asset_id']}")
        relative = path.relative_to(registry)
        write_json(package / "data/sgjourney/banner_pattern" / relative, entry)
        patterns.append("sgjourney:" + relative.with_suffix("").as_posix())
        for variant in ("banner", "shield"):
            layer = Path(namespace, "textures/entity", variant, image + ".png")
            if not (asset_root / layer).is_file():
                missing.append(layer.as_posix())
                missing_layer_sources[layer.as_posix()] = {
                    "registration": path.relative_to(resources).as_posix(), "asset_id": entry["asset_id"],
                    "required_source": (Path("assets") / layer).as_posix(),
                    "renderer_layer": f"entity/{variant}/{image}",
                    "available_variants": [v for v in ("banner", "shield") if
                        (asset_root / namespace / "textures/entity" / v / (image + ".png")).is_file()]}

                continue
            destination = package / "assets" / layer
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(asset_root / layer, destination)
    root = resources / "data/sgjourney/tags/banner_pattern"
    for path in sorted(root.rglob("*.json")):
        tag = json.loads(path.read_text(encoding="utf-8"))
        relative = path.relative_to(root)
        write_json(package / "data/sgjourney/tags/banner_pattern" / relative, tag)
        tags.append(relative.with_suffix("").as_posix())
    return {
        "patterns": patterns,
        "tags": tags,
        "deferred_original_layers": missing,
        "missing_layer_sources": missing_layer_sources,
        "client_registry_limit": {
            "patterns": patterns,
            "engine_revision": "2b77287de099c9316278ba7ac4d83590fdb7ef30",
            "loader": "horizon-client/src/banner.rs::Banners::load reads data/minecraft/banner_pattern "
                      "and constructs IDs in the minecraft namespace.",
            "renderer": "horizon-client/src/game/interface/item_draw.rs::Host::shield_texture requires a "
                        "match in the client pattern table. Banners::shield_texture then selects entity/shield/<asset>.",
            "status": "Original datapack definitions are staged. Client recognition of these namespaced IDs "
                      "is unverified on the pinned renderer.",
        },
    }
