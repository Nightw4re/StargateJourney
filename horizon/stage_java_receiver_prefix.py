"""Lower the stop time, local lock interval and skipped phases of Java incoming encoding."""
import re

from stage_machine_harvest import method
from stage_mesh import source


def generate(common):
    gate=source(common/"block_entities/stargate/AbstractStargateEntity.java")
    body=method(gate,"doWhileDialed")
    timing=source(common/"sgjourney/StargateInfo.java")
    model_path=common.parent/"client/models/block_entity"
    base_model=source(model_path/"AbstractStargateModel.java")
    universe_model=source(model_path/"UniverseStargateModel.java")
    if (method(gate,"chevronsRendered")!="returnthis.address.regularSymbolCount();"
            or method(base_model,"isPrimaryChevronEngaged")!="returnstargate.getAddress().hasPointOfOriginOrMaxLength();"
            or method(base_model,"isChevronEngaged")!="returnstargate.chevronsRendered()>=chevronNumber;"
            or any(method(universe_model,name)!="returnstargate.isConnected()||stargate.getAddressBuffer().getLength()>0;"
                   for name in ("isPrimaryChevronEngaged","isChevronEngaged"))):
        raise ValueError("Review the original renderer for partially encoded receivers")
    phases=re.fullmatch(r"returngetChevronWaitTicks\(\)\*(\d+);",method(timing,"getKawooshStartTicks"))
    skipped=re.findall(r"connectionTime/chevronLockSpeed.getChevronWaitTicks\(\)==(\d+)&&dialingAddress.getType\(\).compareTo\(Address.Type.ADDRESS_(\d+)_CHEVRON\)<0",body)
    conditions=[
        "if(connectionTime>kawooshStartTicks)return;",
        "if(connectionTime%chevronLockSpeed.getChevronWaitTicks()==0)",
        "if(dialedAddressLength<dialingAddress.getLength())",
        "encodeChevron(dialingAddress.symbolAt(dialedAddressLength),StargateConnection.Direction.INCOMING,StargateInfo.ChevronSound.INCOMING);",
    ]
    if not phases or any(c not in body for c in conditions) or len(skipped)!=body.count(".compareTo(") or not skipped:
        raise ValueError("Review the original partial-address receiver schedule")
    skips=" || ".join(f"(phase == {phase} && length < {required})" for phase,required in skipped)
    return f"""fn completed_prefix_length(length: usize, cutoff: i64, receiver_delay: i64) -> Option<usize> {{
    const PHASES: i64 = {phases[1]};
    if cutoff <= 0 || receiver_delay <= cutoff || receiver_delay % PHASES != 0 {{return None}}
    let interval = receiver_delay / PHASES;
    let encodes = (1..=cutoff / interval).filter(|&phase| !({skips})).count();
    Some(encodes.min(length))
}}

fn valid_completed_prefix<T: PartialEq>(raw: &[T], full: &[T], cutoff: i64, delay: i64) -> bool {{
    completed_prefix_length(full.len(),cutoff,delay).is_some_and(|n|
        n < full.len() && full.get(..n)==Some(raw))
}}"""

