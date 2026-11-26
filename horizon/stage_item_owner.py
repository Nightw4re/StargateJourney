"""Convert the nullable LivingEntity guard in a Java item property to a native model select."""
from stage_machine_harvest import method


def requires_owner(java, stack_test, value):
    guard = "if(" + stack_test + ")return" + value + ";return0;"
    actual = method(java, "unclampedCall")
    if actual == guard:
        return False
    if actual == guard.replace("if(", "if(entity!=null&&", 1):
        return True
    raise ValueError("Review the original item property owner predicate")


def select_owner(required, held, empty):
    if not required:
        return held
    # Horizon SelectProperty::MainHand returns None without a living OwnerState.
    # Both values are exhaustive, so every living holder uses the original property.
    return {"type":"minecraft:select", "property":"minecraft:main_hand",
            "cases":[{"when":["left","right"], "model":held}], "fallback":empty}
