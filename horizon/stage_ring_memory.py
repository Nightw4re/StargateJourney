"""Convert the Goa'uld transport controller's memory crystal buttons."""
import json
import re

from stage_assets import stage_translations
from stage_crystal_memory import method


def extract(panel, button):
    page = method(panel, "setButtonsFromMemoryCrystal")
    def number(pattern, code):
        m = re.search(pattern, code)
        if not m:
            raise ValueError(f"Unknown Java ring memory layout: {pattern}")
        return int(m[1])
    size = number(r"int start = (\d+) \* page;", page)
    width = number(r"for\(int i = 0; i < (\d+); i\+\+\)", page)
    short = number(r"if\(list.size\(\) > (\d+)\)", page)
    back = number(r"buttons.set\((\d+), page == 0 \? TransporterControllerButton.returnButton", page)
    forward = number(r"buttons.set\((\d+), pageForwardButton\(start \+", page)
    final = number(r"loadButtonFromMemoryCrystal\(server, list, start \+ (\d+)\)", page)
    if not (size == width == final and {back,forward} == {width,width+1} and short == width+1
            and f"buttons.set({forward}, pageForwardButton(start + {width} < list.size()))" in page
            and f"buttons.set({forward}, loadButtonFromMemoryCrystal(server, list, start + {width}))" in page):
        raise ValueError("Unknown Java memory page navigation")

    opening = method(panel, "memoryButton")
    supported = re.search(r"countMemoryEntriesOfType\(stack, ([^)]*)\)", opening)
    if not supported or re.findall(r"MemoryEntry.Type.(\w+)", supported[1]) != ["TRANSPORTER_ID", "COORDINATES"]:
        raise ValueError("Unknown transport controller memory selection")
    selection = method(panel, "loadButtonFromMemoryCrystal")
    action = method(panel, "memoryTransportButton")
    if not all(expr in selection for expr in ("getTransporter(transporterID.entry())", "coords.asVec3()")) or not all(
        expr in action for expr in ("setCloseScreen(true)", "startIDTransport(button.transporterID())", "startCoordTransport(button.coords())")
    ):
        raise ValueError("Unknown ring memory destination or action")

    def key(expr):
        found = re.search(r'Component.translatable\("([^"]+)"', expr)
        if not found:
            raise ValueError("Unknown Java ring memory tooltip")
        return found[1]
    disabled = re.findall(r'ButtonStatus.DISABLED\).setTooltip\(Component.translatable\("([^"]+)"', selection)
    if len(disabled) != 3:
        raise ValueError("Unknown Java ring memory failure feedback")
    keys = {"MEMORY_ENTRIES": key(opening), "INVALID_ID": disabled[0], "INVALID_LOCATION": disabled[1],
            "NO_ENTRY": disabled[2], "NEXT_LABEL": key(method(button,"pageForwardButton")),
            "PREVIOUS_LABEL": key(method(button,"pageBackButton"))}
    frames = {mode:number(r"\b"+mode+r"\((\d+),",button) for mode in ("MEMORY","PAGE_FORWARD","PAGE_BACK")}
    return {"stride": size, "short": short, "back": back, "forward": forward, "labels": keys, "frames": frames}


def generate(stage, panel, button, assets, count):
    spec = extract(panel, button)
    if spec["stride"] + 2 != count:
        raise ValueError("Java memory page and registered controller size differ")
    keys = spec["labels"]
    stage_translations(assets, stage / "assets/sgjourney", keys.values())
    lines = [f"pub const {k.upper()}: usize = {spec[k]};" for k in ("stride", "short", "back", "forward")]
    lines.extend(f"pub const {k}: i32 = {v};" for k,v in spec["frames"].items())
    lines.extend(f"pub const {k}: &str = {json.dumps(v)};" for k,v in keys.items())
    lines.append("""#[derive(Clone,Copy,Debug,PartialEq,Eq)]
pub enum Cell { Entry(usize), Back, Previous(usize), Next(usize,bool) }

pub fn cells(size: usize, requested_page: usize) -> [Cell; STRIDE+2] {
    let page = if size <= SHORT { 0 } else { requested_page.min(size.saturating_sub(1) / STRIDE) };
    let start = page * STRIDE;
    let mut result = std::array::from_fn(|i| Cell::Entry(start+i));
    result[BACK] = if page == 0 { Cell::Back } else { Cell::Previous(page-1) };
    result[FORWARD] = if size > SHORT { Cell::Next(page+1, start+STRIDE < size) }
                      else { Cell::Entry(start+STRIDE) };
    result
}""")
    (stage / "src/ring_memory_generated.rs").write_text("\n".join(lines)+"\n", encoding="utf-8")
    return spec

