"""Resolve a stale shared symbol reference only when both current upstream sources identify its replacement."""
import re

from stage_assets import read_json


def texture_aliases(java, assets):
    client = (java / "client/resourcepack/symbols/ClientSymbols.java").read_text(encoding="utf-8")
    pattern = r'DEFAULT_SPRITE_TEXTURES\s*=\s*createSpriteTexturesList\(symbol -> "([^"]+)" \+ \(symbol > (\d+) \? symbol \+ "([^"]+)" : symbol\), 1, (\d+)\)'
    match = re.search(pattern, client)
    if not match:
        raise ValueError("Review the upstream default symbol texture naming rule")
    prefix, last_plain, suffix, last = match.groups()
    aliases = {}
    for file in sorted(assets.glob("*/sgjourney/symbols/**/*.json")):
        symbols = read_json(file)
        if not symbols.get("symbol_set"):
            continue
        ns,key = symbols["symbol_set"].split(":")
        shared = read_json(assets / ns / "sgjourney/symbol_set" / (key+".json"))
        for i,(reference,current) in enumerate(zip(shared["textures"],symbols["textures"]),1):
            if not int(last_plain) < i <= int(last):
                continue
            old = f"sgjourney:symbol/{prefix}{i}"
            new = old + suffix
            if reference != old or current != new:
                continue
            texture = assets/"sgjourney/textures"/(old.split(":",1)[1]+".png")
            if not texture.is_file() and texture.with_name(texture.stem+suffix+".png").is_file():
                aliases[old] = new
    return aliases

