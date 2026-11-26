"""Read the connected gate mining guard that precedes per-cell cover hardness."""
import re

from stage_creative_settings import Settings
from stage_machine_harvest import method
from stage_mesh import source


def _guard(common):
    block = source(common / "blockstates/StargateBlockState.java")
    speed = method(block, "getDestroySpeed")
    pattern = (r"^if\(reader!=null&&pos!=null&&this\.getBlock\(\)instanceofAbstractStargateBlockstargateBlock\)"
               r"\{AbstractStargateEntity<\?>stargate=stargateBlock\.getStargate\(reader,pos,reader\.getBlockState\(pos\)\);"
               r"if\(stargate!=null&&(!?)CommonStargateConfig\.(\w+)\.get\(\)\)\{"
               r"StargateConnection\.Statestate=stargate\.getConnectionState\(\);"
               r"if\((!?)state\.isConnected\(\)\)return-1\.0F;\}"
               r"Optional<StargateBlockCover>blockCover=")
    guard = re.match(pattern, speed)
    if not guard:
        raise ValueError("Review StargateBlockState.getDestroySpeed guard before cover selection")
    # The overload used by normal mining exits before evaluating the tool or the cover.
    prefix = "public float getDestroyProgress("
    if prefix not in block or not method(block[block.index(prefix):], "getDestroyProgress").startswith(
            "floatdestroySpeed=getDestroySpeed(reader,pos);if(destroySpeed==-1.0F)return0.0F;"):
        raise ValueError("Review StargateBlockState mining progress for unbreakable states")
    return guard.groups()


def policy(common):
    _, field, _ = _guard(common)
    settings = Settings(common)
    key = settings.reference("CommonStargateConfig", field)
    kind, default, _, _ = settings.rows[key]
    if kind != "Bool":
        raise ValueError("Expected a boolean connected gate break policy")
    return key, bool(default)


def rules(common):
    setting_not, _, connected_not = _guard(common)
    return ("pub(crate) fn connected_gate_unbreakable(allow:bool, connected:bool)->bool { "
            f"{setting_not}allow && {connected_not}connected }}")

