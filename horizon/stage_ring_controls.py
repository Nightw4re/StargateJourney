"""Generate the control and materialization crystal page bindings from Java."""
import json
import re

from stage_assets import stage_translations
from stage_crystal_memory import method


def extract(panel, buttons, locator):
    manual = method(panel, "setButtonsForManualControl")
    material = method(panel, "setButtonsForInterdimensionalControl")
    def find(pattern, text):
        match = re.search(pattern, text)
        if not match:
            raise ValueError(f"Unknown Java transport crystal page pattern {pattern}")
        return match[1]
    def require(text, fragments):
        compact = "".join(text.split())
        for fragment in fragments:
            if "".join(fragment.split()) not in compact:
                raise ValueError(f"Unsupported Java transport crystal operation {fragment}")
    width = int(find(r"for\(int i = 0; i < (\d+); i\+\+\)", manual))
    offset = int(find(r"nextManualButton\(i \+ start \+ (\d+)\)", manual))
    back = int(find(r"buttons\.set\((\d+), pageBackButton\(\)\)", manual))
    enter = int(find(r"buttons\.set\((\d+), encodedID == null", manual))
    require(manual, [f"int start = {width} * page;", "if(page <= 0)",
                     f"buttons.set({back}, TransporterControllerButton.returnButton(this, {back})",
                     f"buttons.set({enter}, pageForwardButton(true))",
                     "encodedID.getLength() == 0", "startIDTransport(button.parent.encodedID)"])
    require(method(panel, "nextManualButton"), ["if(encodedID.canGrow())", "encodedID.addSymbol(button.index)"])
    require(method(panel, "setBaseControlCrystalPage"), ["encodedID = new TransporterID.Mutable()", "page = 0"])
    require(material, ["dimensions.add(level.dimension())", "findNearestTransportersInRegion(serverLevel, getBlockPos(), maxDiscoveryDistance()",
                       "dimensions.contains(transporterDimension)", "!transporterCache.get().getID().equals(transporter.getID())",
                       "!transporter.isNetworkRestricted(getTransporterNetworks())", "transporter.allowInterdimensionalTransport()", "if(add) dimensions.add(transporterDimension)",
                       f"for(int i = 0; i < {width}; i++)", f"buttons.set({back}, TransporterControllerButton.returnButton(this, {back})",
                       f"buttons.set({enter}, nextInterdimensionalButton(transporterIterator.next(), {enter}))"])
    require(locator, ["getTransportersInRegion(Universe.get(level).getAddressRegionKeyFromDimension(level.dimension()))",
                     "TransporterRules.withinDiscoveryRange(transporter.distanceFromSqr(level.dimensionType(), centerPos), maxDistSqr)",
                     ".sorted(Comparator.comparing(transporter -> transporter.distanceFromSqr(level.dimensionType(), centerPos))).filter(filter)"])
    require(method(panel, "nextInterdimensionalButton"), ["setCloseScreen(true)", "startIDTransport(button.transporterID())"])
    require(method(buttons, "enterButton"), ["setCloseScreen(true)"])
    key = lambda text: find(r'Component\.translatable\("([^"]+)"', text)
    return dict(width=width, offset=offset, back=back, enter=enter,
                sprites={mode:int(find(r"\b"+mode+r"\((\d+),",buttons)) for mode in ("MANUAL","MATERIALIZATION","ENTER")},
                labels=dict(manual_label=key(method(panel,"controlCrystalButton")), material_label=key(method(panel,"materializationCrystalButton")),
                            empty_material=key(material), enter_label=key(method(buttons,"enterButton"))))


def generate(stage, java, assets, count, panel, buttons):
    locator = (java / "common/misc/LocatorHelper.java").read_text(encoding="utf-8")
    spec = extract(panel, buttons, locator)
    if sorted([*range(spec["width"]),spec["back"],spec["enter"]]) != list(range(count)):
        raise ValueError("Java transport control buttons overlap or leave slots uncovered")
    code = ["// Generated from GoauldRingPanelEntity, TransporterControllerButton and LocatorHelper."]
    for k in ("width","offset","back","enter"):
        code.append(f"pub const {k.upper()}_INDEX: usize = {spec[k]};")
    code += [f"pub const {k}: i32 = {v};" for k,v in spec["sprites"].items()]
    code += [f"pub const {k.upper()}: &str = {json.dumps(v)};" for k,v in spec["labels"].items()]
    id_source = (java / "common/sgjourney/TransporterID.java").read_text(encoding="utf-8")
    if not re.search(r"return\s+idArray\.length\s*<\s*FULL_ID_LENGTH\s*;",method(id_source,"canGrow")):
        raise ValueError("Unknown Java transporter ID growth rule")
    code.extend([
        "pub fn symbol(second: bool, index: usize) -> i32 {",
        "    (usize::from(second)*WIDTH_INDEX + index + OFFSET_INDEX) as i32",
        "}",
        "pub fn append<const N:usize>(id:[i32;N], length:usize, symbol:i32) -> ([i32;N],usize) {",
        "    let mut result = id;",
        "    if let Some(slot) = result.get_mut(length) { *slot = symbol; (result,length+1) } else {(result,length)}",
        "}",
    ])
    stage_translations(assets, stage / "assets/sgjourney", spec["labels"].values())
    (stage / "src/ring_controls_generated.rs").write_text("\n".join(code)+"\n",encoding="utf-8")
    return spec
