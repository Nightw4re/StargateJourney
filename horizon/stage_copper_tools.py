"""Compile the mod's copper transition maps and wax interaction from Java."""
import json
import re

from stage_assets import write_json
from stage_mesh import source
from stage_machine_harvest import method


def rules(java, registered):
    behavior = source(java / "common/blocks/SGJourneyWeatheringBlock.java")
    init = source(java / "common/init/BlockInit.java")
    ids = {var: "sgjourney:" + name for var, name in re.findall(r'\b(\w+)\s*=\s*registerBlock\("([^"]+)"', init)}
    def table(name):
        section = re.search(r"\b" + name + r"\s*=\s*Suppliers\.memoize\(\(\)\s*->([^;]+)", behavior)
        if not section:
            raise ValueError("Unknown Java weathering map " + name)
        pairs = re.findall(r"\.put\(BlockInit\.(\w+)\.get\(\),\s*BlockInit\.(\w+)\.get\(\)\)", section[1])
        if len(pairs) != section[1].count(".put(") or not pairs:
            raise ValueError("Unrecognized entry in Java weathering map " + name)
        return {ids[a]: ids[b] for a,b in pairs if ids[a] in registered and ids[b] in registered}
    wax, ages = table("WAXABLES"), table("NEXT_BY_BLOCK")
    for source_table, reverse in (("WAXABLES", "WAX_OFF_BY_BLOCK"), ("NEXT_BY_BLOCK", "PREVIOUS_BY_BLOCK")):
        if not re.search(reverse + r"\s*=\s*Suppliers.memoize\(\(\) -> " + source_table + r"\.get\(\)\.inverse\(\)", behavior):
            raise ValueError("Review Java inverse mapping " + reverse)
    expected = ("if(stack.getItem() instanceof HoneycombItem)", "if(!player.isCreative())",
                "stack.shrink(1);", "level.gameEvent(GameEvent.BLOCK_CHANGE", "block.withPropertiesOf(state)")
    if not all(word in behavior for word in expected):
        raise ValueError("Review Java waxing rules")
    event = re.search(r"level\.levelEvent\(player, (\d+), pos, 0\)", behavior)
    if not event:
        raise ValueError("Missing original wax event")
    return wax, {b:a for a,b in ages.items()}, {b:a for a,b in wax.items()}, int(event[1])


def weathering(java, registered):
    blocks = java / "common/blocks"
    behavior = source(blocks / "SGJourneyWeatheringBlock.java")
    probability = re.search(r"\bPROBABILITY = ([\d.]+)F;", behavior)
    enumeration = re.search(r"enum WeatherState\s*\{([^;]+);", behavior)
    extent = re.search(r"BlockPos\.withinManhattan\(pos,\s*(\d+),\s*(\d+),\s*(\d+)\)",behavior)
    expected = ("CopperWeatheringRules.passes(randomSource.nextFloat(), PROBABILITY)",
                "int age = this.getAge().ordinal()", "int otherAge = getWeatherAge(otherState, level, otherPos)",
                "return Optional.empty();", "if(CopperWeatheringRules.younger(otherAge, age))", "if(CopperWeatheringRules.older(otherAge, age))",
                "older++;", "sameAge++;", "CopperWeatheringRules.chance(older, sameAge, this.getChanceModifier())",
                "CopperWeatheringRules.passes(randomSource.nextFloat(), probability)",
                "return this.getNext(state)")
    if not extent or not probability or not enumeration or not all(fragment in behavior for fragment in expected):
        raise ValueError("Review original copper weathering rules")
    modifiers = re.findall(r"(\w+)\(([\d.]+)F\)", enumeration[1])
    ages = {name: i for i, (name, _) in enumerate(modifiers)}
    init = source(java / "common/init/BlockInit.java")
    declarations = re.findall(
        r'registerBlock\("([^"]+)",\s*\(\) -> new (Weathering\w+Block)\(SGJourneyWeatheringBlock\.WeatherState\.(\w+),',
        init)
    for cls in {cls for _, cls, _ in declarations}:
        code = source(blocks / (cls + ".java"))
        if "extends WeatheringRotatedPillarBlock" in code:
            code = source(blocks / "WeatheringRotatedPillarBlock.java")
        if ("this.changeOverTime(state, level, pos, randomSource);" not in code
                or "return SGJourneyWeatheringBlock.getNext(state.getBlock()).isPresent();" not in code):
            raise ValueError("Unknown random-tick policy: " + cls)
    return probability[1], [int(v) for v in extent.groups()], modifiers, {"sgjourney:" + name: ages[age] for name, _, age in declarations
                                        if "sgjourney:" + name in registered}


