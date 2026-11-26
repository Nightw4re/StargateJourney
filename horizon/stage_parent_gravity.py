"""Translate the gravity branch in the Java entity tick. Unsupported source changes fail staging."""
import ast
import re

from stage_machine_harvest import method
from stage_mesh import source


def numeric(expression, variables):
    def emit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return repr(float(node.value))
        if isinstance(node, ast.Name) and node.id in variables:
            return variables[node.id]
        if isinstance(node, ast.Attribute) and ast.unparse(node) == "Math.PI":
            return "std::f64::consts::PI"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return "(-" + emit(node.operand) + ")"
        if isinstance(node, ast.BinOp) and type(node.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div):
            op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}[type(node.op)]
            return f"({emit(node.left)} {op} {emit(node.right)})"
        if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
            op = {"Math.abs": "abs", "Math.sin": "sin", "Math.cos": "cos"}.get(ast.unparse(node.func))
            if op:
                return f"({emit(node.args[0])}).{op}()"
        raise ValueError(f"Unsupported Java parent gravity expression {expression}")
    return emit(ast.parse(expression, mode="eval").body)


def component(expression, variables):
    if "?" not in expression:
        return numeric(expression, variables)
    condition, yes, no = re.fullmatch(r"([^?]+)\?([^:]+):(.+)", expression).groups()
    left, op, right = re.fullmatch(r"(.+?)(<=|>=|==|<|>)(.+)", condition).groups()
    return ("if " + numeric(left, variables) + " " + op + " " + numeric(right, variables) +
            " { " + numeric(yes, variables) + " } else { " + numeric(no, variables) + " }")


def stage(common, output):
    code = method(source(common / "events/ForgeEvents.java"), "onEntityTick")
    start = code.index("doubleparentGravity=")
    match = re.fullmatch(
        r"doubleparentGravity=level.isClientSide\(\)\?SpaceLocation.currentGravity:"
        r"SpaceLocation.fromDimension\(level.getServer\(\),level.dimension\(\)\).getParentGravity\(\);"
        r"if\(parentGravity==0.0\)return;"
        r"if\(entityinstanceofPlayerplayer\)\{if\((?P<exclusions>.*?)\)return;\}"
        r"longdaytime=\(level.getDayTime\(\)\+(-?\d+)\)%(\d+);"
        r"doublepercentage=\(double\)daytime/(\d+);"
        r"doublesin=([^;]+);doublecos=([^;]+);"
        r"Vec3gravityVector=newVec3\(([^,]+),([^,]+),([^;]+)\);"
        r"Vec3movementVector=entity.getDeltaMovement\(\);movementVector=movementVector.add\(gravityVector\);"
        r"entity.setDeltaMovement\(movementVector\);entity.fallDistance=entity.fallDistance\*\(float\)\(([^;]+)\);",
        code[start:])
    if not match:
        raise ValueError("Review ForgeEvents.onEntityTick parent gravity decision or tick operations")
    exclusions, offset, period, scale, sine, cosine, x, y, z, fall = match.groups()
    atoms = {"player.isCreative()": "creative", "player.getAbilities().flying": "flying",
             "player.isSpectator()": "spectator", "player.isFallFlying()": "gliding"}
    parts = re.split(r"(&&|\|\|)", exclusions)
    if any(part not in atoms for part in parts[::2]):
        raise ValueError("Unknown gravity player exemption")
    skips = " ".join(atoms.get(part, part) for part in parts)
    if int(period) <= 0 or int(scale) <= 0:
        raise ValueError("Invalid parent gravity clock scale")
    scope = {"percentage": "phase", "parentGravity": "gravity", "sin": "sine", "cos": "cosine"}
    output.write_text(
        "// Generated from ForgeEvents.onEntityTick.\n"
        "fn skip(gravity:f64, creative:bool, flying:bool, spectator:bool, gliding:bool) -> bool {\n"
        f"    gravity == 0.0 || {skips}\n}}\n"
        "fn forces(day:i64, gravity:f64) -> ([f64;3], f32) {\n"
        f"    let phase=(day.wrapping_add({offset}) % {period}) as f64 / {int(scale)}.0;\n"
        f"    let sine={numeric(sine, scope)};\n    let cosine={numeric(cosine, scope)};\n"
        f"    ([{', '.join(component(value, scope) for value in (x,y,z))}], {numeric(fall, scope)} as f32)\n"
        "}\n", encoding="utf-8")
