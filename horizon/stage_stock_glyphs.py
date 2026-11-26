"""Publish the precise stock client variants consumed by Java's defaultVariant branches."""
import json
import shutil
from stage_gate_defaults import stock_path
from stage_mesh import source
from stage_universe_glyphs import style_layout


def records(java, assets, stage, kind, has_reverse):
    model=source(java/f"client/models/block_entity/{kind}StargateModel.java")
    chosen=f"return ClientStargateVariants.get{kind}StargateVariant(stargateVariant.clientVariant());"
    stock=f"return ClientStargateVariants.get{kind}StargateVariant(stargate.defaultVariant());"
    if "if(stargateVariant.isFound())" not in model or chosen not in model or stock not in model or model.index(chosen)>model.index(stock):
        raise ValueError("Review Java stock/registered glyph precedence for "+kind)
    order,_=style_layout(java,kind)
    entries=[]
    for reverse in ([False,True] if has_reverse else [False]):
        path=stock_path(java,assets,kind,reverse)
        dst=stage/"assets"/path.relative_to(assets.parent)
        dst.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(path,dst)
        value=json.dumps(json.loads(path.read_bytes()),separators=(",",":"))
        key=f"{assets.name}:{path.parent.name}/{path.stem}"
        entries.append("("+json.dumps(key)+","+json.dumps(value)+",&"+json.dumps(order)+")")
    return "&["+ ",".join(entries)+"]"


def remaining(block):
    # native_draw_quad builds four UV corners from one rectangle and applies RGB tint.
    quad = " horizon-client/src/game/modding/native_block_entity_draw.rs::native_draw_quad accepts a UV rectangle and RGB tint."
    atlas = " Hooks::sprite_source supplies atlas source descriptors. Hooks::resource_reload runs after stitching."
    if block in ("classic_stargate","pegasus_stargate","andromeda_stargate"):
        return "Client pack overrides support permanent glyph bindings, original opaque/transparent symbol colors and glow, and the stitched atlas for unlit chevron faces with rectangular UVs. New four-corner ring UV materials and partial vertex alpha still require renderer support."+quad
    if block=="tollan_stargate":
        return "Tollan's static casing and unlit chevrons use their original stitched atlas, with the chevron UVs from Java. The engaged material and wormhole are still baked. Arbitrary replacements for those textures require pre-stitch pixels."+atlas
    return "The original Universe animation is converted. Arbitrary pack replacements for its baked ring textures, four-corner UV glyph art and wormhole sheets require access to winning image bytes before atlas stitching."+atlas+quad
