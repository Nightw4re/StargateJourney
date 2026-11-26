"""Generate memory page widgets, hit boxes and strings from the Java screens."""
import json
import re

from stage_crystal_computer_ui import capture, number
from stage_assets import stage_translations
from conversion_inventory import without_comments


def compile_layout(pages, widget):
    """Evaluate row expressions at consecutive rows to retain Java's row spacing."""
    output, keys = [], set()
    enabled = {}

    def array(name, numbers):
        output.append(f"pub const {name}: [f32; {len(numbers)}] = {list(map(float, numbers))};")

    def literal(name, value):
        output.append(f"pub const {name}: &str = {json.dumps(value)};")

    def geometry(expression, row):
        expression = re.sub(r"\bposIndex\s*\*\s*(\d+)", lambda m: str(row * int(m[1])), expression)
        expression = re.sub(r"(\d+)\s*\*\s*(\w+)", lambda m: str(int(m[1]) * number(m[2], constants)), expression)
        return number(expression, {**constants, "x": 0, "y": 0})

    for page, code in pages.items():
        code = without_comments(code)
        claimed = set()
        constants = {key: int(val) for key, val in re.findall(r"\bint\s+(\w+)\s*=\s*(\d+);", widget + code)}
        calls = list(re.finditer(r"CrystalComputerButton\.(\w+)\((x[^,]+),\s*(y[^,]+),([\s\S]*?button\s*->\s*[^;]+;)", code))
        if page == "main":
            count, upper, stride = capture(r"index = page \* (\d+); index <= list.size\(\) && i < (\d+); index = \+\+i \+ page \* (\d+)", code)
            if len({count, upper, stride}) != 1 or int(count) < 1:
                raise ValueError("Unsupported memory list pagination")
            output.append(f"pub const ROWS: usize = {count};")
        specs = {
            "main": {"editEntry(": "ENTRY", "copyEntry(": "COPY", "pasteEntry(": "PASTE", "deleteEntry(": "DELETE",
                     "logicIndex - 1)": "UP", "logicIndex + 1)": "DOWN", "previousPage(": "PREV",
                     "nextPage(": "NEXT", "stopCopy(": "CANCEL_COPY", "createEntry(": "NEW", "pasteNewEntry(": "PASTE_NEW"},
            "edit": {"editEntry()": "RENAME", "setScreen(mainScreen)": "CANCEL_EDIT"},
            "delete": {"deleteEntry()": "CONFIRM", "setScreen(mainScreen)": "CANCEL_DELETE"},
            "save": {"new CoordinateEntry(": "COORD", "new TransporterIDEntry(": "TRANSPORT", "button -> {}": "GATE"},
            "create": {},
        }[page]
        for action, name in specs.items():
            matches = [match for match in calls if action in match[4].split("button ->")[-1] or action == "button -> {}" and action in match[4]]
            if len(matches) != 1:
                raise ValueError(f"Unrecognized {page} memory action {action}")
            claimed.add(matches[0].start())
            method, x, y, args = matches[0].groups()
            whuv = capture(r"\b" + method + r"\([^{}]+\)\s*\{\s*return new CrystalComputerButton\(x, y, ([^,]+), ([^,]+), ([^,]+), ([^,]+),", widget)
            array(name, [geometry(x, 0), geometry(y, 0), *(number(expr, constants) for expr in whuv), geometry(y, 1) - geometry(y, 0)])
            if page == "main":
                predicate = re.sub(r"/\*.*?\*/", "", args.split(",", 1)[0]).strip()
                tokens = re.findall(r"isPasting\(\)|[A-Za-z_]+\w*|\d+|!=|==|&&|\|\||[!()+*<>-]", predicate)
                names = {
                    "true": "true", "false": "false", "isPasting()": "pasting", "hasFreeSpace": "free",
                    "copiedIndex": "copied_index", "logicIndex": "index", "copiedCrystal": "copied_hand",
                    "selectedCrystal": "hand", "listSize": "count", "entriesTotal": "(count + 1)", "page": "page",
                }
                if "".join(tokens) != re.sub(r"\s+", "", predicate) or any(t[0].isalpha() and t not in names for t in tokens):
                    raise ValueError(f"Unknown activation rule for {name}: {predicate}")
                enabled[name] = " ".join(names.get(t, t) for t in tokens)
            texts = re.findall(r'Component.translatable\("([^"]+)"', args)
            keys.update(texts)
            if texts:
                literal(name + "_KEY", texts[0])
                if name == "GATE":
                    literal("GATE_REASON", texts[1])
        # The frequency page has its own converter. The four inert icons on the
        # empty-entry row share textures and slots with their live counterparts.
        for method in ("copyButton", "deleteButton", "moveUpButton", "moveDownButton") if page == "main" else ():
            inert = [call for call in calls if call[1] == method and call.start() not in claimed
                     and re.match(r"\s*false\s*,", call[4]) and re.search(r"button\s*->\s*\{\s*\}\s*\)", call[4])]
            if len(inert) != 1:
                raise ValueError(f"Unsupported {page} empty-row {method}")
            claimed.add(inert[0].start())
        if page == "main":
            frequency = [call for call in calls if call[1] == "smallButton"
                         and re.search(r"button\s*->\s*setFrequencyAndClose\(\)\s*\)", call[4])]
            if len(frequency) != 1:
                raise ValueError("Unrecognized frequency save button in main")
            claimed.add(frequency[0].start())
        factories = list(re.finditer(r"\bCrystalComputerButton\.(\w+)\s*\(", code))
        for call in factories:
            if call.start() not in claimed:
                raise ValueError(f"Unsupported {page} memory screen button: {call[1]} at line {code.count(chr(10), 0, call.start()) + 1}")

        # Catch registrations that use another widget class or a named helper
        # and consequently would never match the Java button factory above.
        registered = re.finditer(r"\b(addRenderableWidget|addWidget|addRenderableOnly|addRemovableButton)\s*\(\s*", code)
        for registration in registered:
            arg = code[registration.end():]
            if registration[1] == "addRemovableButton" and arg.startswith("CrystalComputerButton button)"):
                continue  # wrapper method declaration in MainScreen
            if registration[1] == "addRenderableWidget" and (
                page in ("main", "edit", "save") and arg.startswith("new CrystalComputerEditBox(")
                or page == "main" and arg.startswith("button);")
                or page == "save" and arg.startswith("saveButtons.get(saveButtons.size() - 1))")
            ):
                continue
            factory = re.match(r"(?:\w+\s*=\s*)?(CrystalComputerButton\.)", arg)
            if factory and registration.end() + factory.start(1) in claimed:
                continue
            raise ValueError(f"Unsupported {page} memory screen widget at line {code.count(chr(10), 0, registration.start()) + 1}")

        if page in ("edit", "save"):
            rect = capture(r'new CrystalComputerEditBox\(font, ([^,]+), ([^,]+), ([^,]+), ([^,]+),', code)
            array(page.upper() + "_FIELD", [geometry(v, 0) for v in rect])
            limit = capture(r"editBox.setMaxLength\((\d+)\)", code)
            output.append(f"pub const {page.upper()}_LIMIT: usize = {limit};")
        if page in ("edit", "save", "create"):
            for label in re.finditer(r'graphics\.draw(?:CenteredString|String)\(font, Component\.(translatable|literal)\("([^"]+)"\)[^\n]*?, x \+ (\d+), y \+ (\d+),', code):
                how, text, x, y = label.groups()
                name = page.upper() + "_" + (text.rsplit(".", 1)[-1].upper() if how == "translatable" else "PLACEHOLDER")
                array(name, [int(x), int(y)])
                literal(name + "_KEY", text)
                if how == "translatable":
                    keys.add(text)
    if enabled:
        output.extend([
            "#[derive(Clone, Copy)]",
            "pub enum Control {" + ", ".join(enabled) + "}",
            "pub struct RowState { pub index: i32, pub count: i32, pub page: i32, pub hand: i32,",
            "    pub copied_index: i32, pub copied_hand: i32, pub pasting: bool, pub free: bool }",
            "impl RowState { pub fn enabled(&self, control: Control) -> bool {",
            "let &Self {index,count,page,hand,copied_index,copied_hand,pasting,free} = self;",
            "match control {",
            *(f"    Control::{name} => {expr}," for name, expr in enabled.items()),
            "} } }",
        ])
    return "\n".join(output) + "\n", keys


