"""Stage block glyph sprites, tints and geometry from the Java baked renderers."""
import json
import re
from pathlib import Path
from shutil import copyfile

from stage_assets import read_json
from stage_mesh import expression, source


def match(code, pattern):
    found = re.search(pattern, code)
    if found is None:
        raise ValueError(f"Review original engraved glyph renderer: {pattern}")
    return found


def render_geometry(java):
    folder = java / "client/models/block"
    common = source(folder / "SymbolBakedModel.java")
    symbol = source(folder / "SymbolBlockBakedModel.java")
    cartouche = source(folder / "CartoucheBakedModel.java")
    offset = float(match(common, r"SYMBOL_OFFSET = ([\d.]+)F")[1])
    bounds = {}
    for face in ("FRONT", "TOP", "BOTTOM"):
        for edge in ("START", "END"):
            coords = match(symbol, rf"SYMBOL_{face}_{edge} = new Vector3f\(([^)]+)\)")[1].split(",")
            bounds[f"{face}_{edge}"] = [float(expression(term.strip(), {"SYMBOL_OFFSET": offset})) / 16.0
                                        for term in coords]
    sizes = [float(match(cartouche, rf"{key} = ([\d.]+)F")[1]) for key in ("MAX_WIDTH", "MAX_HEIGHT")]
    expected = (
        "MAX_HEIGHT / symbolCount", "symbolSize = MAX_WIDTH", "symbolSize * symbolCount / 2F",
        "yStart - symbolSize / 2 - symbolSize * i", "yPos += 16F",
        "symbolCount % 2 == 1", "new float[]{0, 0, 16, 8}", "new float[]{0, 8, 16, 16}",
        "getRotation(direction, 180)", "new BlockFaceUV(uvs, 180)",
    )
    if not all(fragment in cartouche for fragment in expected):
        raise ValueError("Review original cartouche split or placement rule")
    rotate = match(common, r"(?s)getRotation\(Direction direction, int startAt\)(.*?)public static abstract")
    # Parse the actual switch; keep the SOUTH/default origin from the model.
    yaw = {}
    for name in ("EAST", "NORTH", "WEST"):
        yaw[name.lower()] = int(match(rotate[1], rf"{name} -> .*?\(startAt \+ (\d+)\)")[1])
    yaw["south"] = 0
    uv = {}
    turns = match(symbol, r"(?s)int rotationFromDirection\(.*?\{(.*?)\n\s*\}")[1]
    for key in ("EAST", "WEST"):
        row = match(turns, rf"{key} -> reversed \? (\d+) : (\d+);")
        uv[key.lower()] = [int(row[2]) // 90, int(row[1]) // 90]
    uv["north"] = [2, 2]
    uv["south"] = [0, 0]
    if "case NORTH -> 180;" not in turns or "default -> 0;" not in turns:
        raise ValueError("Review original NORTH/SOUTH symbol rotation")
    return bounds, offset, sizes, yaw, uv


def stage(project, output, stores):
    java = project / "src/main/java/net/povstalec/sgjourney"
    source_data = project / "src/main/resources/data/sgjourney/sgjourney"
    assets = project / "src/main/resources/assets"
    bounds, offset, sizes, yaw, uv = render_geometry(java)
    lines = [f"pub const {key}: [f32; 3] = {repr(value)};" for key, value in bounds.items()]
    lines.extend([f"pub const OFFSET: f32 = {offset / 16.0};",
                  f"pub const CARTOUCHE_DIMENSIONS: [f32; 2] = {sizes};"])
    lines.append("pub fn pose(facing: &str) -> Option<(f32, usize, usize)> { Some(match facing {")
    for face, degrees in yaw.items():
        up, down = uv[face]
        lines.append(f'    "{face}" => ({float(degrees)}, {up}, {down}),')
    lines.extend(["    _ => return None,", "}) }"])
    lines.append("pub fn tint(id: &str, upper: bool) -> Option<u32> { Some(match id {")
    for identifier in stores:
        _, name = identifier.split(":")
        state = read_json(assets / f"sgjourney/blockstates/{name}.json")
        for upper in (False, True) if "cartouche" in name else (False,):
            variants = [row for key, row in state["variants"].items()
                        if "cartouche" not in name or f"half={'upper' if upper else 'lower'}" in key]
            models = {row["model"].removeprefix("sgjourney:") for row in variants}
            tints = {read_json(assets / f"sgjourney/models/{model}.json").get("symbol_tint", 0xFFFFFFFF)
                     for model in models}
            if len(tints) != 1:
                raise ValueError(f"Unsupported variant glyph tints in {identifier}")
            guard = (" if upper" if upper else " if !upper") if "cartouche" in name else ""
            lines.append(f"    {json.dumps(identifier)}{guard} => {tints.pop() & 0xFFFFFF},")
    lines.extend(["    _ => return None,", "}) }"])
    missing = set()
    from stage_symbol_textures import texture_aliases
    aliases = texture_aliases(java, assets)
    staged_textures = {}
    glyph_files = {}

    def texture(ref):
        ref = aliases.get(ref, ref)
        if ref not in staged_textures:
            ns, name = ref.split(":")
            path = Path("textures") / (name + ".png")
            original = assets / ns / path
            if original.is_file():
                target = output / "assets" / ns / path
                target.parent.mkdir(parents=True, exist_ok=True)
                copyfile(original, target)
                glyph_files[ref]=original
                staged_textures[ref] = ref
            else:
                missing.add(ref)
                staged_textures[ref] = "minecraft:missingno"
        return staged_textures[ref]

    client = source(java / "client/resourcepack/symbols/ClientSymbols.java")
    default = match(client, r'DEFAULT_SPRITE_TEXTURES = createSpriteTexturesList\(symbol -> "([^"]+)" \+ '
                            r'\(symbol > (\d+) \? symbol \+ "([^"]+)" : symbol\), 1, (\d+)\)')
    stem, limit, suffix, length = default.groups()
    defaults = [texture(f"sgjourney:symbol/{stem}{i}" + (suffix if i > int(limit) else ""))
                for i in range(1, int(length) + 1)]
    error = texture("sgjourney:" + match(client, r'ERROR_LOCATION = StargateJourney.sgjourneyLocation\("([^"]+)"')[1])
    config = source(java / "common/config/ClientStargateConfig.java")
    use_sets = match(config, r'"client.unique_symbols",\s*(true|false)')[1] == "false"
    lines.append("pub fn origins(id: &str) -> Option<&'static str> { Some(match id {")
    for path in sorted((source_data / "point_of_origin").rglob("*.json")):
        name = path.relative_to(source_data / "point_of_origin").with_suffix("").as_posix()
        ns, key = read_json(path)["client_point_of_origin"].split(":")
        origin = read_json(assets / f"{ns}/sgjourney/point_of_origin/{key}.json")
        lines.append(f'    "sgjourney:{name}" => {json.dumps(texture(origin["texture"]))},')
    lines.extend(["    _ => return None,", "}) }"])
    lines.append(f"pub fn symbols(id:&str,number:i32)->Option<&'static str>{{symbols_for(id,number,{str(not use_sets).lower()})}}")
    lines.append("pub fn symbols_for(id: &str, number: i32, unique:bool) -> Option<&'static str> {")
    lines.append("    let symbols: &[&str] = match id {")
    switchable=[]
    for path in sorted((source_data / "symbols").rglob("*.json")):
        name = path.relative_to(source_data / "symbols").with_suffix("").as_posix()
        ns, key = read_json(path)["client_symbols"].split(":")
        symbols = read_json(assets / f"{ns}/sgjourney/symbols/{key}.json")
        from stage_client_symbols import shared_record
        shared=shared_record(assets,symbols)
        individual=[texture(ref) for ref in symbols["textures"]]
        common=[texture(ref) for ref in shared["textures"]] if shared else individual
        refs="&"+json.dumps(individual)
        if common!=individual:
            switchable.append("sgjourney:"+name)
            refs="if unique {"+refs+"} else {&"+json.dumps(common)+"}"
        lines.append(f'        "sgjourney:{name}" => {refs},')
    lines += ["        _ => return None,", "    };",
              "    let index = number.checked_sub(1).and_then(|n|usize::try_from(n).ok());",
              "    Some(index.and_then(|i|symbols.get(i)).copied().unwrap_or_else(||default_symbol(number)))", "}",
              "pub fn default_symbol(number:i32)->&'static str{",
              f"    const DEFAULT: &[&str] = &{json.dumps(defaults)};",
              "    number.checked_sub(1).and_then(|n|usize::try_from(n).ok()).and_then(|i|DEFAULT.get(i))",
              f"        .copied().unwrap_or({json.dumps(error)})", "}"]
    lines.append("pub fn switchable(id:&str)->bool { let ids:&[&str]=&"+json.dumps(switchable)+"; ids.contains(&id) }")
    # DrawContext.sprite accepts GUI textures. Pack all original symbols and origins
    # once, preserving dimensions, alpha and one clear pixel around every sprite.
    from PIL import Image
    page_size=1024
    page=Image.new("RGBA",(page_size,page_size))
    gui=output/"assets/sgjourney/textures/gui/dhd/inscriptions"
    gui.mkdir(parents=True,exist_ok=True)
    x=y=row_height=index=used_width=0
    lines.append("pub fn button_sprite(id:&str)->Option<(&'static str,[f32;4])>{Some(match id{")
    for ref,path in sorted(glyph_files.items()):
        with Image.open(path) as image:
            w,h=image.size
            if max(w,h)+2>page_size:raise ValueError(f"Oversize DHD glyph {ref}: {image.size}")
            if x+w+2>page_size:x,y,row_height=0,y+row_height,0
            if y+h+2>page_size:
                page.crop((0, 0, used_width, y+row_height)).save(gui/f"{index}.png");index+=1
                page=Image.new("RGBA",(page_size,page_size))
                x=y=row_height=used_width=0
            page.paste(image.convert("RGBA"),(x+1,y+1))
            rect=[float(n) for n in (x+1,y+1,w,h)]
            lines.append(f'{json.dumps(ref)}=>("sgjourney:gui/dhd/inscriptions/{index}",{rect}),')
            x+=w+2;row_height=max(row_height,h+2)
            used_width=max(used_width,x)
    if glyph_files:page.crop((0, 0, used_width, y+row_height)).save(gui/f"{index}.png")
    lines.append("_=>return None,})}")
    (output / "src/engraved_glyphs_generated.rs").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"rendered_blocks": sorted(stores), "deferred_original_textures": sorted(missing)}
