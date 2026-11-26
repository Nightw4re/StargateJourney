"""Generate charcoal rubbing bindings and SymbolPaperScreen layers from the mod."""
import json
import re
from pathlib import Path

from PIL import Image
from stage_assets import read_json, write_json, stage_translations


def match(source, pattern):
    found = re.search(pattern, source)
    if not found:
        raise ValueError(f"Unrecognized symbol paper source: {pattern}")
    return found[1]


def implements(classes, cls, contracts):
    while cls in classes:
        decl = re.search(r'class\s+' + re.escape(cls) + r'\s+(extends\s+(\w+)[^{]*)\{', classes[cls])
        if not decl:
            break
        if any(re.search(r'\b' + contract + r'\b',decl[1]) for contract in contracts):
            return True
        cls = decl[2]
    return False


def stage(project, target):
    java = project / "src/main/java/net/povstalec/sgjourney"
    assets = project / "src/main/resources/assets/sgjourney"
    data = project / "src/main/resources/data/sgjourney/sgjourney"
    out = target / "assets/sgjourney"
    textures = out / "textures/gui/symbol_paper"
    textures.mkdir(parents=True, exist_ok=True)
    charcoal = (java / "common/items/CharcoalStickItem.java").read_text()
    screen = (java / "client/screens/SymbolPaperScreen.java").read_text()
    init = (java / "common/init/ItemInit.java").read_text()
    components = (java / "common/init/DataComponentInit.java").read_text()
    from stage_dhd_item_hints import generate as dhd_hints
    (target/"src").mkdir(exist_ok=True)
    rust = []
    from stage_origin_pack import stage as stage_origin_pack
    stage_origin_pack(java,assets.parent,target)
    from stage_symbols_pack import stage as stage_symbols_pack
    stage_symbols_pack(java,assets.parent,target)
    keys = ["info.sgjourney.symbols", "info.sgjourney.point_of_origin"]
    (target/"src/dhd_item_hints_generated.rs").write_text(dhd_hints(java,keys),encoding="utf-8")
    sets = []
    for name, source, regex in [
        ("STICK", init, r'CHARCOAL_STICK = ITEMS.register\("([^"]+)'),
        ("OUTPUT", init, r'SYMBOL_PAPER = ITEMS.register\("([^"]+)'),
        ("ORIGIN", components, r'POINT_OF_ORIGIN = register\("([^"]+)'),
        ("SYMBOLS", components, r'SYMBOLS = register\("([^"]+)'),
        ("PAPER", charcoal, r'otherStack.is\(Items\.(\w+)\)'),
        ("SOUND", charcoal, r'SoundEvents\.(\w+)'),
        ("NO_PAPER", charcoal, r'Component.translatable\("([^"]+)'),
    ]:
        value = match(source, regex)
        if name in {"STICK", "OUTPUT", "ORIGIN", "SYMBOLS"}:
            value = "sgjourney:" + value
        elif name == "PAPER":
            value = "minecraft:" + value.lower()
        elif name == "SOUND":
            mapping = {"UI_CARTOGRAPHY_TABLE_TAKE_RESULT": "minecraft:ui.cartography_table.take_result"}
            value = mapping[value]
        else:
            keys.append(value)
        rust.append(f'pub const {name}: &str = {json.dumps(value)};')
    for snippet in ["instanceof SpecialSymbolBlock", "pointOfOrigin == null && symbols == null",
                    "otherStack.shrink(1)", "ItemInit.SYMBOL_PAPER.get()", "Stats.ITEM_USED"]:
        if snippet not in charcoal:
            raise ValueError(f"Review changed charcoal semantics: {snippet}")
    wear = int(match(charcoal, r'heldStack.hurtAndBreak\((\d+),'))
    rust.append(f"pub const WEAR: i32 = {wear};")
    durability = int(match(charcoal, r'properties.durability\((\d+)\)'))
    item_name = match(init, r'CHARCOAL_STICK = ITEMS.register\("([^"]+)')
    descriptor = target / f"data/sgjourney/horizon/item/{item_name}.json"
    definition = read_json(descriptor)
    definition["max_stack_size"] = 1
    definition.setdefault("components", {}).update({"minecraft:max_damage": durability, "minecraft:damage": 0})
    write_json(descriptor, definition)

    blocks = (java / "common/init/BlockInit.java").read_text()
    classes = {p.stem: p.read_text(encoding="utf-8") for p in (java / "common/blocks").rglob("*.java")}
    symbol = classes["SymbolBlock"]
    rules = [match(symbol, "getSymbolNumber" + r"\(\) (== -?\d+)\)"),
             match(symbol, "getSymbolNumber" + r"\(\) (> -?\d+)\)")]
    if "!cartouche.getAddress().isEmpty()" not in classes["CartoucheBlock"]:
        raise ValueError("Review changed cartouche address qualification")
    fields = [
        ("ORIGIN_TAG","sgjourney/info/SymbolInfo","POINT_OF_ORIGIN"),
        ("SYMBOLS_TAG","sgjourney/info/SymbolInfo","SYMBOLS"),
        ("GLYPH_TAG","block_entities/SymbolBlockEntity","SYMBOL"),
        ("NUMBER_TAG","block_entities/SymbolBlockEntity","SYMBOL_NUMBER"),
        ("ADDRESS_TAG","block_entities/CartoucheBlockEntity","ADDRESS")
    ]
    for name,path,field in fields:
        source = (java/"common"/(path+".java")).read_text(encoding="utf-8")
        tag = match(source, field + r' = "([^"]+)"')
        rust.append(f'pub const {name}: &str = "{tag}";')
    rust.append("pub fn readable(kind:&str, number:i32, address:bool)->(bool,bool) { match kind {")
    rust.append(f'"symbol" => (number {rules[0]},number {rules[1]}),')
    rust.append('"cartouche" => (false,address), _ => (true,true) } }')
    eligible_blocks = []
    rust.append("pub fn source(id:&str)->Option<&'static str> { match id {")
    for cls, name in re.findall(r'DeferredBlock<(\w+)>\s+\w+\s*=\s*[\w.]+\("([^"]+)"', blocks):
        if implements(classes, cls, ("SpecialEngravableBlock", "SpecialSymbolBlock")):
            kind = {"SymbolBlock":"symbol", "CartoucheBlock":"cartouche"}.get(cls, "entity")
            rust.append(f'"sgjourney:{name}" => Some("{kind}"),')
            eligible_blocks.append(name)
    rust.append("_ => None } }")
    block_ids = dict(re.findall(r'DeferredBlock<\w+>\s+(\w+)\s*=\s*[\w.]+\("([^"]+)"', blocks))
    rust.append("pub fn ring_base(id:&str)->Option<&'static str>{match id {")
    for cls, name in re.findall(r'DeferredBlock<(\w+RingBlock)>\s+\w+\s*=\s*BLOCKS.register\("([^"]+)"', blocks):
        owner = match(classes[cls], r'return BlockInit\.(\w+)\.get\(\)\.asItem\(\)')
        rust.append(f'"sgjourney:{name}"=>Some("sgjourney:{block_ids[owner]}"),')
    rust.append("_=>None } }")
    parts = (java/"common/blockstates/StargatePart.java").read_text(encoding="utf-8")
    if "pos.relative(newDirection, this.width).relative(centerDirection, -this.height)" not in parts:
        raise ValueError("Changed Java ring owner transform")
    rust.append("pub fn part(name:&str)->Option<(i32,i32)>{match name {")
    for name,x,y in re.findall(r'\w+\("([^"]+)",\s*(-?\d+),\s*(-?\d+)\)',parts):
        rust.append(f'"{name}"=>Some(({x},{y})),')
    rust.append("_=>None } }")

    def size(name):
        return int(match(screen, name + r' = (\d+);'))
    w, h = size("IMAGE_WIDTH"), size("IMAGE_HEIGHT")
    point_size, glyph_size = size("POINT_OF_ORIGIN_SIZE"), size("SYMBOL_SIZE")
    radius = int(match(screen, r'stack.translate\(0, -(\d+), 0\)'))
    if "i * -angle" not in screen or "new ColorUtil.RGBA(0, 0, 0)" not in screen:
        raise ValueError("Review changed SymbolPaperScreen rotations or tint")
    rust.extend([f"pub const SIZE:[f32;2]=[{w}.,{h}.];", f"pub const CENTER:f32={point_size}.;"])
    background = match(screen, r'sgjourneyLocation\("([^"]+)"')
    with Image.open(assets / background) as img:
        img.crop((0, 0, w, h)).save(textures / "background.png")
    from stage_symbol_textures import texture_aliases
    aliases = texture_aliases(java, assets.parent)
    missing = set()
    def ink(ref, size):
        ref = aliases.get(ref, ref)
        ns, path = ref.split(":")
        src = assets.parent / ns / "textures" / (path + ".png")
        if not src.is_file():
            missing.add(ref)
            # Java's opaque missing-texture sprite becomes solid black under the paper's tint.
            return Image.new("RGBA", (size,size), (0,0,0,255))
        with Image.open(src) as img:
            alpha = img.convert("RGBA").resize((size,size), Image.Resampling.NEAREST).getchannel("A")
        rgba = Image.new("RGBA", alpha.size)
        rgba.putalpha(alpha)
        return rgba

    config = (java/"common/config/ClientStargateConfig.java").read_text(encoding="utf-8")
    unique = match(config, r'client.unique_symbols",\s*(true|false)') == "true"
    symbol_client = (java/"client/resourcepack/symbols/ClientSymbols.java").read_text(encoding="utf-8")
    fallback_pattern = match(symbol_client, r'DEFAULT_SPRITE_TEXTURES = createSpriteTexturesList\(([^;]+)\);')
    fallback = re.fullmatch(r'symbol -> "([^"]+)" \+ \(symbol > (\d+) \? symbol \+ "([^"]+)" : symbol\), (\d+), (\d+)', fallback_pattern)
    if not fallback or fallback[4] != "1":
        raise ValueError("Review changed default symbol texture indexing")
    def default_texture(number):
        if number > int(fallback[5]):
            return "sgjourney:" + match(symbol_client, r'ERROR_LOCATION = StargateJourney.sgjourneyLocation\("([^"]+)"')
        return f"sgjourney:symbol/{fallback[1]}{number}" + (fallback[3] if number > int(fallback[2]) else "")
    alternate_rows=[]
    counts = {}
    converted = []
    for kind in ("point_of_origin", "symbols"):
        rows = []
        folder = textures / kind
        folder.mkdir(exist_ok=True)
        for file in sorted((data / kind).rglob("*.json")):
            path = file.relative_to(data / kind).with_suffix("").as_posix()
            ns, client = read_json(file)["client_" + kind].split(":")
            record = read_json(assets.parent / ns / "sgjourney" / kind / (client + ".json"))
            key = record["name"]
            if kind == "point_of_origin":
                img = ink(record["texture"], point_size)
            else:
                refs = record["textures"]
                selected = refs
                from stage_client_symbols import shared_record
                shared=shared_record(assets.parent,record)
                if shared:
                    sets.append(f'"sgjourney:{path}" => Some("{shared["name"]}"),')
                    keys.append(shared["name"])
                def circle(selected):
                    img = Image.new("RGBA", (w,h))
                    for i in range(len(refs)):
                        glyph = ink(selected[i] if i < len(selected) else default_texture(i+1), glyph_size)
                        layer = Image.new("RGBA", img.size)
                        layer.paste(glyph, ((w-glyph_size)//2, (h-glyph_size)//2-radius))
                        img.alpha_composite(layer.rotate(i * 360 / len(refs), resample=Image.Resampling.NEAREST))
                    return img
                common=shared["textures"] if shared else refs
                normal,other=(refs,common) if unique else (common,refs)
                img=circle(normal)
                if [aliases.get(ref,ref) for ref in normal]!=[aliases.get(ref,ref) for ref in other]:
                    other_path=folder/"option"/(path+".png")
                    other_path.parent.mkdir(parents=True,exist_ok=True)
                    circle(other).save(other_path)
                    other_id=f"sgjourney:gui/symbol_paper/symbols/option/{path}"
                    alternate_rows.append(f'"sgjourney:{path}"=>Some(("{other_id}","{key}")),')
            sprite_file = folder / (path + ".png")
            sprite_file.parent.mkdir(parents=True, exist_ok=True)
            img.save(sprite_file)
            sprite = f"sgjourney:gui/symbol_paper/{kind}/{path}"
            rows.append(f'"sgjourney:{path}" => Some(("{sprite}","{key}")),')
            keys.append(key)
            converted.append(file.relative_to(data.parents[1]).as_posix())
        rust.extend([f"pub fn {kind}(id:&str)->Option<(&'static str,&'static str)> {{match id {{", *rows, "_=>None } }"])
        counts[kind] = len(rows)
    rust.extend(["pub fn set_name(id:&str)->Option<&\'static str>{match id {", *sets, "_=>None } }"])
    rust.extend([f"pub fn symbols_image(id:&str,unique:bool)->Option<(&'static str,&'static str)>{{if unique=={str(unique).lower()}{{return symbols(id)}} match id {{",*alternate_rows,"_=>symbols(id)}}"])
    stage_translations(assets, out, keys)
    (target / "src").mkdir(exist_ok=True)
    (target / "src/symbol_paper_generated.rs").write_text("\n".join(rust)+"\n", encoding="utf-8")
    return {**counts, "converted_registry_sources": converted,
            "eligibleJavaBlocks": eligible_blocks, "source_texture_aliases": aliases, "deferred_original_textures": sorted(missing),
            "sourceRequirement": "Saved engraving on the native block entity or its gate base"}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = read_json(args.report)
    report["symbol_paper"] = stage(Path(__file__).resolve().parents[1], args.stage)
    write_json(args.report, report)

