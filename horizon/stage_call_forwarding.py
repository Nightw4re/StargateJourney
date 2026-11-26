"""Extract the original call-forwarding eligibility and traveler decisions."""

import re
from pathlib import Path

from stage_machine_harvest import method
from stage_mesh import source


def capture(text, pattern, description):
    match = re.search(pattern, text)
    if not match:
        raise ValueError("Review Java call forwarding: " + description)
    return match


def stage(common, output):
    java = source(common / "sgjourney/stargate/SGJourneyStargate.java")
    body = method(java, "getDialedStargates")
    capture(body, r"^if\(!doCallForwarding\(\)\)returnList.of\(this\);"
                 r"RandomSourcerandomSource=newSingleThreadedRandomSource\(server.getTickCount\(\)\);"
                 r"AddressRegionaddressRegion=this.getAddressRegion\(\);"
                 r"if\(addressRegion==null\)returnList.of\(this\);", "initial eligibility and tick-based RNG")
    capture(body, r"if\(connectionType==StargateConnection.Type.SYSTEM_WIDE\)\{"
                 r"for\(StargatereroutedStargate:stargateNetwork.getShuffledStargatesInRegion"
                 r"\(addressRegion.getResourceKey\(\),randomSource\)\)", "same-region scope")
    capture(body, r"addressRegion.getGalacticAddresses\(\).entrySet\(\).*?"
                 r"galaxy.getShuffledAddressRegions\(randomSource\).*?"
                 r"stargateNetwork.getShuffledStargatesInRegion"
                 r"\(randomAddressRegion.getResourceKey\(\),randomSource\)", "galactic traversal")

    seen = re.findall(r"if\((reroutedStargate[^{};]+?)\)returnList.of\(this,reroutedStargate\);", body)
    if len(seen) != 2 or seen[0] != seen[1]:
        raise ValueError("Review Java call forwarding: regional and galactic acceptance differ")
    terms = {
        "reroutedStargate!=null": "exists",
        "reroutedStargate!=this": "!is_receiver",
        "reroutedStargate!=dialingStargate": "!is_sender",
        "!reroutedStargate.isConnected()": "!connected()",
        "!reroutedStargate.doCallForwarding()": "!forwarding()",
    }
    try:
        candidate = " && ".join(terms[part] for part in seen[0].split("&&"))
    except KeyError as error:
        raise ValueError(f"Unsupported Java forwarding candidate check: {error.args[0]}") from error
    if seen[0].split("&&")[0] != "reroutedStargate!=null":
        raise ValueError("Forwarding candidate must be validated before reading its state")

    receiver = method(source(common / "sgjourney/stargate/SGJourneyBlockEntityStargate.java"), "receiveTraveler")
    limits = capture(receiver,
        r"if\(controllerCache\(\).returnOrDefault\(DHD::doCallForwarding,false\)&&callForwardDeny\(traveler\)\)"
        r"\{if\(connection.getDialedStargates\(\).size\(\)>(\d+)\)"
        r"returnconnection.getDialedStargates\(\).get\(newRandom\(\).nextInt\((\d+),"
        r"connection.getDialedStargates\(\).size\(\)\)\).receiveTraveler\([^;]+\);"
        r"elsereturninitialStargate.receiveTraveler\([^;]+\);\}",
        "receiving gate selection and bounce path")
    if limits[1] != limits[2]:
        raise ValueError("Forwarding receiver range does not match the Java count rule")
    api = method(source(common.parent / "api/stargate/Stargate.java"), "callForwardDeny")
    capture(api, r"^if\(travelerinstanceofPlayerplayer&&player.isSpectator\(\)\)returnfalse;"
                 r"returntravelerinstanceofLivingEntity;$", "living/spectator filter")

    crystal = source(common / "block_entities/dhd/CrystalDHDEntity.java")
    capture(method(crystal, "onReset"), r"doCallForwarding=false;", "drawer reset state")
    fetch = method(crystal, "fetchCrystals")
    slots = capture(fetch,
        r"^for\(inti=(\d+);i<(\d+);i\+\+\)\{"
        r"ItemStackstack=crystalHandler.getStackInSlot\(i\);Itemitem=stack.getItem\(\);"
        r"if\(iteminstanceofAbstractCrystalItemcrystal\)crystalCache.addCrystal\(i,crystal\);"
        r"elseif\(iteminstanceofCallForwardingDevice\)doCallForwarding=true;\}$",
        "drawer scan and forwarding item type")
    if int(slots[1]) >= int(slots[2]):
        raise ValueError("Forwarding drawer uses an empty slot range")
    items = source(common / "init/ItemInit.java")
    item = capture(items,
        r'DeferredItem<CallForwardingDevice>\s+\w+\s*=\s*ITEMS.register\("([a-z0-9_]+)"',
        "forwarding item registration")[1]
    mod = source(common.parent / "StargateJourney.java")
    mod_id = capture(mod, r'\bMODID\s*=\s*"([a-z0-9_]+)"', "mod namespace")[1]

    connection = source(common / "sgjourney/StargateConnection.java")
    remove = method(connection, "removeDialedStargate")
    last_receiver = capture(remove, r"^if\(this.dialedStargates.size\(\)==(\d+)\)"
        r"terminate\(server,feedback\);else"
        r"this.dialedStargates=this.dialedStargates.stream\(\)"
        r".filter\(dialedStargate->dialedStargate!=removedStargate\).toList\(\);$",
        "preserve remaining receivers when one detaches")[1]
    remove_gate = method(connection, "removeStargate")
    capture(remove_gate, r"^if\(address.equals\(this.dialingStargate.get9ChevronAddress"
                         r"\(\)\)\)terminate\(server,feedback\);else",
                         "sender removal terminates the link")

    funding = method(connection, "depleteEnergy")
    spending = capture(funding,
        r"^if\(this.dialingStargate.canExtract\(energyDraw\)\)\{"
        r"this.dialingStargate.extractEnergy\(energyDraw,false\);returntrue;\}"
        r"for\(StargatedialedStargate:this.dialedStargates\)\{"
        r"if\((.*?)\)\{dialedStargate.extractEnergy\(energyDraw,false\);returntrue;\}\}"
        r"returnfalse;$",
        "sender-first energy depletion and first eligible receiver")
    energy_checks = {
        "dialedStargate.canPowerFromOtherSide()": "allows()",
        "dialedStargate.canExtract(energyDraw)": "can_extract()",
    }
    checks = spending[1].split("&&")
    if sorted(checks) != sorted(energy_checks):
        raise ValueError("Unsupported Java receiver energy checks")
    donor = " && ".join(energy_checks[term] for term in checks)

    address = source(common / "sgjourney/Address.java")
    values = capture(method(address, "hashCode"), r"^returnObjects.hash\((.*)\);$",
                     "address hash construction")[1]
    indices = re.findall(r"symbolAt\((\d+)\)", values)
    if not indices or ",".join(f"symbolAt({i})" for i in indices) != values:
        raise ValueError("Unsupported Java address hash arguments")
    capture(method(address, "symbolAt"), r"^returnArrayHelper.zeroNumAt\(addressArray,index\);$",
            "padding of Java address symbols")
    galaxy = source(common / "sgjourney/Galaxy.java")
    capture(galaxy, r"this.addressRegions\s*=\s*new HashMap<>\(addressRegions\);", "galaxy collection")
    capture(method(galaxy, "getShuffledAddressRegions"),
            r"^returnUtil.toShuffledList\(this.addressRegions.values\(\).stream\(\),randomSource\);$",
            "galaxy iteration before shuffling")

    output.write_text(
        "// Generated from SGJourneyStargate, SGJourneyBlockEntityStargate and Stargate.\n"
        "pub(crate) fn eligible(exists: bool, is_receiver: bool, is_sender: bool,\n"
        "                       connected: impl FnOnce() -> bool, forwarding: impl FnOnce() -> bool) -> bool {\n"
        f"    {candidate}\n"
        "}\n\n"
        "pub(crate) fn donor_allowed(allows: impl FnOnce() -> bool, can_extract: impl FnOnce() -> bool) -> bool {\n"
        f"    {donor}\n"
        "}\n"
        "pub(crate) fn donor_from(start: usize, endpoint_count: usize, mut can_pay: impl FnMut(usize) -> bool) -> Option<usize> {\n"
        "    (start..endpoint_count).find(|&index| can_pay(index))\n"
        "}\n"
        "pub(crate) fn address_hash(symbols: &[u8]) -> u32 {\n"
        f"    [{', '.join(indices)}].into_iter().fold(1u32, |hash, index| {{\n"
        "        hash.wrapping_mul(31).wrapping_add(u32::from(symbols.get(index).copied().unwrap_or(0)))\n"
        "    })\n"
        "}\n"
        "#[derive(Clone, Copy, Debug, Eq, PartialEq)]\n"
        "pub(crate) enum Scope { Region, Galaxies }\n"
        "pub(crate) fn scope(forwarding: bool, has_region: bool, system_wide: bool) -> Option<Scope> {\n"
        "    (forwarding && has_region).then_some(if system_wide { Scope::Region } else { Scope::Galaxies })\n"
        "}\n"
        "pub(crate) fn terminates_on_remove(sending: bool, receiver_count: usize) -> bool {\n"
        f"    sending || receiver_count == {last_receiver}\n"
        "}\n"
        "pub(crate) fn denies(living: bool, spectator: bool) -> bool { living && !spectator }\n"
        f"pub(crate) const FIRST_ALTERNATE: usize = {limits[2]};\n"
        f"pub(crate) const DRAWER_SLOTS: std::ops::Range<u32> = {slots[1]}..{slots[2]};\n"
        f'pub(crate) const DRAWER_ITEM: &str = "{mod_id}:{item}";\n',
        encoding="utf-8",
    )


if __name__ == "__main__":
    import sys
    stage(Path(sys.argv[1]), Path(sys.argv[2]))
