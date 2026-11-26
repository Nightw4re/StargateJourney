"""Resolve the Common configuration and the signed Java int timeout calculation."""
import re

from stage_creative_settings import Settings
from stage_machine_harvest import method
from stage_mesh import source


def declaration(common):
    gate = source(common/"sgjourney/stargate/SGJourneyStargate.java")
    initializer = re.search(r"\bstatic\s+final\s+int\s+MAX_OPEN_TIME\s*=\s*CommonStargateConfig\.(\w+)"
                            r"\.get\(\)\s*\*\s*(\d+)\s*;", gate)
    if not initializer:
        raise ValueError("Review SGJourneyStargate.MAX_OPEN_TIME units and type")
    for code, qualifier in [(gate, ""), (source(common/"sgjourney/stargate/SpawnerStargate.java"), "SGJourneyStargate.")]:
        if method(code,"requiresEnergyBypass") != f"returnConnectionRules.exceedsOpenTime(openTime,{qualifier}MAX_OPEN_TIME);":
            raise ValueError("Review gate energy bypass timeout dispatch")
    return initializer[1], int(initializer[2])


def policy(common):
    field, _ = declaration(common)
    settings = Settings(common)
    key = settings.reference("CommonStargateConfig", field)
    kind, default, minimum, maximum = settings.rows[key]
    if kind != "Number" or not -2**31 <= minimum <= default <= maximum <= 2**31-1:
        raise ValueError("Expected a Java int wormhole timeout")
    return key, default, minimum, maximum


def rules(common):
    _, multiplier = declaration(common)
    return ("pub(crate) const fn open_time_ticks(seconds:i32)->i64 { "
            f"seconds.wrapping_mul({multiplier}) as i64 }}")

