"""Stage reloadable ClientSymbols and SymbolSet definitions alongside baked paper compositions."""
import json
from pathlib import Path
import re
import shutil

from stage_client_symbols import option, shared_record
from stage_mesh import source


def field(text, pattern):
    found = re.search(pattern, text)
    if not found:
        raise ValueError("Review changed symbol registry codec: " + pattern)
    return found[1]


def stage(java, assets, target):
    loader = source(java / "client/resourcepack/ResourcepackReloadListener.java")
    folder = java / "client/resourcepack/symbols"
    client = source(folder / "ClientSymbols.java")
    shared = source(folder / "SymbolSet.java")
    option(java)
    if not all(x in loader for x in ("ClientSymbols.assignSymbolSets();", "ClientSymbols.CODEC.parse(", "SymbolSet.CODEC.parse(", "String PATH = StargateJourney.MODID;")):
        raise ValueError("Review original symbols reload dispatch")
    # The SDK lookup uses baked donor indices. Guard both original collection paths
    # so a changed ordering or overflow policy is surfaced at conversion time.
    if not all(re.search(pattern, client, re.S) for pattern in (
        r"if\(useSymbolSet\(\)\)\s*return symbolSet.getSpriteSymbolTexture\(symbol\);",
        r"if\(symbol > size\(\)\)\s*return getDefaultSpriteSymbolTexture\(symbol\);\s*else if\(symbol <= 0\)\s*return ERROR_LOCATION;\s*return spriteTextures.get\(symbol - 1\);",
    )) or not re.search(r"if\(symbol > size\(\)\)\s*return ClientSymbols.getDefaultSpriteSymbolTexture\(symbol\);\s*else if\(symbol <= 0\)\s*return ClientSymbols.ERROR_LOCATION;\s*return spriteTextures.get\(symbol - 1\);", shared):
        raise ValueError("Review changed upstream symbol fallback or indexing")
    root = field(source(java/"StargateJourney.java"), r'String MODID = "([^"]+)"')
    paths = [field(loader,rf'String {key} = "([^"]+)"') for key in ("SYMBOLS","SYMBOL_SET")]
    fields = {key:field(client,pattern) for key,pattern in [
        ("NAME",r'Codec.STRING.fieldOf\("([^"]+)"\)'), ("TEXTURES",r'ResourceLocation.CODEC.listOf\(\).fieldOf\("([^"]+)"\)'),
        ("SET",r'SymbolSet.RESOURCE_KEY_CODEC.optionalFieldOf\("([^"]+)"\)')]}
    if not all(f'fieldOf("{fields[x]}")' in shared for x in ("NAME","TEXTURES")):
        raise ValueError("SymbolSet uses a different codec")
    key = field(source(java/"common/sgjourney/Symbols.java"), r'ClientSymbols.RESOURCE_KEY_CODEC.fieldOf\("([^"]+)"\)')
    for ns in sorted(assets.iterdir()):
        for directory in paths:
            for path in sorted((ns/root/directory).rglob("*.json")):
                output = target/"assets"/path.relative_to(assets)
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path,output)
    data = assets.parent/"data"/root/root/paths[0]
    rows = []
    donors = {}
    def array(refs):
        return "&" + json.dumps(refs)
    for path in sorted(data.rglob("*.json")):
        server_id = f"{root}:{path.relative_to(data).with_suffix('').as_posix()}"
        client_id = json.loads(path.read_bytes())[key]
        ns, name = client_id.split(":",1)
        record = json.loads((assets/ns/root/paths[0]/(name+".json")).read_bytes())
        individual = record[fields["TEXTURES"]]
        group = shared_record(assets,record)
        common = group[fields["TEXTURES"]] if group else individual
        rows.append(f"({json.dumps(server_id)},{json.dumps(client_id)},{array(individual)},{array(common)})")
        for unique,refs in [(True,individual),(False,common)]:
            for n,ref in enumerate(refs,1):
                donors.setdefault(ref,(server_id,n,unique))
    error = field(source(java/"common/misc/ComponentHelper.java"),r'ERROR = Component.translatable\("([^"]+)"\)')
    rust = [f"const {k}:&str={json.dumps(v)};" for k,v in dict(ROOT=root,ERROR_NAME=error,INDIVIDUAL=paths[0],GROUP=paths[1],**fields).items()]
    rust += ["const ROWS:&[(&str,&str,&[&str],&[&str])]=&["+ ",\n".join(rows)+"];",
             "fn baked(raw:&str)->Option<(&'static str,i32,bool)>{Some(match raw{"]
    for ref,(ident,n,unique) in sorted(donors.items()):
        rust.append(f"{json.dumps(ref)}=>({json.dumps(ident)},{n},{str(unique).lower()}),")
    rust.append("_=>return None,})}")
    (target/"src").mkdir(parents=True,exist_ok=True)
    (target/"src/symbols_pack_generated.rs").write_text("\n".join(rust)+"\n",encoding="utf-8")
