"""Lower the Java crystal patch into the pinned engine's ordinary, ordered feature graph."""
import re
from stage_machine_harvest import method
from stage_mesh import source


def placed(feature, *modifiers):
    return {"feature": feature, "placement": list(modifiers)}


def feature(kind, **config):
    return {"type": "minecraft:" + kind, **config}


def test(predicate):
    return feature("block_predicate_filter", predicate=predicate)


def offset(axis, value):
    return feature("offset", **{name: value if axis == name else 0 for name in "xyz"})


def original(common):
    init = source(common / "init/FeatureInit.java")
    registration = re.search(r'register\("([^"]+)",\s*new CrystalPatchFeature\(CrystalPatchConfiguration.CODEC\)\)', init)
    if not registration:
        raise ValueError("Missing CrystalPatchFeature registration")
    name = registration[1]
    code = source(common / "world/features/CrystalPatchFeature.java")
    roll = int(re.search(r'\bBUDDING_CHANCE\s*=\s*(\d+);', code)[1])
    fn = method(code, "place")
    # Guard the effects and the order of the random draws together. In particular, a failed
    # bud placement still rolls the chance to replace the support block.
    expected = """
    CrystalPatchConfiguration configuration=context.config(); RandomSource randomSource=context.random(); BlockPos pos=context.origin();
    WorldGenLevel level=context.level(); int placed=0; BlockPos.MutableBlockPos mutablePos=new BlockPos.MutableBlockPos();
    int xzSpread=configuration.xzSpread()+1; int ySpread=configuration.ySpread()+1;
    for(int i=0;i<configuration.tries();++i){
      mutablePos.setWithOffset(pos,randomSource.nextInt(xzSpread)-randomSource.nextInt(xzSpread),
           randomSource.nextInt(ySpread)-randomSource.nextInt(ySpread),randomSource.nextInt(xzSpread)-randomSource.nextInt(xzSpread));
      if(mutablePos.getY()<=configuration.maxHeight() && level.getBlockState(mutablePos.below()).is(configuration.fillingProvider().getState(randomSource,mutablePos).getBlock())){
        if(randomFeature(configuration,randomSource).value().place(level,context.chunkGenerator(),randomSource,mutablePos)) ++placed;
        if(randomSource.nextInt(BUDDING_CHANCE)==0) setBlock(level,mutablePos.below(),configuration.buddingProvider().getState(randomSource,mutablePos));
      }
    }
    return placed>0;
    """
    if fn != re.sub(r"\s+", "", expected):
        raise ValueError("Review changed CrystalPatchFeature RNG and writes")
    switch = method(code, "randomFeature")
    parsed = re.fullmatch(r'returnswitch\(Math.abs\(randomSource.nextInt\((\d+)\)\)\)\{((?:case\d+->configuration\.\w+\(\);)+)default->configuration\.(\w+)\(\);\};', switch)
    if not parsed:
        raise ValueError("Review changed crystal patch feature selection")
    codec = source(common / "world/features/configuration/CrystalPatchConfiguration.java")
    fields = {getter: key for key, getter in re.findall(r'fieldOf\("(\w+)"\)(?:.orElse\(\d+\))?.forGetter\(configuration\s*->\s*configuration\.(\w+)\)', codec)}
    defaults = {k: int(v) for k, v in re.findall(r'fieldOf\("(\w+)"\)\.orElse\((\d+)\)', codec)}
    branches = {int(i): fields[getter] for i, getter in re.findall(r'case(\d+)->configuration\.(\w+)\(\);', parsed[2])}
    size = int(parsed[1])
    if not 1 <= size <= 256 or not 1 <= roll <= 256 or any(i >= size for i in branches):
        raise ValueError("Crystal selection exceeds feature graph limits")
    ordered = [branches.get(i, fields[parsed[3]]) for i in range(size)]
    return name, roll, ordered, fields, defaults


def convert(common, definition, constant_provider, rules=None):
    name, budding_chance, choices, fields, defaults = rules or original(common)
    if definition["type"] != "sgjourney:" + name:
        return None
    config = {**defaults, **definition["config"]}
    if set(config) != set(fields.values()):
        raise ValueError("Review crystal patch codec fields")
    tries = config[fields["tries"]]
    xz = config[fields["xzSpread"]]
    y = config[fields["ySpread"]]
    if not 0 < tries <= 4096 or not 0 <= xz <= 16 or not 0 <= y <= 16:
        raise ValueError("Crystal patch spread exceeds native placement bounds")

    support = constant_provider(config[fields["fillingProvider"]])["id"]
    budding = constant_provider(config[fields["buddingProvider"]])
    registrations = source(common / "init/BlockInit.java")
    block_name = re.escape(budding["id"].removeprefix("sgjourney:"))
    match = re.search(r'\bregisterBlock\("' + block_name + r'",\s*\(\) -> new (\w+)\(', registrations)
    if not match:
        raise ValueError(f"Unverified budding support block {budding['id']}")
    klass = source(common / "blocks" / (match[1] + ".java"))
    if not re.search(r'class\s+\w+\s+extends\s+Block\b', klass) or re.search(r'\bcanSurvive\s*\(', klass):
        raise ValueError("Budding support must survive unconditionally for a native simple block write")

    children = []
    for key in choices:
        child = config[key]
        nested = child["feature"]
        if nested["type"] != "minecraft:simple_block" or set(nested["config"]) != {"to_place"}:
            raise ValueError(f"Unsupported crystal patch nested feature {key}")
        for modifier in child["placement"]:
            if (modifier["type"] != "minecraft:block_predicate_filter"
                    or modifier["predicate"]["type"] != "minecraft:matching_blocks"
                    or set(modifier["predicate"]) - {"type", "blocks", "offset"}):
                raise ValueError(f"Review placement predicate in crystal patch feature {key}")
        state = constant_provider(nested["config"]["to_place"])
        children.append(placed(feature("simple_block", to_place=state), *child["placement"]))
    crystal = placed(feature("simple_random_selector", features=children))
    write = placed(feature("simple_block", to_place=budding), offset("y", -1))
    noop = placed(feature("no_op"))
    roll = placed(feature("simple_random_selector", features=[write] + [noop] * (budding_chance - 1)))

    # Overlay always runs both children. Ignore the support branch's success flag after its write.
    never = placed(feature("no_op"), test(feature("not", predicate=feature("true"))))
    support_side_effect = placed(feature("sequence", features=[roll, never]))
    modifiers = [feature("count", count=tries)]
    for axis, spread in zip("xyz", (xz, y, xz)):
        for sign in (1, -1):
            options = [offset(axis, sign * value) for value in range(spread + 1)]
            modifiers.append(feature("randomly_selected", placements=options))
    modifiers.append(test(feature("height_range", min_inclusive={"above_bottom": 0},
                                  max_inclusive={"absolute": config[fields["maxHeight"]]})))
    modifiers.append(test(feature("matching_blocks", offset=[0, -1, 0], blocks=support)))
    attempt = placed(feature("overlay", features=[crystal, support_side_effect]), *modifiers)
    return feature("overlay", features=[attempt])
