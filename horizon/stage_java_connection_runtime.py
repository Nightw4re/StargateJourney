"""Read the original physical gate fields that authenticate a migrated live link."""
import json
import re
from stage_mesh import source


def opening_rules(common, connection):
    timing = re.sub(r"\s+", "", connection)
    formula = (
        "intkawooshStartTicks=getDialedStargate().dialedEngageTime(doKawoosh());"
        "intmaxKawooshTicks=kawooshStartTicks+Math.max(getDialedStargate().wormholeEstablishTime(doKawoosh()),"
        "this.dialingStargate.wormholeEstablishTime(doKawoosh()));"
    )
    if (formula not in timing or "if(doKawoosh()&&!established)return;" not in timing
            or "if(this.connectionTime>maxKawooshTicks)this.openTime=this.connectionTime-maxKawooshTicks;" not in timing):
        raise ValueError("Review Java connection phases and when travel begins")
    elapsed = re.search(r"publicintgetOpenTime\(\)\{returndoKawoosh\(\)\?"
                        r"this\.(openTime|connectionTime):this\.(openTime|connectionTime);\}", timing)
    if not elapsed:
        raise ValueError("Review Java elapsed open time for quiet connections")
    fields = {"openTime": "open", "connectionTime": "connection"}
    with_kawoosh, without_kawoosh = (fields[field] for field in elapsed.groups())
    rules = source(common / "sgjourney/ConnectionRules.java")
    if "returnelapsedTicks>=openingTicks;" not in re.sub(r"\s+", "", rules):
        raise ValueError("Review Java established boundary")
    gates = source(common / "sgjourney/stargate/SGJourneyStargate.java")
    duration = re.search(r"\bKAWOOSH_TICKS\s*=\s*(\d+);", gates)
    if (not duration or "returngetChevronLockSpeed(doKawoosh).getKawooshStartTicks();" not in re.sub(r"\s+", "", gates)
            or not re.search(r"wormholeEstablishTime\s*\([^)]*\)\s*\{\s*return KAWOOSH_TICKS;", gates)):
        raise ValueError("Review Java block gate connection duration")
    return f"""const JAVA_KAWOOSH_DURATION: i64 = {duration[1]};

fn java_visible_open_time(do_kawoosh: bool, open: i64, connection: i64) -> i64 {{
    if do_kawoosh {{ {with_kawoosh} }} else {{ {without_kawoosh} }}
}}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
struct JavaOpening {{
    started: i64,
    kawoosh_started: i64,
    established: i64,
    travel_after: i64,
}}

fn recover_opening(now: i64, elapsed: i64, receiver_wait: i64, do_kawoosh: bool) -> Option<JavaOpening> {{
    let duration = receiver_wait.checked_add(JAVA_KAWOOSH_DURATION)?;
    if elapsed < 0 || receiver_wait <= 0 || elapsed > duration {{
        return None;
    }}
    let started = now.checked_sub(elapsed)?;
    let kawoosh_started = started.checked_add(receiver_wait)?;
    let established = started.checked_add(duration)?;
    // Java waits for the kawoosh only if the connection requests one.
    let travel_after = if do_kawoosh {{ established }} else {{ started }};
    Some(JavaOpening {{ started, kawoosh_started, established, travel_after }})
}}
"""


