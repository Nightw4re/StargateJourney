"""Bake both texture programs selected by the original WormholeModel.renderKawoosh."""
import json

from stage_mesh import source
from stage_portal_stability import tinted_frames


def opening_sheets(java, assets, view, output, prefix, texture_frames):
    loader = source(java / "client/resourcepack/ResourcepackModel.java")
    model = source(java / "client/models/block_entity/WormholeModel.java")
    for expected in ("return kawoosh != null ? kawoosh : eventHorizon;",
                     "return getWormholeTexture(kawoosh(), side);",
                     "return side == WormholeSide.FRONT ? eventHorizon.left().get().front() : eventHorizon.left().get().back();",
                     "return eventHorizon.right().get();", "int xOffset = frame / rows;",
                     "return (float) (xOffset % columns) / columns;", "return (float) (frame % rows) / rows;"):
        if expected not in loader:
            raise ValueError("Review Java opening-surface texture selection")
    selected = view.get("kawoosh", view["event_horizon"])
    if ("front" in selected) != ("back" in selected):
        raise ValueError("Incomplete front/back opening texture")
    programs = []
    for side in ("front", "back"):
        if f"wormhole.kawooshTexture(ResourcepackModel.WormholeSide.{side.upper()})" not in model:
            raise ValueError("Review Java opening-surface render side")
        sheet = selected.get(side, selected)
        frames, rate = tinted_frames(java,assets, sheet, texture_frames, circular=False)
        ids = []
        for i, image in enumerate(frames):
            name = f"kawoosh_{side}_{i}"
            image.save(output / (name + ".png"))
            ids.append("sgjourney:" + prefix + "/" + name)
        programs.append((ids, rate))
    values = ", ".join(f"(&{json.dumps(ids)}, {float(rate)})" for ids, rate in programs)
    return f"pub const KAWOOSH: [(&[&str], f64); 2] = [{values}];", len(programs[0][0])
