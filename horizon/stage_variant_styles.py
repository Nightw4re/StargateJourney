"""Emit the Java Symbol, ColorCodec and SymbolsModel mappings for pack reloads."""
import json
import re
import struct
from stage_mesh import source


def color_schema(java, model):
    fields=dict(re.findall(r'public static final String (\w+) = "([^"]+)";',model))
    glow=re.search(r'Codec.BOOL.optionalFieldOf\(GLOW, (true|false)\)',model)[1]
    return fields["COLOR"], fields["GLOW"], glow == "true", color_channels(java)


def color_channels(java):
    colors=source(java/"common/misc/ColorUtil.java")
    names=dict(re.findall(r'public static final String (\w+) = "([^"]+)";',colors))
    if "new ColorCodec<>(INT_CODEC, CODEC)" not in colors or "return second.decode(ops, input)" not in source(java/"common/misc/ColorCodec.java"):
        raise ValueError("Review ColorUtil.RGBA codec precedence")
    clauses=re.findall(r'Codec\.(intRange|floatRange)\(\w+, \w+\)\.(optionalFieldOf|fieldOf)\((\w+)',colors)
    channels=[[names[key] for typ,_,key in clauses if typ==codec][:4] for codec in ("intRange","floatRange")]
    if any(len(row)!=4 for row in channels):
        raise ValueError("Review the upstream RGBA channel codecs")
    return channels


def original_style(style, schema):
    color_key, glow_key, default_glow, channels = schema
    color = style[color_key]
    values, maximum = decode_color(color, channels)
    if values[-1] not in (0, maximum):
        raise ValueError("A partially translucent glyph requires vertex alpha tint")
    if maximum == 255:
        r,g,b,a = values
    else:
        def f32(x):
            return struct.unpack("f", struct.pack("f", x))[0]
        r,g,b,a = [int(f32(f32(v) * 255)) for v in values]
    glow = style.get(glow_key, default_glow)
    if type(glow) is not bool:
        raise ValueError("Invalid original glyph glow")
    return (r << 16) | (g << 8) | b, glow, a != 0


def decode_color(color, channels):
    """Apply ColorCodec's first-success precedence, including optional alpha."""
    if not isinstance(color, dict):
        raise ValueError("Expected ColorUtil.RGBA object")
    for index, keys in enumerate(channels):
        maximum = (255, 1)[index]
        values = [color.get(key) for key in keys[:3]] + [color.get(keys[3], maximum)]
        types = (int,) if index == 0 else (int, float)
        if any(type(v) not in types or not 0 <= v <= maximum for v in values):
            continue
        return values, maximum
    raise ValueError("Invalid original integer/float RGBA color")


def declarations(java, model, records):
    from stage_universe_glyphs import style_layout
    color, glow, default_glow, channels = color_schema(java, model)
    lines=[f'const COLOR_KEY:&str={json.dumps(color)};',f'const GLOW_KEY:&str={json.dumps(glow)};',
           f'const DEFAULT_GLOW:bool={json.dumps(default_glow)};',f'const CHANNELS:[[&str;4];2]={json.dumps(channels)};']
    layouts=[]
    for family in sorted({record[2] for record in records.values()}):
        kind="".join(word.title() for word in family.split("_"))
        order, fallback=style_layout(java,kind)
        layouts.append("("+json.dumps(family)+",&"+json.dumps(order)+")")
    _, fallback=style_layout(java,"")
    lines.append("const STYLE_LAYOUTS:&[(&str,&[&str])]=&["+ ",".join(layouts)+"];")
    lines.append("const STYLE_FALLBACKS:&[(&str,&str)]=&["+ ",".join("("+json.dumps(k)+","+json.dumps(v)+")" for k,v in fallback)+"];")
    return lines
