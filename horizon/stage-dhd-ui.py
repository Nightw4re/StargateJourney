"""Stage Horizon's DHD panels from the original Java widgets and textures."""

import argparse
import json
import re
from pathlib import Path
from shutil import copyfile

from PIL import Image

from stage_assets import read_json, stage_sounds, stage_translations, write_json
from stage_dhd_crystals import stage_crystals
from stage_call_forwarding import stage as stage_call_forwarding

THEMES = (
    ("MilkyWay", "milky_way", "Milky Way DHD"),
    ("Classic", "classic", "Classic DHD"),
    ("Pegasus", "pegasus", "Pegasus DHD"),
    ("Andromeda", "andromeda", "Andromeda DHD"),
    ("Universe", "universe", "Universe DHD"),
)


def match(pattern, text):
    result = re.search(pattern, text)
    if result is None:
        raise ValueError(f"Expected Java source matching {pattern}")
    return result


def source(path):
    return path.read_text(encoding="utf-8-sig")


def float_array(values):
    return "[" + ", ".join(repr(float(value)) for value in values) + "]"


def parse_buttons(generic):
    positions = {
        name: tuple(map(int, values))
        for name, *values in re.findall(
            r"\b(INNER|OUTER)\((\d+),\s*(\d+),\s*(\d+),\s*(\d+)\)", generic
        )
    }
    offsets = {
        name: int(value)
        for name, value in re.findall(r"int ([A-Z_]+_Y_OFFSET_\d+) = (\d+);", generic)
    }
    inner_angle = re.search(
        r"return \(\(symbol\s*-\s*(\d+)\)\s*%\s*totalButtons\)\s*\*\s*angle\s*\+\s*(\d+);",
        generic,
    )
    if inner_angle is None:
        match(r"return \(symbol\s*%\s*totalButtons\)\s*\*\s*angle;", generic)
    inner_index_offset, inner_angle_offset = map(int, inner_angle.groups()) if inner_angle else (0, 0)
    rows = []
    atlas_right_edges = {}
    definitions = re.findall(r"\bBUTTON_(\d+)\(([^\n]+)\)[,;]", generic)
    for index, args in definitions:
        index = int(index)
        if index != len(rows):
            raise ValueError("DHD button indexes are not contiguous")
        texture_x, texture_y, w, h, glyph_dx, glyph_dy, pos, x, y = args.split(", ")
        dx, dy, width, height = map(int, (x, y, w, h))
        if texture_x.isdecimal():
            sx = int(texture_x)
        else:
            previous = int(match(r"^BUTTON_(\d+)\.xEnd\(\)$", texture_x)[1])
            sx = atlas_right_edges[previous]
        atlas_right_edges[index] = sx + width
        sy = offsets[texture_y]
        ring = pos.split(".")[-1]
        count, glyph_size, inner, outer = positions[ring]
        spacing = 360.0 / count
        if ring == "INNER":
            angle = (index - inner_index_offset) % count * spacing + inner_angle_offset
        else:
            angle = index % count * spacing
        glyph = (
            dx + width / 2 + float(glyph_dx.removesuffix("F")) - glyph_size / 2,
            dy + height / 2 + float(glyph_dy.removesuffix("F")) - glyph_size / 2,
            glyph_size,
            glyph_size,
        )
        rows.append((
            [dx, dy, width, height], [sx, sy, width, height],
            glyph, angle, spacing / 2, [inner * inner, outer * outer],
        ))
    if len(rows) != sum(position[0] for position in positions.values()):
        raise ValueError("Incomplete DHD button set")
    return rows


def fits(rect, size):
    x, y, width, height = rect
    return 0 <= x and 0 <= y and x + width <= size[0] and y + height <= size[1]


def stage_texture(assets, output_assets, location):
    src = assets / location
    dst = output_assets / location
    dst.parent.mkdir(parents=True, exist_ok=True)
    copyfile(src, dst)
    with Image.open(src) as image:
        return "sgjourney:" + Path(location).with_suffix("").as_posix().removeprefix("textures/"), image.size