def transferred_address_rules(common, connection):
    api = source(common.parent / "api/stargate/Stargate.java")
    regions = source(common / "sgjourney/AddressRegion.java")
    compact = lambda code: re.sub(r"\s+", "", code)
    sender = (
        "Address.Immutable.extendWithPointOfOrigin(this.dialingStargate.getConnectionAddress("
        "getDialedStargate().getAddressRegion(),this.dialingStargate.getAddress().getType()))"
    )
    if sender not in compact(connection):
        raise ValueError("Review Java address displayed on an incoming gate")
    address = re.search(r"defaultAddress.ImmutablegetConnectionAddress\([^)]*\)\{(.*?)"
                        r"returnget9ChevronAddress\(\);\}", compact(api))
    kinds = re.search(r"addressType==Address.Type.ADDRESS_(\d+)_CHEVRON\)\{"
                      r"Galaxygalaxy=localAddressRegion.findCommonGalaxy\(getServer\(\),addressRegion\);"
                      r"if\(galaxy!=null\)\{Address.Immutableaddress=localAddressRegion.getAddressInGalaxy"
                      r"\(galaxy.getResourceKey\(\)\);if\(address!=null\)returnaddress;\}\}"
                      r"elseif\(addressType==Address.Type.ADDRESS_(\d+)_CHEVRON\)"
                      r"returnlocalAddressRegion.getExtragalacticAddress\(\);", address[1] if address else "")
    if (not kinds or "if(localAddressRegion!=null)" not in address[1]
            or "if(entry.getKey().equals(otherEntry.getKey()))returnUniverse.get(server).getGalaxy(entry.getKey());" not in compact(regions)):
        raise ValueError("Review Java reverse address and common-galaxy order")
    return f"""#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum TransferredAddress {{
    CommonGalaxy,
    Extragalactic,
    Unique,
}}

fn transferred_address(chevrons: usize, has_region: bool) -> TransferredAddress {{
    match (chevrons, has_region) {{
        ({kinds[1]}, true) => TransferredAddress::CommonGalaxy,
        ({kinds[2]}, true) => TransferredAddress::Extragalactic,
        _ => TransferredAddress::Unique,
    }}
}}

fn matches_incoming_prefix<T: PartialEq>(original: &[T], eventual: &[T]) -> bool {{
    eventual.starts_with(original)
}}
"""


def stage(common, output):
    gate = source(common/"block_entities/stargate/AbstractStargateEntity.java")
    connection = source(common/"sgjourney/StargateConnection.java")
    def find(pattern, code):
        found = re.search(pattern, code, re.S)
        if not found:
            raise ValueError("Review Java connection migration: " + pattern)
        return found[1]
    from stage_gate_connection_save import FORMAT
    chunks = [f'const IMPORT_FORMAT:&str={json.dumps(FORMAT)};']
    for field in ("CONNECTION_ID", "CONNECTION_STATE", "ADDRESS"):
        value = find(r'public static final String ' + field + r'\s*=\s*"([^"]+)";', gate)
        chunks.append(f'const {field}:&str={json.dumps(value)};')
    if not all(s in gate for s in ("State.fromByte(tag.getByte(CONNECTION_STATE))",
                                   "UUID.fromString(tag.getString(CONNECTION_ID))", "address.fromArray(tag.getIntArray(ADDRESS))")):
        raise ValueError("Review Java gate's saved address and connection token")
    timing = re.sub(r"\s+", "", connection)
    if "if(this.connectionTime>maxKawooshTicks)this.openTime=this.connectionTime-maxKawooshTicks;" not in timing:
        raise ValueError("Review the Java elapsed open-time counter before restoring an established gate")
    if "newStargateConnection(UUID.randomUUID(),connectionType,dialingStargate,dialedStargates,doKawoosh)" not in timing:
        raise ValueError("Review the original gate connection UUID allocation")
    for name in ("OUTGOING", "INCOMING"):
        enum = find(r'\b(\w+)\("[^"]+", \(byte\) -?\d+, true, Direction\.' + name + r'\)', connection)
        value = find(r'case (-?\d+) -> ' + enum + ';', connection)
        chunks.append(f'const {name}:i8={value};')
    # The spelling used in saved types is Enum.name; its associated connection cost belongs to that type.
    pairs = re.findall(r'(\w+)\("[^"]+", (\w+)_CONNECTION_COST, \w+_CONNECTION_DRAW, \w+_CONNECTION_BYPASS_DRAW\)', connection)
    if not pairs or 'tag.putString(CONNECTION_TYPE, this.connectionType.toString().toUpperCase())' not in connection:
        raise ValueError("Review Java connection price type")
    chunks.append('const PRICE_TYPES:&[(&str,i32)]=&['+','.join(f'("{name}",ConnectionRules::{cost})' for name,cost in pairs)+'];')
    chunks.append(opening_rules(common, connection))
    chunks.append(transferred_address_rules(common, connection))
    from stage_java_receiver_prefix import generate as receiver_schedule
    chunks.append(receiver_schedule(common))
    output.mkdir(parents=True,exist_ok=True)
    (output/"java_connection_fields.rs").write_text("\n".join(chunks)+"\n",encoding="utf-8")