def check_inherited_controls(code):
    code = without_comments(code)
    expected = {"mainScreenButton": "mainScreenButton", "crystalInComputerButton": "switchTargetButton",
                "crystalInHandButton": "switchTargetButton"}
    pattern = r"\b(\w+)\s*=\s*CrystalComputerButton\.(\w+)\s*\("
    bindings = re.findall(pattern, code)
    factories = re.findall(r"\bCrystalComputerButton\.\w+\s*\(", code)
    registered = re.findall(r"\b(?:addRenderableWidget|addWidget|addRenderableOnly)\s*\(\s*([^\n;]+)", code)
    if (sorted(bindings) != sorted(expected.items()) or len(factories) != len(bindings)
            or sorted(arg.strip() for arg in registered) != sorted(name + ")" for name in expected)):
        raise ValueError("Unsupported inherited pocket computer screen widget")


def stage(project, stage_dir):
    client = project / "src/main/java/net/povstalec/sgjourney/client"
    screens = client / "screens/crystal_computer"
    check_inherited_controls((screens / "PocketCrystalComputerScreen.java").read_text(encoding="utf-8-sig"))
    pages = {name: (screens / f"PocketCrystalComputer{name.title()}Screen.java").read_text(encoding="utf-8-sig")
             for name in ("main", "edit", "delete", "save", "create")}
    widget = (client / "widgets/crystal_computer/CrystalComputerButton.java").read_text(encoding="utf-8-sig")
    rust, keys = compile_layout(pages, widget)
    path = stage_dir / "src/crystal_memory_ui_generated.rs"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rust, encoding="utf-8")
    stage_translations(project / "src/main/resources/assets/sgjourney", stage_dir / "assets/sgjourney", keys)
    return {"pages": sorted(pages),
            "convertedScreens": sorted(f"PocketCrystalComputer{name.title()}Screen" for name in pages),
            "generatedModule": path.relative_to(stage_dir).as_posix()}