def texture_locations(text):
    return re.findall(r'sgjourneyLocation\("(textures/gui/dhd/[^"]+\.png)"\)', text)


def config_flag(config, key):
    return match(rf'"client\.{re.escape(key)}",\s*(true|false),', config)[1]


def dhd_sound_events(java, prefix):
    block_entity = source(java / f"common/block_entities/dhd/{prefix}DHDEntity.java")
    registry = source(java / "common/init/SoundInit.java")
    events = []
    for method in ("getPressSound", "getEnterSound"):
        binding = match(rf"{method}\(\)\s*\{{\s*return SoundInit\.(\w+)\.get\(\);", block_entity)[1]
        event = match(rf'\b{binding}\s*=\s*registerSoundEvent\("([^"]+)"\);', registry)[1]
        events.append(f"sgjourney:{event}")
    return events


def dhd_sound_levels(java):
    block_entity = source(java / "common/block_entities/dhd/AbstractDHDEntity.java")
    code = []
    for action in ("Press", "Enter"):
        volume, pitch = map(float, match(
            rf"level.playSound\(null, this.getBlockPos\(\), get{action}Sound\(\), SoundSource.BLOCKS,\s*"
            r"([\d.]+)F,\s*([\d.]+)F\);", block_entity,
        ).groups())
        code.append(f"pub(crate) const DHD_{action.upper()}_VOLUME: f32 = {volume!r};\n")
        code.append(f"pub(crate) const DHD_{action.upper()}_PITCH: f32 = {pitch!r};\n")
    return "".join(code)


def stage_theme(java, assets, output_assets, panel_size, buttons, regions, radius, config, prefix, key, title, sounds):
    screen = source(java / f"client/screens/dhd/{prefix}DHDScreen.java")
    symbol = source(java / f"client/widgets/dhd/{prefix}DHDSymbolButton.java")
    center = source(java / f"client/widgets/dhd/{prefix}DHDBigButton.java")
    bg_file, = texture_locations(screen)
    button_file, overlay_file = texture_locations(symbol)
    center_file, = texture_locations(center)
    x, y = map(int, match(
        rf"new {prefix}DHDBigButton\.Dialing\(leftPos \+ (\d+), topPos \+ (\d+),", screen
    ).groups())
    center_dst = [x, y, radius * 2, radius * 2]
    choice=match(r"int getSymbol\(\)\s*\{\s*return ClientDHDConfig\.(\w+)\.get\(\) \? (canonSymbol|symbol) : (canonSymbol|symbol);",symbol)
    if choice[2]==choice[3]:raise ValueError(f"Changed {prefix} DHD layout branches")
    layout=choice_spec(java,assets,output_assets,config,choice[1])
    canon = list(map(int, match(r"CANON_SYMBOLS\s*=\s*\{([^}]+)\}", symbol)[1].split(",")))
    number_of_widgets = int(match(r"for\(int i = 0; i < (\d+); i\+\+\)", screen)[1])
    if sorted(canon) != list(range(len(buttons))) or number_of_widgets != len(buttons):
        raise ValueError(f"Incompatible {prefix} DHD widget count or canonical layout")
    colors = re.findall(r"new ColorUtil\.RGBA\((\d+),\s*(\d+),\s*(\d+)\)", symbol)
    hover, normal, engaged = [
        0xff000000 | int(r) << 16 | int(g) << 8 | int(b) for r, g, b in colors
    ]
    background, bg_size = stage_texture(assets, output_assets, bg_file)
    atlas, atlas_size = stage_texture(assets, output_assets, button_file)
    overlay, overlay_size = stage_texture(assets, output_assets, overlay_file)
    center_texture, center_size = stage_texture(assets, output_assets, center_file)
    if (not fits([0, 0, *panel_size], bg_size) or not fits(center_dst, panel_size)
            or not fits([0, 0, 2 * radius, 8 * radius], center_size)
            or any(not fits(dst, panel_size) or not fits(src, atlas_size)
                   or not fits(src, overlay_size) for dst, src, *_ in buttons)):
        raise ValueError(f"{prefix} DHD texture region is out of bounds")
    return f"""
Theme {{
    block: "sgjourney:{key}_dhd",
    key: "{key}",
    title: "{title}",
    background: "{background}",
    buttons: "{atlas}",
    overlay: "{overlay}",
    center: "{center_texture}",
    center_dst: {float_array(center_dst)},
    canon_symbols: &{canon},
    regions: &{regions},
    normal_glyph_color: 0x{normal:08x},
    engaged_glyph_color: 0x{engaged:08x},
    hover_color: 0x{hover:08x},
    layout: {layout}, canon_when_enabled:{str(choice[2]=="canonSymbol").lower()},
    press_sound: "{sounds[0]}",
    enter_sound: "{sounds[1]}",
}},
"""


