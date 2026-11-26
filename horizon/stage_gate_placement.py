"""Extract the user feedback and check the placement policy used by the native gate."""
import json
import re
from stage_assets import stage_translations
from stage_mesh import methods, source


def generate(java, assets, pack):
    item = source(java / "common/items/blocks/StargateBlockItem.java")
    placement = next(methods(item, "canPlace", "boolean"), "")
    pattern = (r"for\(StargatePart part : stargateBlock\.getParts\(\)\)\s*\{\s*"
               r"if\(!part\.equals\(StargatePart\.BASE\) && !level\.getBlockState\("
               r"part\.getRingPos\(blockpos, context\.getHorizontalDirection\(\)\.getOpposite\(\), orientation\)\)"
               r"\.canBeReplaced\(context\)\)\s*\{\s*if\(player != null\)\s*"
               r'player\.displayClientMessage\(Component\.translatable\("([^"]+)"\), true\);\s*return false;')
    match = re.search(pattern, placement)
    if not match:
        raise ValueError("Unsupported original StargateBlockItem companion placement rule")
    stage_translations(assets, pack, [match[1]])
    return "pub const GATE_NO_SPACE: &str = " + json.dumps(match[1]) + ";\n"

