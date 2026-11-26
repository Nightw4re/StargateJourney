"""Translate the gate branch of ForgeEvents.onEntityJoinLevel and its cable config."""
import json
import re

from stage_machine_harvest import method
from stage_mesh import source


def stage(common, package):
    events = source(common / "events/ForgeEvents.java")
    body = method(events, "onEntityJoinLevel")
    if "if(level.isClientSide())return;" not in body:
        raise ValueError("Review ForgeEvents server-side lightning guard")
    resolver = method(events, "getStargateAtPos")
    if resolver != ("if(blockstate.getBlock()instanceofAbstractStargateBlockstargateBlock)"
                    "returnstargateBlock.getStargate(level,pos,blockstate);returnnull;"):
        raise ValueError("Review ForgeEvents lightning gate resolution")
    # Translate the branch as a unit. A changed lookup, ordering, filter or payment
    # must not accidentally match just because the configuration field still exists.
    pattern = (
        r"if\(entityinstanceofLightningBoltlightning\)\{Vec3vec3=lightning.position\(\);"
        r"BlockPosstrikePosition=newBlockPos\((?P<coordinates>.*?)\);"
        r"List<AbstractStargateEntity<\?>>list=newArrayList<>\(\);"
        r"BlockStateblockstate=level.getBlockState\(strikePosition\);"
        r"AbstractStargateEntity<\?>stargateCandidate=getStargateAtPos\(level,strikePosition,blockstate\);"
        r"if\(stargateCandidate!=null\)list.add\(stargateCandidate\);"
        r"for\(Directiondirection:Direction.values\(\)\)\{BlockPospos=strikePosition.relative\(direction\);"
        r"BlockStatestate=level.getBlockState\(pos\);"
        r"AbstractStargateEntity<\?>stargate=getStargateAtPos\(level,pos,state\);"
        r"if\(stargate!=null\)list.add\(stargate\);\}"
        r"Set<AbstractStargateEntity<\?>>set=newHashSet<>\(list\);"
        r"set.forEach\(stargate->stargate.energyStorage.receiveLongEnergy\("
        r"CommonCableConfig\.(?P<config>\w+)\.get\(\),false\)\);\}"
    )
    match = re.search(pattern, body)
    if not match:
        raise ValueError("Review ForgeEvents lightning scope, deduplication or energy transfer")
    coordinates = []
    for expression in match["coordinates"].split(","):
        coordinate = re.fullmatch(
            r"\(int\)Math.round\(vec3\.([xyz])(?:([+-])([\d.]+(?:[eE][+-]?\d+)?)[dD]?)?\)", expression)
        if coordinate is None:
            raise ValueError("Unsupported lightning strike coordinate: " + expression)
        axis, sign, offset = coordinate.groups()
        adjustment = f" {sign} {float(offset)!r}" if sign else ""
        coordinates.append(f"java_round(at[{ 'xyz'.index(axis) }]{adjustment})")
    if len(coordinates) != 3:
        raise ValueError("Expected three ForgeEvents strike coordinates")
    config = source(common / "config/CommonCableConfig.java")
    field = match["config"]
    binding = re.search(r"\b" + re.escape(field) + r'\s*=\s*server\b[^;]*?'
                        r'\.defineInRange\("server\.([^"]+)",\s*([\d_]+)L?,\s*0L?,\s*Long.MAX_VALUE\)', config)
    if not binding:
        raise ValueError("Unsupported ForgeEvents lightning charge config " + field)
    key = binding[1]
    charge = int(binding[2].replace("_", ""))
    (package / "src/gate_lightning_generated.rs").write_text(
        "// From ForgeEvents.onEntityJoinLevel and CommonCableConfig.\n"
        f"const LIGHTNING_ENERGY: i64 = {charge};\n"
        f"const LIGHTNING_SETTING: &str = {json.dumps(key)};\n"
        "fn visit_gates(at: [f64; 3], mut resolve: impl FnMut(Pos) -> Option<Pos>) -> BTreeSet<Pos> {\n"
        f"    let strike = [{', '.join(coordinates)}];\n"
        "    let adjacent = Direction::ALL.map(|direction| {\n"
        "        let step = direction.normal();\n"
        "        std::array::from_fn(|axis| strike[axis].wrapping_add(step[axis]))\n"
        "    });\n"
        "    std::iter::once(strike).chain(adjacent).filter_map(&mut resolve).collect()\n"
        "}\n", encoding="utf-8")
    return {"energy_per_distinct_gate": charge, "config": field,
            "source_event": "ForgeEvents.onEntityJoinLevel",
            "deferred_visual_only": (
                "ForgeEvents.onEntityJoinLevel reads every LightningBolt's fractional position. In the pinned Horizon "
                "client, game/entities/lightning.rs::spawn_bolt keeps visual-only bolts in its bolt list and skips "
                "the full-position lightning_strike game event. Hooks::lightning_strike exposes a cancellable "
                "pre-strike integer cell. Charging from that callback can charge canceled strikes and cannot "
                "reproduce the Java rounding of the confirmed strike position."
            )}
