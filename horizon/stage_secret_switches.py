"""Extract SecretSwitchBlock inheritance, redstone response and registrations."""
import json
import re


def rules(java):
    source = (java / "blocks/SecretSwitchBlock.java").read_text(encoding="utf-8")
    compact = re.sub(r"\s+", "", source)
    required = ["extendsRotatedPillarBlock", "state.add(AXIS).add(POWERED)",
                "if(!p_54651_&&!state.is(state2.getBlock()))", "if(state.getValue(POWERED))",
                "level.updateNeighborsAt(pos,this)", "booleanisSignalSource(BlockStatestate){returntrue;}",
                "returnInteractionResult.CONSUME;"]
    if not all(token in compact for token in required):
        raise ValueError("Unsupported Java secret switch lifecycle or signal source")
    prop = re.search(r'POWERED=BooleanProperty.create\("([^"]+)"\)', compact)[1]
    flags = int(re.search(r"setBlock\(pos,state\.cycle\(POWERED\),(\d+)\)", compact)[1])
    signal = re.search(r"returnstate\.getValue\(POWERED\)\?(\d+):(\d+);", compact)
    init = (java / "init/BlockInit.java").read_text(encoding="utf-8")
    ids = re.findall(r'=\s*registerBlock\("([^"]+)",\s*\(\)\s*->\s*new\s+SecretSwitchBlock\(', init)
    if not ids or not signal:
        raise ValueError("Unsupported SecretSwitchBlock registrations or signal")
    return ["sgjourney:" + id for id in ids], prop, flags, int(signal[1]), int(signal[2])


def stage(java, out):
    ids, prop, flags, on, off = rules(java)
    lines = [f"pub(super) const IDS: &[&str] = &{json.dumps(ids)};",
             f"pub(super) const FLAG: &str = {json.dumps(prop)};",
             f"pub(super) const UPDATE: i32 = {flags};",
             f"pub(super) fn signal(powered: bool) -> i32 {{if powered {{{on}}} else {{{off}}}}}"]
    (out / "src/secret_switches_generated.rs").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ids

