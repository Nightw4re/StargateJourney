"""Read Java model expressions and bake arbitrary quad UVs for Horizon."""

import ast
import math
import operator
import re

from PIL import Image


OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
             ast.Div: operator.truediv, ast.Mod: operator.mod}


def source(path):
    return re.sub(r"/\*.*?\*/|//[^\r\n]*", "", path.read_text(encoding="utf-8-sig"), flags=re.S)


def expression(text, values, functions=None):
    """Evaluate numeric Java expressions with explicitly supported helpers."""
    text = re.sub(r"(?<=\d)[fFdD]\b", "", text.strip())
    text = re.sub(r"\b(?:this|GenericStargateModel|SGJourneyModel)\.", "", text)

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            return values[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -evaluate(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](evaluate(node.left), evaluate(node.right))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "getUsedWidth" and len(node.args) == 3 and not node.keywords):
            sides, radius, default_radius = map(evaluate, node.args)
            return 2 * default_radius * math.tan(math.pi / sides) * (radius / default_radius)
        if (functions and isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in functions and not node.keywords):
            return functions[node.func.id](*map(evaluate, node.args))
        raise ValueError(f"Unsupported Java mesh expression: {text}")

    return evaluate(ast.parse(text, mode="eval").body)


def body(text, opening):
    depth = 1
    for index in range(opening + 1, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[opening + 1:index], index + 1
    raise ValueError("Unclosed Java renderer block")


def methods(text, name, return_type="void"):
    for match in re.finditer(rf"\b{return_type} {name}\s*\([^{{]+\)\s*{{", text):
        yield body(text, match.end() - 1)[0]


def arguments(text):
    depth, start = 0, 0
    for index, character in enumerate(text):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif character == "," and depth == 0:
            yield text[start:index].strip()
            start = index + 1
    yield text[start:].strip()


def bake(image, mesh, output, group):
    output.mkdir(parents=True, exist_ok=True)
    sprites = {}
    faces = []
    for corners, uv in mesh:
        uv = tuple(round(value, 8) for value in uv)
        if uv not in sprites:
            sprite = f"{group}_{len(sprites)}"
            sprites[uv] = sprite
            # Horizon's block-entity quad accepts a rectangular sprite. Bake
            # Java's four independent UV corners into that sprite on disk.
            bake_sprite(image, uv, output / f"{sprite}.png")
        faces.append((sprites[uv], corners, 0xFFFFFF))
    return faces


def bake_sprite(image, uv, output):
    sample = tuple(value * (image.width if index % 2 == 0 else image.height)
                   for index, value in enumerate(uv))
    image.transform((32, 32), Image.Transform.QUAD, sample, Image.Resampling.NEAREST).save(output)
