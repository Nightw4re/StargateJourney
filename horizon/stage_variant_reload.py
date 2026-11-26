"""Publish original client definitions and generate their SDK reload-directory bindings."""
import json
import re
import shutil
from stage_mesh import source


def stage(java, package, records):
    loader = source(java / "client/resourcepack/ResourcepackReloadListener.java")
    constants = dict(re.findall(r'public static final String (\w+) = "([^"]+)";', loader))
    namespace = re.search(r'String MODID = "([^"]+)"', source(java / "StargateJourney.java"))[1]
    if "super(new GsonBuilder().create(), PATH)" not in loader or "PATH = StargateJourney.MODID" not in loader:
        raise ValueError("Review the Java client resource reload root")
    model = source(java / "client/resourcepack/ResourcepackModel.java")
    keys = dict(re.findall(r'public static final String (\w+) = "([^"]+)";', model))
    fields = re.findall(r'ResourceKey\.codec\(\w+\.REGISTRY_KEY\)\.optionalFieldOf\((PERMANENT_\w+)\)', model)
    if fields != ["PERMANENT_POINT_OF_ORIGIN", "PERMANENT_SYMBOLS"]:
        raise ValueError("Review the optional client glyph keys")
    generic = source(java / "client/resourcepack/stargate_variant/ClientStargateVariant.java")
    glyphs = re.search(r'String SYMBOLS = "([^"]+)";',generic)[1]
    renderer = source(java / "client/models/block_entity/AbstractStargateModel.java")
    for key in ("pointOfOrigin", "symbols"):
        permanent = "permanent" + key[0].upper() + key[1:]
        rule = (rf"if\(stargateVariant\.symbols\(\)\.{permanent}\(\)\.isPresent\(\)\)"
                rf"\s*return [^;]+\.{permanent}\(\)\.get\(\)\);\s*else\s*return "
                rf"[^;]+stargate\.symbolInfo\(\)\.{key}\(\)\);")
        if not re.search(rule, renderer):
            raise ValueError(f"Review the Java glyph precedence for {key}")
    universal = []
    for kind in ("PointOfOrigin", "Symbols"):
        text = source(java / f"common/sgjourney/{kind}.java")
        universal.append(namespace + ":" + re.search(r'UNIVERSAL_LOCATION = StargateJourney.sgjourneyLocation\("([^"]+)"\)', text)[1])
    rows = []
    parent = java.parents[3] / "resources/assets"
    for server_id, (_, client_id, family, path) in records.items():
        if family not in constants.values() or f"shortenPath(location, {family.upper()})" not in loader:
            raise ValueError(f"Review the Java client reload listener for {family}")
        relative = path.relative_to(parent)
        target = package / "assets" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        ns, name = client_id.split(":")
        match_id = f"{ns}:{family}/{name}"
        encoded = json.dumps(json.loads(path.read_text()), separators=(",", ":"), ensure_ascii=False)
        rows.append("(" + ", ".join(json.dumps(value, ensure_ascii=False) for value in (server_id, match_id, encoded)) + ")")
    lines = [f'const ROOT:&str={json.dumps(namespace+"/"+constants["STARGATE_VARIANT"])};',
             f'const GLYPHS:&str={json.dumps(glyphs)};',
             f'const FIELDS:[&str;2]={json.dumps([keys[f] for f in fields])};',
             f'pub(crate) const UNIVERSAL:[&str;2]={json.dumps(universal)};',
             "const DEFINITIONS:&[(&str,&str,&str)]=&[" + ",\n".join(rows) + "];"]
    keys = dict(re.findall(r'String (WORMHOLE|SHINY_WORMHOLE) = "([^"]+)";', generic))
    surface_fields = [keys[key] for key in ("WORMHOLE", "SHINY_WORMHOLE")]
    family = constants["MILKY_WAY"]
    stock_pair = []
    if any(record[2] == family for record in records.values()):
        from stage_gate_defaults import stock
        profile = stock(java, parent/namespace, "MilkyWay")
        stock_pair = [profile.get(field) for field in surface_fields]
    lines.extend((f'const SURFACE_FIELDS:[&str;2]={json.dumps(surface_fields)};',
                  f'const MW_FAMILY:&str={json.dumps(family)};',
                  'const STOCK_SURFACE:&str='+json.dumps(json.dumps(stock_pair, separators=(",", ":")))+';'))
    gate_model=source(java/"client/resourcepack/stargate_variant/GenericStargateVariant.java")
    model_keys=dict(re.findall(r'String (STARGATE_MODEL|MOVIE_CHEVRON_LOCKING|MOVIE_PRIMARY_CHEVRON) = "([^"]+)"',gate_model))
    if "Codec.BOOL.optionalFieldOf(MOVIE_CHEVRON_LOCKING)" not in gate_model:
        raise ValueError("Review the Java movie lock codec")
    lines.extend(f'const {key}:&str={json.dumps(model_keys[key])};' for key in ("STARGATE_MODEL","MOVIE_CHEVRON_LOCKING","MOVIE_PRIMARY_CHEVRON"))
    from stage_variant_styles import declarations
    lines.extend(declarations(java, model, records))
    (package/"src/gate_variant_reload_generated.rs").write_text("\n".join(lines),encoding="utf8")