def stage_glyph_atlas(assets, output_assets, count, atlas_key, origin_id, symbols_id, dimension, shared=False, aliases=None):
    definitions = assets / "sgjourney"
    origin = json.loads(source(definitions / "point_of_origin" / (origin_id + ".json")))
    symbols = json.loads(source(definitions / "symbols" / (symbols_id + ".json")))
    refs=symbols["textures"]
    aliases=aliases or {}
    if shared:
        from stage_client_symbols import shared_record
        common=shared_record(assets.parent,symbols)
        if not common:return ""
        textures=[aliases.get(ref,ref) for ref in common["textures"]]
        if textures[:count-1]==[aliases.get(ref,ref) for ref in refs[:count-1]]:return ""
        refs=textures
        atlas_key+="_shared"
    textures = [origin["texture"], *refs][:count]
    textures = [aliases.get(ref,ref) for ref in textures]
    if len(textures) != count:
        raise ValueError(f"DHD glyph set {symbols_id} provides {len(textures)} of {count} required symbols")
    glyphs = []
    for texture in textures:
        namespace, path = texture.split(":", 1)
        if namespace != "sgjourney":
            raise ValueError(f"Unsupported DHD glyph namespace {namespace}")
        with Image.open(assets / "textures" / f"{path}.png") as image:
            glyphs.append(image.convert("RGBA"))
    # Keep each original pixel and a transparent border between neighboring glyphs.
    cell_width = max(image.width for image in glyphs) + 2
    cell_height = max(image.height for image in glyphs) + 2
    columns = 8
    atlas = Image.new("RGBA", (columns * cell_width, ((count + columns - 1) // columns) * cell_height))
    rects = []
    for symbol, image in enumerate(glyphs):
        x, y = (symbol % columns) * cell_width + 1, (symbol // columns) * cell_height + 1
        atlas.paste(image, (x, y))
        rects.append(float_array([x, y, image.width, image.height]))
    name = f"gui/dhd/horizon_glyphs_{atlas_key}"
    destination = output_assets / "textures" / f"{name}.png"
    destination.parent.mkdir(parents=True, exist_ok=True)
    atlas.save(destination)
    return (
        f'    GlyphSet {{ dimension: "{dimension}", origin: "sgjourney:{origin_id}", symbols: "sgjourney:{symbols_id}", atlas: "sgjourney:{name}", rects: &[\n        '
        + ",\n        ".join(rects) + ",\n    ] },\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    main_source = Path(__file__).resolve().parents[1] / "src/main"
    crystals = generate(main_source, args.stage)
    if args.report:
        report = read_json(args.report)
        report["dhd_crystals"] = crystals
        write_json(args.report, report)


def choice_spec(java,assets,pack,config,key):
    setting=match(r'"client\.'+re.escape(key)+r'",\s*(true|false),\s*"([^"]+)"',config)
    default=setting[1]=="true"
    screen=source(java/"client/screens/config/ConfigScreenClientDHD.java")
    choice=match(r'BooleanConfigEntry\(Component.translatable\("([^"]+)"\), this.width, ClientDHDConfig\.'+re.escape(key)+r',\s*Component.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.\w+\), Component.translatable\("([^"]+)"\)',screen)
    binding=source(java/"client/screens/config/ConfigList.java")
    if "CycleButton.booleanBuilder(trueComponent, falseComponent)" not in binding:
        raise ValueError("Changed Java boolean display names")
    stage_translations(assets,pack,choice.groups())
    return f"({json.dumps(key)},{json.dumps(choice[1])},{json.dumps(list(choice.groups()[1:]))},{0 if default else 1},{json.dumps(setting[2])})"


def button_view(java,assets,pack):
    widget=source(java/"client/widgets/dhd/DHDSymbolButton.java")
    branch=match(r"if\(ClientDHDConfig\.(\w+)\.get\(\) (==|!=) SGJourneyContainerScreen\.isShiftDown\(\)\)\s*render(Number|Symbol)\([^;]+;\s*else\s*render(Number|Symbol)\(",widget)
    key,operator,when_true,when_false=branch.groups()
    if when_true==when_false:raise ValueError("Changed DHD glyph/number branches")
    if when_true=="Number":operator={"==":"!=","!=":"=="}[operator]
    setting=choice_spec(java,assets,pack,source(java/"common/config/ClientDHDConfig.java"),key)
    panel=source(java/"client/screens/dhd/AbstractDHDScreen.java")
    help=match(r'ClientDHDConfig\.'+re.escape(key)+r'\.get\(\) \? (\w+) : (\w+), imageWidth',panel)
    keys=[match(r'\b'+v+r' = Component.translatable\("([^"]+)"\)',panel)[1] for v in help.groups()]
    stage_translations(assets,pack,keys)
    return (f"pub(crate) const BUTTON_VIEW:(&str,&str,[&str;2],usize,&str)={setting};\n"
            +f"pub(super) const BUTTON_HELP:[&str;2]={json.dumps(keys)};\n"
            +f"pub(super) fn show_button_glyphs(configured:bool,shift:bool)->bool{{configured {operator} shift}}\n")

def generate(main_source, stage):
    java = main_source / "java/net/povstalec/sgjourney"
    assets = main_source / "resources/assets/sgjourney"
    output_assets = stage / "assets/sgjourney"
    panels = source(java / "client/screens/dhd/AbstractDHDScreen.java")
    size = [int(match(rf"this.image{dim} = (\d+);", panels)[1]) for dim in ("Width", "Height")]
    widget_dir = java / "client/widgets/dhd"
    generic = source(widget_dir / "GenericDHDSymbolButton.java")
    center = source(widget_dir / "DHDBigButton.java")
    radius = int(match(r"int RADIUS = (\d+);", center)[1])
    config = source(java / "common/config/ClientDHDConfig.java")
    buttons = parse_buttons(generic)
    andromeda = parse_buttons(source(widget_dir / "AndromedaDHDSymbolButton.java"))
    count = max(len(buttons), len(andromeda))
    themes = []
    events = []
    for prefix, key, title in THEMES:
        sounds = dhd_sound_events(java, prefix)
        regions, rows = ("ANDROMEDA_REGIONS", andromeda) if key == "andromeda" else ("DEFAULT_REGIONS", buttons)
        themes.append(stage_theme(java, assets, output_assets, size, rows, regions, radius, config, prefix, key, title, sounds))
        events.extend(sounds)
    clip_count = stage_sounds(assets, output_assets, events)
    stage_translations(assets, output_assets, re.findall(
        r'Component\.translatable\("(tooltip\.sgjourney\.[^"]+)"\)', panels + center
    ))
    arrays = []
    for name, rows in (("DEFAULT_REGIONS", buttons), ("ANDROMEDA_REGIONS", andromeda)):
        array = "\n".join(
            f"    Button {{ dst: {float_array(dst)}, src: {float_array(src)}, "
            f"glyph: {float_array(glyph)}, angle: {angle!r}, half_angle: {half!r}, "
            f"radius_squared: {float_array(radii)} }},"
            for dst, src, glyph, angle, half, radii in rows
        )
        arrays.append(f"const {name}: [Button; {len(rows)}] = [\n{array}\n];\n")
    from stage_symbol_textures import texture_aliases
    aliases=texture_aliases(java,assets.parent)
    atlas_data=[]
    common_data=[]
    def register_set(atlas,origin,symbols,dimension):
        for shared,table in ((False,atlas_data),(True,common_data)):
            table.append(stage_glyph_atlas(assets,output_assets,count,atlas,origin,symbols,dimension,shared,aliases))
    register_set("fallback","tauri","galaxy_milky_way","")
    # The namespace and nested path of each space-location registry entry form
    # its dimension ID. Keep different namespaces with the same path distinct.
    data = main_source / "resources/data"
    for path in sorted(data.glob("*/sgjourney/space_location/**/*.json")):
        namespace, _, _, *parts = path.relative_to(data).parts
        dimension_path = Path(*parts).with_suffix("").as_posix()
        location = json.loads(source(path))
        if not all(key in location for key in ("point_of_origin", "symbols")):
            continue
        origin = location["point_of_origin"].removeprefix("sgjourney:")
        symbols = location["symbols"].removeprefix("sgjourney:")
        register_set(f"{namespace}/{dimension_path}",origin,symbols,f"{namespace}:{dimension_path}")
    for family,_,_ in THEMES:
        widget=source(widget_dir/(family+"DHDSymbolButton.java"))
        for method in ("pointOfOrigin","symbols"):
            if f"return this.menu.getDHD().symbolInfo().{method}();" not in widget:
                raise ValueError(f"Changed original {family} DHD {method} source")
    entity=source(java/"common/block_entities/dhd/AbstractDHDEntity.java")
    props=match(r"symbolInfo\.loadFromCompoundTag\(tag, (\w+), (\w+)\);",entity)
    fields=[match(r'String '+field+r' = "([^"]+)";',entity)[1] for field in props.groups()]
    generated = f"""// Generated from the original Stargate Journey Java DHD widgets.
{button_view(java,assets,output_assets)}\npub(crate) const SYMBOL_FIELDS:[&str;2]={json.dumps(fields)};\npub(super) const PANEL_SIZE: [f32; 2] = {float_array(size)};
pub(super) const MAX_SYMBOL_BUTTONS: usize = {count};
{dhd_sound_levels(java)}

pub(super) struct Button {{
    pub dst: [f32; 4],
    pub src: [f32; 4],
    pub glyph: [f32; 4],
    pub angle: f64,
    pub half_angle: f64,
    pub radius_squared: [f64; 2],
}}

pub(super) struct Theme {{
    pub block: &'static str,
    pub key: &'static str,
    pub title: &'static str,
    pub background: &'static str,
    pub buttons: &'static str,
    pub overlay: &'static str,
    pub center: &'static str,
    pub center_dst: [f32; 4],
    pub canon_symbols: &'static [u8],
    pub regions: &'static [Button],
    pub normal_glyph_color: u32,
    pub engaged_glyph_color: u32,
    pub hover_color: u32,
    pub layout: (&'static str,&'static str,[&'static str;2],usize,&'static str),\n    pub canon_when_enabled: bool,
    pub press_sound: &'static str,
    pub enter_sound: &'static str,
}}

{"".join(arrays)}
pub(super) static DHD_THEMES: &[Theme] = &[
{"".join(themes)}];

pub(super) struct GlyphSet {{
    pub dimension: &'static str,
    pub origin: &'static str,
    pub symbols: &'static str,
    pub atlas: &'static str,
    pub rects: &'static [[f32; 4]],
}}

pub(super) static GLYPH_SETS: &[GlyphSet] = &[
{"".join(atlas_data)}];
pub(super) static SHARED_GLYPHS:&[GlyphSet]=&[{"".join(common_data)}];
"""
    output = stage / "src/dhd_ui_generated.rs"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(generated, encoding="utf-8")
    stage_call_forwarding(java / "common", output.with_name("call_forwarding_generated.rs"))
    print(f"DHD panels: {len(themes)} original themes, {len(buttons)}/{len(andromeda)} buttons, and {clip_count} original sound clips.")
    return stage_crystals(java, assets, stage)


if __name__ == "__main__":
    main()
