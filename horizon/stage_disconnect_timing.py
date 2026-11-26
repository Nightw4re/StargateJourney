"""Evaluate the upstream disconnect opacity method and the lifetime of its two render layers."""
import re

from stage_mesh import expression, source


def timeline(java, ticks):
    model = source(java / "client/models/block_entity/WormholeModel.java")
    loader = source(java / "client/resourcepack/ResourcepackModel.java")
    values = {key: ticks[name] for key,name in (("waitTicks","wait_ticks"), ("fadeInTicks","fade_in_ticks"),
                                                ("stableTicks","stable_ticks"), ("fadeOutTicks","fade_out_ticks"))}
    def limit(field):
        found = re.search(r"this\." + field + r"\s*=\s*([^;]+);", loader)
        if not found:
            raise ValueError("Missing Java DisconnectTicks." + field)
        return expression(found[1], values)
    stop, end = limit("eventHorizonStopTicks"), limit("disconnectEndTicks")
    found = re.search(r"float\s+disconnectOpacity\([^{}]+\)\s*\{([^{}]+)\}", model)
    if not found:
        raise ValueError("Unsupported Java disconnectOpacity method")
    body = found[1].replace("disconnectTicks.","").replace("(float)","").strip()
    branch = re.compile(r"(?:else\s+)?if\s*\(ticks\s*<\s*([^()]+)\)\s*return\s+([^;]+);\s*")
    options = []
    while (match := branch.match(body)):
        options.append((expression(match[1], values), match[2]))
        body = body[match.end():]
    fallback = re.fullmatch(r"else\s+return\s+([^;]+);",body)
    if not options or not fallback:
        raise ValueError("Unsupported Java disconnectOpacity branches")
    if not 0 <= stop <= end:
        raise ValueError("Invalid Java disconnect timeline")
    alpha = []
    for tick in range(end):
        formula = next((value for limit,value in options if tick < limit),fallback[1])
        alpha.append(expression(formula, {**values, "ticks":tick}))
    return stop, alpha