def tool_bindings(java, registered):
    blocks=java/"common/blocks"
    tree=source(java/"common/init/BlockInit.java")
    actions={"getPrevious":set(),"getUnwaxed":set()}
    for name,cls in re.findall(r'registerBlock\("([^"]+)",\s*\(\) -> new ((?:Weathering|Waxed)\w+Block)\(',tree):
        if "sgjourney:"+name not in registered:continue
        code=source(blocks/(cls+".java"))
        while "getToolModifiedState(" not in code:
            parent=re.search(rf"\bclass {cls} extends (\w+)",code)[1]
            cls=parent
            code=source(blocks/(cls+".java"))
        fn=method(code,"getToolModifiedState")
        parsed=re.fullmatch(r"ItemStackitemStack=context.getItemInHand\(\);if\(ItemAbilities\.(\w+)==itemAbility&&itemStack.canPerformAction\(itemAbility\)\)"
            r"returnSGJourneyWeatheringBlock\.(getPrevious|getUnwaxed)\(state\).orElse\(null\);returnsuper.getToolModifiedState\(state,context,itemAbility,simulate\);",fn)
        if not parsed:raise ValueError(f"Review modified copper tool action in {cls}")
        actions[parsed[2]].add(parsed[1])
    kinds={"AXE_SCRAPE":"AxeScrape","AXE_WAX_OFF":"AxeWaxOff"}
    result=[]
    for fn in ("getPrevious","getUnwaxed"):
        abilities=actions[fn]
        if not abilities:result.append(None);continue
        if len(abilities)!=1 or not abilities<=kinds.keys():raise ValueError(f"Review copper tool ability for {fn}")
        result.append(kinds[abilities.pop()])
    return result


def waxing_effects(behavior):
    action = method(behavior, "tryApplyWax")
    match = re.search(
        r"if\(waxedState.isPresent\(\)\)\{(.*?)if\(!player.isCreative\(\)\)stack.shrink\(1\);"
        r"level.setBlock\(pos,waxedState.get\(\),(\d+)\);"
        r"level.gameEvent\(GameEvent.BLOCK_CHANGE,pos,GameEvent.Context.of\(player,waxedState.get\(\)\)\);", action)
    if not match:
        raise ValueError("Review SGJourneyWeatheringBlock.tryApplyWax order")
    prefix, flags = match[1], int(match[2])
    criterion = ("if(playerinstanceofServerPlayerserverPlayer)"
                 "CriteriaTriggers.ITEM_USED_ON_BLOCK.trigger(serverPlayer,pos,stack);")
    if prefix not in ("", criterion) or flags & ~8 != 3:
        raise ValueError("Review source wax criterion or block update flags")
    return prefix == criterion, bool(flags & 8)


def stage(java, pack, registered):
    wax, scrape, unwax, event = rules(java, registered)
    next_age = {previous: current for current, previous in scrape.items()}
    probability, extent, modifiers, ages = weathering(java, registered)
    if set(wax) - ages.keys() or any(ages[new] != ages[old] + 1 for old, new in next_age.items()):
        raise ValueError("Java weathering transitions do not match the registered ages")
    ids = sorted(set(wax) | set(scrape) | set(unwax))
    criterion, immediate = waxing_effects(source(java / "common/blocks/SGJourneyWeatheringBlock.java"))
    rows = [f"pub const WAX_CRITERION: bool = {str(criterion).lower()};", f"pub const WAX_EVENT: i32 = {event};",
            f"pub const WEATHERING_EXTENT: [i32;3] = {extent};",
            f"pub const WEATHERING_PROBABILITY: f32 = {probability};",
            "pub const AGE_MODIFIERS: &[f32] = &[" + ", ".join(n for _, n in modifiers) + "];",
            "pub const COPPER: &[(&str, Copper)] = &["]
    for label,ability in zip(("SCRAPE_ABILITY","UNWAX_ABILITY"),tool_bindings(java,registered)):
        expr="None" if ability is None else f"Some(ToolAbility::{ability})"
        rows.insert(0,f"const {label}:Option<ToolAbility>={expr};")
    for block in ids:
        values = [f"Some({json.dumps(table[block])})" if block in table else "None"
                  for table in (wax, scrape, unwax, next_age)]
        age = f"Some({ages[block]})" if block in ages else "None"
        rows.append(f"    ({json.dumps(block)}, Copper {{ wax: {values[0]}, scrape: {values[1]},"
                    f" unwax: {values[2]}, older: {values[3]}, age: {age} }}),")
    (pack / "src/copper_tools_generated.rs").write_text("\n".join([*rows, "];", ""]), encoding="utf-8")
    for block in sorted(next_age):
        name = block.split(":", 1)[1]
        path = pack / "data/sgjourney/horizon/block" / (name + ".json")
        definition = json.loads(path.read_text(encoding="utf-8"))
        definition.setdefault("properties", {})["random_ticks"] = True
        write_json(path, definition)
    return {"wax": wax, "scrape": scrape, "unwax": unwax, "weathering": next_age,
            "wax_item_used_on_block": criterion,
            "sdk_gaps": (["BlockUpdateFlags has no immediate client redraw flag for Java Block.UPDATE_IMMEDIATE"] if immediate else [])
                        + ["A gate cover asks its arbitrary block for getStateForPlacement at the clicked cell and unions the resulting outline with the gate shape. LevelRef::block_shape can read a supplied state's outline in an empty server context. Horizon offers state_for_placement for the block being placed and blockstate-declared shapes, without querying placement for arbitrary blocks or shape callbacks keyed by saved per-cell data. Gate-cover aging, waxing and scraping therefore need the original placement and outline layer."]}

