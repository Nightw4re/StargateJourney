"""Convert the Java gate aperture scan, obstruction predicate and config default."""
import ast
import json
import re

from stage_creative_settings import Settings
from stage_mesh import source


def capture(pattern, text, label):
    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"Unsupported gate obstruction {label}")
    return match


def predicate_mask(expression):
    # Each bit is one combination of replaceable, stargate, shield and source lava.
    atoms = ("state.canBeReplaced()", "state.getBlock()instanceofAbstractStargateBlock",
             "state.getBlock()instanceofAbstractShieldingBlock", "state.getFluidState().is(Fluids.LAVA)")
    for i, atom in enumerate(atoms):
        expression = expression.replace(atom, str(sum(1 << n for n in range(16) if n & (1 << i))))
    expression = expression.replace("&&", "&").replace("||", "|").replace("!", "~")

    def bits(node):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            return ~bits(node.operand)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.BitAnd, ast.BitOr)):
            left, right = bits(node.left), bits(node.right)
            return left & right if isinstance(node.op, ast.BitAnd) else left | right
        raise ValueError("Unsupported gate obstruction predicate")

    try:
        return bits(ast.parse(expression, mode="eval").body) & 0xffff
    except SyntaxError as exc:
        raise ValueError("Unsupported gate obstruction predicate") from exc


def obstruction_options(common):
    """Return (key, default, min, max) for the base Java gate and its Tollan override."""
    schema = Settings(common)
    options = []
    for owner in ("AbstractStargateEntity", "TollanStargateEntity"):
        java = source(common / "block_entities/stargate" / (owner + ".java"))
        field = capture(r"\bint\s+getMaxObstructiveBlocks\s*\(\s*\)\s*\{\s*return\s+"
                        r"CommonStargateConfig\.(\w+)\.get\(\);\s*\}", java, owner + " setting")[1]
        key = schema.reference("CommonStargateConfig", field)
        kind, default, low, high = schema.rows[key]
        if kind != "Number" or low < 0 or high > 2**31 - 1:
            raise ValueError(f"Unsupported Java obstruction count range: {key}")
        options.append((key, default, low, high))
    return tuple(options)


def stage_obstruction(java, destination):
    common = java / "common"
    read = lambda path: path.read_text(encoding="utf-8-sig")
    entity = re.sub(r"\s+", "", read(common / "block_entities/stargate/AbstractStargateEntity.java"))
    method = capture(r"booleanisObstructed\(\)\{(.*?)returnobstructingBlocks>=getMaxObstructiveBlocks\(\);", entity, "scan")[1]
    if ("getDirection().getAxis()==Direction.Axis.X?Direction.SOUTH:Direction.EAST" not in method
            or "centerPos.relative(direction,width).relative(Orientation.getCenterDirection(getDirection(),getOrientation()),height)" not in method):
        raise ValueError("Unsupported gate obstruction scan orientation")
    bounds = []
    for axis in ("width", "height"):
        low, high = capture(rf"for\(int{axis}=(-?\d+);{axis}<=(-?\d+);{axis}\+\+\)", method, axis).groups()
        bounds.append(range(int(low), int(high) + 1))
    center = int(capture(r"centerPosition=mainBlockPos.relative\(centerDirection,(\d+)\)", entity, "center")[1])
    offsets = [(w, center + h) for w in bounds[0] for h in bounds[1]]
    expr = capture(r"if\((.+?)\)obstructingBlocks\+\+;", method, "predicate")[1]
    mask = predicate_mask(expr)
    standard, _ = obstruction_options(common)
    limit = standard[1]
    parents = {}
    for path in (common / "blocks").rglob("*.java"):
        parents.update(re.findall(r"\bclass\s+(\w+)\s+extends\s+(\w+)", read(path)))
    namespace = capture(r'\bMODID\s*=\s*"([a-z0-9_]+)"', read(java / "StargateJourney.java"), "namespace")[1]
    registered = re.findall(r'DeferredBlock<(\w+)>\s+\w+\s*=\s*(?:BLOCKS\.register|register\w*)\("([a-z0-9_]+)"', read(common / "init/BlockInit.java"))
    tollan = [f"{namespace}:{name}" for kind, name in registered if kind == "TollanStargateBlock"]
    if len(tollan) != 1:
        raise ValueError("Review Java Tollan base block registration")
    groups = {"AbstractStargateBlock": [], "AbstractShieldingBlock": []}
    for kind, name in registered:
        while kind in parents and kind not in groups:
            kind = parents[kind]
        if kind in groups:
            groups[kind].append(f"{namespace}:{name}")
    if not offsets or not all(groups.values()):
        raise ValueError("Empty gate obstruction geometry or block class registration")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        "// Generated from AbstractStargateEntity.isObstructed and its registered block types.\n"
        f"pub(super) const OFFSETS: &[(i32, i32)] = &{offsets!r};\n"
        f"pub(super) const TOLLAN_BASE: &str = {json.dumps(tollan[0])};\n"
        f"pub(super) const LIMIT: usize = {limit};\n"
        f"pub(super) const PREDICATE: u16 = {mask};\n"
        f"pub(super) const GATE_BLOCKS: &[&str] = &{json.dumps(sorted(groups['AbstractStargateBlock']))};\n"
        f"pub(super) const SHIELD_BLOCKS: &[&str] = &{json.dumps(sorted(groups['AbstractShieldingBlock']))};\n",
        encoding="utf-8")
    return offsets, limit, mask

