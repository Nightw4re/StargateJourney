"""Check the original stop-motion keypad controller and export per-family parameters."""
import re
from stage_mesh import source, methods

def profile(java,kind):
    root=java/"common/block_entities/stargate"
    family=source(root/(kind+"StargateEntity.java"))
    base=source(root/"StopMotionStargateEntity.java")
    def center(controller):
        body=next(methods(controller,"dhdEngageStargate",r"StargateInfo\.FeedbackMessage"))
        body=body.replace("canEngage != CanEngage.NO","canEngage").replace("canEngage = CanEngage.READY","canEngage = true")
        return re.sub(r"\s+","",body)
    if center(base)!=center(source(root/"UniverseStargateEntity.java")):
        raise ValueError("Stop-motion center button no longer matches the compiled Universe operations")
    if "addressBuffer.getLength() > symbolBuffer" not in base or "GateVariantRules.stepSymbol(currentSymbol, step, maxSymbolIndex)" not in base:
        raise ValueError("Changed stop-motion pending state or wrapped movement")
    max_slot=int(re.search(r"TOTAL_SYMBOLS,\s*\d+,\s*(\d+)\)",family)[1])
    count=int(re.search(r"TOTAL_SYMBOLS = (\d+)",family)[1])
    is_pegasus="currentSymbol == getChevronPosition(symbolBuffer + 1)" in family
    if is_pegasus:
        if "GateVariantRules.pegasusClockwise(symbolBuffer) && !passedOver" not in family:raise ValueError("Changed Pegasus alternate lap")
        wait=0
    else:
        if "currentSymbol == symbolMap.getOriginalSymbol(addressBuffer.symbolAt(symbolBuffer))" not in family or "spinDirection()" not in family or ".opposite()" not in family:raise ValueError("Changed Andromeda target and direction")
        wait=int(re.search(r"MAX_WAIT_TICKS = (\d+)",family)[1])
    return f"Some(super::StopProfile{{count:{count},max_slot:{max_slot},pegasus:{str(is_pegasus).lower()},wait:{wait}}})"
