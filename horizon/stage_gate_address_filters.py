"""Lower the two address-list guards and their original NBT layout into Rust."""
import json
import re

from stage_dhd_memory import feedback_ordinals
from stage_mesh import body
from stage_mesh import source


def compile_filters(common):
    serialized = source(common / "sgjourney/info/AddressFilterInfo.java")
    gate = source(common / "block_entities/stargate/AbstractStargateEntity.java")
    if any("addressFilterInfo()." + op + "(tag)" not in gate for op in ("serializeFilters", "deserializeFilters")):
        raise ValueError("Review stargate filter persistence")
    keys = dict(re.findall(r'public static final String (\w+) = "([^"]+)";', serialized))
    modes = {name: int(value) for value, name in re.findall(r"case (-?\d+) -> (\w+);", serialized)}
    if "default -> NONE;" not in serialized or "getInt(FILTER_TYPE)" not in serialized:
        raise ValueError("Review default filter mode")
    for mode in ("Whitelist", "Blacklist"):
        name = mode.lower()
        if any(fragment not in serialized for fragment in (
            f"{name}Tag = tag.getCompound({mode.upper()})", f"addressString : {name}Tag.getAllKeys()",
            f"this.{name}.add(new HiddenAddress(new Address.Immutable(addressString),",
            f"return this.{name}.contains(address);", f"return this == {mode.upper()};")):
            raise ValueError("Review address filter membership: " + mode)
    feedback = feedback_ordinals(source(common / "sgjourney/StargateInfo.java"))
    rows = []
    for incoming, path, call, lookup in (
        (False, "sgjourney/Dialing.java", "dialStargate", "address"),
        (True, "sgjourney/stargate/SGJourneyStargate.java", "tryConnect",
         "dialingStargate.getConnectionAddress(getAddressRegion(), addressType)")):
        code = source(common / path)
        signature = re.search(r'\b' + call + r'\([^{};]*Action action\)\s*\{', code)
        if not signature:
            raise ValueError('Missing original method ' + call)
        statements = body(code, signature.end()-1)[0]
        predicate = (r'getFilterType\(\)\.is(Whitelist|Blacklist)\(\)\s*&&\s*(!?)(?:dialingStargate\.)?'
                     r'addressFilterInfo\(\)\.isAddress(White|Black)listed\(' + re.escape(lookup)
                     + r'\)\)\s*return [^;]*?Feedback\.(\w+)')
        found = re.findall(predicate, statements)
        if len(found) != 2 or len({entry[0] for entry in found}) != 2:
            raise ValueError("Review address guards in " + path)
        for mode, negate, listing, reason in found:
            key = keys[listing.upper() + "LIST"]
            rows.append(f'({str(incoming).lower()},{modes[mode.upper()]},{json.dumps(key)},'
                        f'{str(not negate).lower()},{feedback[reason]})')
    interface = source(common.parent / "api/stargate/Stargate.java")
    signature = re.search(r'default Address.Immutable getConnectionAddress\([^{}]*\)\s*\{', interface)
    if signature is None:
        raise ValueError("Missing Java sending address selection")
    selection = re.sub(r'\s+', '', body(interface, signature.end()-1)[0])
    galactic = re.search(r'if\(addressType==Address.Type.ADDRESS_(\d+)_CHEVRON\)\{Galaxygalaxy=localAddressRegion.findCommonGalaxy\(getServer\(\),addressRegion\);', selection)
    extra = re.search(r'elseif\(addressType==Address.Type.ADDRESS_(\d+)_CHEVRON\)returnlocalAddressRegion.getExtragalacticAddress\(\);', selection)
    kinds = {"7": "SevenChevron", "8": "EightChevron", "9": "NineChevron"}
    if (galactic is None or extra is None or galactic[1] == extra[1]
            or 'if(address!=null)returnaddress;' not in selection or 'returnget9ChevronAddress();' not in selection):
        raise ValueError("Review Stargate.getConnectionAddress source and fallback")
    return (f'const GALACTIC:AddressKind=AddressKind::{kinds[galactic[1]]};\n'
            f'const EXTRAGALACTIC:AddressKind=AddressKind::{kinds[extra[1]]};\n'
            'const MODE:&str=' + json.dumps(keys["FILTER_TYPE"]) + ';\n'
            'const GUARDS:&[(bool,i32,&str,bool,i32)]=&[' + ','.join(rows) + '];\n')


def stage(common, output):
    (output / "src").mkdir(parents=True, exist_ok=True)
    (output / "src/gate_address_filters_generated.rs").write_text(compile_filters(common), encoding="utf-8")

