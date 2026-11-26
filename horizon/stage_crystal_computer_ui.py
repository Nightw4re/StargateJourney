"""Stage the upstream pocket computer's main frequency screen."""
import ast
import json
import re
from pathlib import Path
from shutil import copyfile

from stage_assets import stage_translations


def capture(pattern, text):
    matches = re.findall(pattern, text, re.S)
    if len(matches) != 1:
        raise ValueError(f"Unrecognized pocket computer layout: {pattern}")
    return matches[0]


def number(expression, constants):
    """Evaluate only integer coordinates and the additions/subtractions used by Java."""
    def value(node):
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.Name) and node.id in constants:
            return constants[node.id]
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            a, b = value(node.left), value(node.right)
            return a + b if isinstance(node.op, ast.Add) else a - b
        raise ValueError(f"Unsupported pocket computer coordinate: {expression}")

    return value(ast.parse(expression.strip().replace("CrystalComputerButton.", ""), mode="eval").body)


def extract(base, main, widget, parent):
    constants = {k: int(v) for k, v in re.findall(r"\bint\s+(\w+)\s*=\s*(\d+);", base + main + widget)}
    width, height = constants["imageWidth"], constants["imageHeight"]
    def pair(x, y):
        return [number(x, constants), number(y, constants)]

    rects = {"SIZE": [width, height]}
    for key, field in (("MAIN", "mainScreenButton"), ("INSTALLED", "crystalInComputerButton"), ("HELD", "crystalInHandButton"), ("SAVE", "saveFrequencyButton")):
        source = main if key == "SAVE" else base
        method, x, y = capture(r"\b" + field + r"\s*=\s*CrystalComputerButton\.(\w+)\(([^,]+),([^,]+),", source)
        if key == "SAVE":
            xy = pair(x.removeprefix("x + "), y.strip().removeprefix("y + "))
        else:
            xy = pair(x.replace("this.width / 2", str(width // 2)), y.replace("this.height / 2", str(height // 2)))
        whuv = capture(r"\b" + method + r"\([^{}]+\)\s*\{\s*return new CrystalComputerButton\(x, y, ([^,]+), ([^,]+), ([^,]+), ([^,]+),", widget)
        rects[key] = xy + [number(expr, constants) for expr in whuv]
    edit = capture(r"new CrystalComputerEditBox\(font, x \+ ([^,]+), y \+ ([^,]+), ([^,]+), ([^,]+),", main)
    rects["EDIT"] = [number(expr, constants) for expr in edit]
    keys = {}
    for name, method, expr in (("TITLE","drawCenteredString",r"crystalStack\.getHoverName\(\)"),
            ("FREQUENCY","drawString",r'Component\.translatable\("([^"]+)"\)\.append\(":"\)'),
            ("EMPTY","drawCenteredString",r'Component\.translatable\("([^"]+)"\)')):
        match = capture(r"graphics\."+method+r"\(font, "+expr+r", x \+ (\d+), y \+ (\d+), 0xffffff\)", main)
        rects[name] = list(map(int, match[-2:]))
        if name != "TITLE":
            keys[name] = match[0]
    keys["SAVE"] = capture(r'saveFrequencyButton = .*?Component\.translatable\("([^"]+)"\)', main)
    prefix = capture(r'return Component\.translatable\("([^"]+)" \+ messageType,\s*crystalStack\.getDisplayName\(\)\)', base)
    for name, stack in (("INSTALLED","crystalInComputer"), ("HELD","crystalInHand")):
        suffix = capture(r'crystalFeedback\(' + stack + r', "([^"]+)"\)', base)
        keys[name] = prefix + suffix
        keys[name + "_MISSING"] = prefix + suffix + capture(r'if\(crystalStack\.isEmpty\(\)\)\s*return Component\.translatable\("[^"]+" \+ messageType \+ "([^"]+)"\)', base)
    keys["MAIN"] = capture(r'mainScreenButton = .*?Component\.translatable\("([^"]+)"\)', base)
    frames = capture(r'if\(!this.active\)\s*return (\d+);\s*return isHovered \? (\d+) : (\d+);', parent)
    rects["FRAMES"] = list(map(int, frames))
    return rects, keys


def stage(project_root, stage_dir):
    java = project_root / "src/main/java/net/povstalec/sgjourney/client"
    assets = project_root / "src/main/resources/assets/sgjourney"
    pack = stage_dir / "assets/sgjourney"
    def read(path):
        return (java / path).read_text(encoding="utf-8-sig")
    base, main, widget, parent = map(read, [
        "screens/crystal_computer/PocketCrystalComputerScreen.java",
        "screens/crystal_computer/PocketCrystalComputerMainScreen.java",
        "widgets/crystal_computer/CrystalComputerButton.java", "widgets/SGJourneyButton.java"])
    rects, keys = extract(base, main, widget, parent)
    lines = [f"pub const {key}: [f32; {len(values)}] = {list(map(float, values))};" for key, values in rects.items()]
    initial = capture(r"new PocketCrystalComputerMainScreen\(interactionHand, PocketCrystalComputerScreen.SelectedCrystal\.(\w+)\)", read("ClientAccess.java"))
    selection = {"NONE": "None", "CRYSTAL_IN_COMPUTER": "Some(0)", "CRYSTAL_IN_HAND": "Some(1)"}
    if initial not in selection:
        raise ValueError(f"Unrecognized initial pocket computer target: {initial}")
    lines.append(f"pub const INITIAL_SELECTION: Option<usize> = {selection[initial]};")
    textures = []
    for name, source in (("GUI", base), ("WIDGETS", widget)):
        path = Path(capture(r'sgjourneyLocation\("textures/(gui/[\w/]+\.png)"\)', source))
        target = pack / "textures" / path
        textures.append(target.relative_to(pack).as_posix())
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(assets / "textures" / path, target)
        lines.append(f'pub const {name}: &str = "sgjourney:{path.with_suffix("").as_posix()}";')
    for key, text in keys.items():
        lines.append(f"pub const {key}_KEY: &str = {json.dumps(text)};")
    stage_translations(assets, pack, keys.values())
    out = stage_dir / "src/crystal_computer_ui_generated.rs"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"page": "frequency", "size": rects["SIZE"], "targets": ["installed", "other_hand"],
            "originalTextures": textures,
            "generatedModule": "src/crystal_computer_ui_generated.rs"}
