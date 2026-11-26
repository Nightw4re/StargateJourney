"""Bake the Universe symbol quad's four trapezoidal UVs for Horizon's rectangle API."""
import json
import re
from PIL import Image
from stage_mesh import source, methods, arguments, bake_sprite
from stage_gate_models import gate_values, numeric, rotate


def generate(java, assets, variant, output, prefix, kind="Universe"):
    models=java/"client/models/block_entity"
    model=source(models/(kind+"StargateModel.java"))
    abstract=source(models/"AbstractStargateModel.java")
    ring=source(models/"GenericStargateModel.java") if "extends GenericStargateModel" in model else model
    values=gate_values(model,abstract,ring,"")
    symbol=next(methods(ring,"renderSymbol"))
    layout=re.search(r"int symbolRow = symbolNumber / (\d+);\s*int symbolInRow = symbolNumber % (\d+);",symbol)
    if kind=="Universe": row,col=map(int,layout.groups())
    angle=re.search(r"Axis\.ZP\.rotationDegrees\(([^;]+?)\)\);",symbol)[1]
    args=re.search(r"createSpriteQuad\((.*?)\);",symbol,re.S)[1]
    xyzuv=list(arguments(args.split("symbolColor.alpha(),",1)[1]))
    if len(xyzuv)!=20: raise ValueError("Changed Universe glyph quad")
    vertices=[[numeric(v,values) for v in xyzuv[i:i+3]] for i in range(0,20,5)]
    uv=tuple(numeric(v,values) for i in range(0,20,5) for v in xyzuv[i+3:i+5])
    positions=[]
    for i in range(values["numberOfSymbols"]):
        deg=numeric(angle,(dict(values,symbolRow=i//row,symbolInRow=i%col) if kind=="Universe" else dict(values,symbolNumber=i,rotation=0)))
        corners,_=next(rotate([(vertices,uv)],deg))
        positions.append("["+",".join("["+",".join(f"{v:.8f}" for v in corner)+"]" for corner in corners)+"]")
    lines=["const GLYPHS: &[[[f32;3];4]] = &["+",\n".join(positions)+"];"]
    refs={}
    for folder,field in (("point_of_origin","texture"),("symbols","textures"),("symbol_set","textures")):
        for path in (assets/"sgjourney"/folder).rglob("*.json"):
            value=json.loads(path.read_text(encoding="utf-8"))[field]
            for item in [value] if isinstance(value,str) else value: refs[item]=None
    # Include the original ClientSymbols fallback locations (already staged by the engraver).
    for path in (assets/"textures/symbol").rglob("*.png"):
        refs["sgjourney:"+path.relative_to(assets/"textures").with_suffix("").as_posix()]=None
    lines.append("fn glyph_sprite(original:&str)->Option<&'static str>{Some(match original{")
    from stage_symbol_textures import texture_aliases
    aliases = texture_aliases(java, assets.parent)
    for ref in sorted(refs):
        namespace,name=aliases.get(ref, ref).split(":",1)
        file=assets.parent/namespace/"textures"/(name+".png")
        if not file.is_file():continue
        rel=f"glyph/{namespace}/{name}"
        target=output/(rel+".png")
        target.parent.mkdir(parents=True,exist_ok=True)
        with Image.open(file) as image: bake_sprite(image.convert("RGBA"),uv,target)
        lines.append(f"{json.dumps(ref)}=>{json.dumps('sgjourney:'+prefix+'/'+rel)},")
    lines.append("_=>return None,})}")
    return lines+styles_and_defaults(java,variant,kind)


def style_layout(java, kind):
    resourcepack=source(java/"client/resourcepack/ResourcepackModel.java")
    # Apply the source constructor's original fallback order.
    fields=dict(re.findall(r'public static final String (\w+) = "([^"]+)";',resourcepack))
    def key(field):
        enum=re.sub(r"(?<!^)(?=[A-Z])","_",field).upper()
        return fields[enum]
    fallbacks=[]
    for field,fallback in re.findall(r"this\.(\w+) = \1\.orElse\(this\.(\w+)\);",resourcepack):
        if field not in ("permanentPointOfOrigin","permanentSymbols"):
            fallbacks.append((key(field),key(fallback)))
    order=["idleSymbols","encodedSymbols","unencodedSymbols","engagedSymbols","unengagedSymbols","encodedSymbolsIncoming","engagedSymbolsIncoming"]
    if kind in ("MilkyWay","Andromeda"):order.append("encodingSymbol")
    if kind=="Pegasus":order.extend(["unencodedSymbolsIncoming","encodingSymbol"])
    return [key(field) for field in order], fallbacks


def styles_and_defaults(java,variant,kind):
    lines=[]
    order,fallbacks=style_layout(java,kind)
    styles=dict(variant["symbols"])
    for field,fallback in fallbacks:
        styles.setdefault(field,styles[fallback])
    from stage_variant_styles import color_schema, original_style
    schema=color_schema(java,source(java/"client/resourcepack/ResourcepackModel.java"))
    rows=[]
    for field in order:
        tint, glow, visible = original_style(styles[field], schema)
        rows.append(f"({tint},{str(glow).lower()},{str(visible).lower()})")
    lines.append(f"const GLYPH_STYLES:&[(u32,bool,bool);{len(order)}]=&["+ ",".join(rows)+"];")
    defaults=[]
    for cls,field in (("PointOfOrigin","permanent_point_of_origin"),("Symbols","permanent_symbols")):
        definition=source(java/f"common/sgjourney/{cls}.java")
        name=re.search(r'UNIVERSAL_LOCATION = StargateJourney\.sgjourneyLocation\("([^"]+)"\);',definition)[1]
        permanent=variant["symbols"].get(field)
        defaults.append("("+json.dumps(permanent or "sgjourney:"+name)+","+str(permanent is not None).lower()+")")
    lines.append("const GLYPH_DEFAULTS:[(&str,bool);2]=["+ ",".join(defaults)+"];")
    return lines
