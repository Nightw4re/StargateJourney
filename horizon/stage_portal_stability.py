"""Generate the original normal and unstable event horizon sheets for both gate faces."""
import re
from PIL import Image, ImageChops, ImageDraw
from stage_mesh import source


def rules(java):
    entity=source(java/"common/block_entities/stargate/AbstractStargateEntity.java")
    model=source(java/"client/models/block_entity/WormholeModel.java")
    rng=re.search(r"if\(unstableTicks > 0\)\s*unstableTicks--;\s*else if\(isWormholeUnstable\(\) && random.nextFloat\(\) <= ([\d.]+)\)\s*unstableTicks = random.nextInt\((\d+), (\d+)\);",entity)
    if not rng or "protected Random random = new Random();" not in entity or "return unstableTicks > 0;" not in entity:
        raise ValueError("Changed Java unstable wormhole countdown")
    for side in ("FRONT","BACK"):
        if f"isUnstable ? wormhole.unstableEventHorizonTexture(ResourcepackModel.WormholeSide.{side}) : wormhole.eventHorizonTexture(ResourcepackModel.WormholeSide.{side})" not in model:
            raise ValueError("Changed Java unstable wormhole side selection")
    resources=source(java/"client/resourcepack/ResourcepackModel.java")
    if "return unstableEventHorizon != null ? unstableEventHorizon : eventHorizon;" not in resources:
        raise ValueError("Changed Java fallback for missing unstable atlas")
    chance,lo,hi=float(rng[1]),int(rng[2]),int(rng[3])
    if not 0<=chance<=1 or not 0<lo<hi:raise ValueError("Invalid Java unstable countdown range")
    return chance,lo,hi


def texture_tint(java, sheet):
    from stage_variant_styles import color_channels, decode_color
    model = source(java/"client/resourcepack/ResourcepackModel.java")
    field = re.search(r'public static final String RGBA = "([^"]+)";', model)
    fallback = re.search(r'DEFAULT_OPAQUE_RGBA = new RGBA\(([^)]+)\);', model)
    if not field or not fallback or "ColorUtil.RGBA.COLOR_CODEC.optionalFieldOf(RGBA, DEFAULT_OPAQUE_RGBA)" not in model:
        raise ValueError("Review WormholeTexture's RGBA codec")
    if field[1] not in sheet:
        parts = [v.strip() for v in fallback[1].split(",")]
        if len(parts) != 4 or not all(re.fullmatch(r"[\d.]+[fF]", v) for v in parts):
            raise ValueError("Review WormholeTexture's default RGBA constructor")
        return tuple(float(v[:-1]) for v in parts)
    values, maximum = decode_color(sheet[field[1]], color_channels(java))
    return tuple(v / maximum for v in values)


def tinted_frames(java,assets,sheet,texture_frames,*,circular=True):
    rgba=texture_tint(java,sheet)
    frames,rate=texture_frames(assets,sheet)
    mask=Image.new("L",frames[0].size)
    ImageDraw.Draw(mask).ellipse((0,0,mask.width-1,mask.height-1),fill=255)
    for i,frame in enumerate(frames):
        tinted=[ch.point(lambda v,f=scale:round(v*f)) for scale,ch in zip(rgba,frame.split())]
        if circular:
            tinted[-1]=ImageChops.multiply(mask,tinted[-1])
        frames[i]=Image.merge("RGBA",tinted)
    return frames,rate


def closing_frames(java,assets, view, side, texture_frames, timing, *, unstable=False):
    stop, alpha = timing
    surface = view.get("event_horizon_unstable", view["event_horizon"]) if unstable else view["event_horizon"]
    overlay = view["disconnect"]
    horizons, horizon_rate = tinted_frames(java,assets, surface.get(side,surface), texture_frames)
    overlays, overlay_rate = tinted_frames(java,assets, overlay.get(side,overlay), texture_frames)
    size = horizons[0].size
    result = []
    # Once the base horizon disappears both stable and unstable use the same closing overlay.
    for tick, opacity in enumerate(alpha[:stop] if unstable else alpha):
        base = horizons[int(tick * horizon_rate) % len(horizons)] if tick < stop else Image.new("RGBA", size)
        index = int(max(0, tick - stop) * overlay_rate) % len(overlays)
        cover = overlays[index].resize(size, Image.Resampling.NEAREST)
        cover.putalpha(cover.getchannel("A").point(lambda a: round(a * opacity)))
        result.append(Image.alpha_composite(base, cover))
    return result, len(overlays)


def sheets(java,assets,variant,output,prefix,texture_frames):
    chance,lo,hi=rules(java)
    lines=[f"pub const UNSTABLE_CHANCE:f32={chance};",f"pub const UNSTABLE_SPAN:[i32;2]=[{lo},{hi}];"]
    views=variant["wormhole"]
    for unstable in (False,True):
        selected = views.get("event_horizon_unstable",views["event_horizon"]) if unstable else views["event_horizon"]
        for side in ("front","back"):
            sheet=selected.get(side,selected)
            name=("unstable_" if unstable else "stable_")+side
            frames,rate=tinted_frames(java,assets,sheet,texture_frames)
            ids=[]
            for index,frame in enumerate(frames):
                sprite=f"{name}_{index}"
                frame.save(output/(sprite+".png"))
                ids.append('"sgjourney:'+prefix+'/'+sprite+'"')
            lines.extend([f"pub const {name.upper()}:&[&str]=&["+ ",".join(ids)+"];",
                          f"pub const {name.upper()}_RATE:f64={float(rate)};"])
    from stage_disconnect_timing import timeline
    timing = timeline(java, views["disconnect_ticks"])
    for side in ("front","back"):
        mixed,_ = closing_frames(java,assets,views,side,texture_frames,timing,unstable=True)
        ids=[]
        for tick,frame in enumerate(mixed):
            sprite=f"unstable_close_{side}_{tick}"
            frame.save(output/(sprite+".png"))
            ids.append('"sgjourney:'+prefix+'/'+sprite+'"')
        lines.append(f"pub const UNSTABLE_CLOSE_{side.upper()}:&[&str]=&["+ ",".join(ids)+"];")
    return "\n".join(lines)+"\n"
