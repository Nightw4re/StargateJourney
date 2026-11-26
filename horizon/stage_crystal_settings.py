"""Generate crystal capacities and transfers from the original synced getter registrations."""
import argparse
import json
import re
from pathlib import Path

from stage_mesh import source
from stage_machine_harvest import method
from stage_creative_settings import Settings, import_config


def binding(pattern, text):
    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"Unsupported synced crystal source: {pattern}")
    return match


def memory_bindings(common,synced,registry):
    memory_schema=Settings(common)
    memory_items={}
    definition=source(common/"items/crystals/MemoryCrystalItem.java")
    base, child=re.split(r"public static (?:final )?class Advanced\b",definition,maxsplit=1)
    for ident, advanced in re.findall(r'ITEMS.register\("([^"]+)",\s*\(\)\s*->\s*new MemoryCrystalItem(\.Advanced)?\(',registry):
        call=binding(r'^returnSyncedConfig\.(\w+)\.get\(\);$',method(child if advanced else base,"getMemoryCapacity"))[1]
        owner, field=binding(rf'\b{re.escape(call)}\s*=\s*SYNCED_VALUES.create\((\w+)\.(\w+)\.get\(\)\)',synced).groups()
        memory_items["sgjourney:"+ident]=memory_schema.reference(owner,field)
    expressions = re.findall(r'\bITEMS\.register\([^;]*?\bnew\s+MemoryCrystalItem\b[^;]*?;',registry)
    if not memory_items or len(expressions)!=len(memory_items):
        raise ValueError("Unrecognized original memory crystal registration")
    return memory_schema,memory_items


def stage(java, package):
    common=java/"common"
    synced=source(common/"config/SyncedConfig.java")
    packet=source(common/"packets/ClientboundUpdateConfigValuesPacket.java")
    if "SyncedConfig.SYNCED_VALUES.updateFrom(packet.syncedValues)" not in packet:
        raise ValueError("Review the original clientbound config synchronization")
    registry=source(common/"init/ItemInit.java")
    bindings=re.findall(r'\b(\w+)\s*=\s*ITEMS.register\("([^"]+)",\s*\(\)\s*->\s*new ((?:Energy|Transfer)CrystalItem)(\.Advanced)?\(',registry)
    schema=Settings(common)
    groups={}
    for _, ident, cls, advanced in bindings:
        definition=source(common/f"items/crystals/{cls}.java")
        base, child=re.split(r"public static (?:final )?class Advanced\b",definition,maxsplit=1)
        typename=cls.removesuffix("Item")
        methods=(("getCapacity","getTransfer","energyTargetIncrease") if cls=="EnergyCrystalItem" else ("getMaxTransfer",))
        keys=[]
        for getter in methods:
            src=child.split("public static class Energy",1)[0] if advanced else base
            call=binding(r'^returnSyncedConfig\.(\w+)\.get\(\);$',method(src,getter))[1]
            config,field=binding(rf'\b{re.escape(call)}\s*=\s*SYNCED_VALUES.create\((\w+)\.(\w+)\.get\(\)\)',synced).groups()
            keys.append(schema.reference(config,field))
        key=bool(advanced)
        group=groups.setdefault(typename,{})
        if key in group: raise ValueError(f"Duplicate original {cls} tier")
        group[key]=("sgjourney:"+ident,keys)
    if any(set(groups.get(name,{}))!={False,True} for name in ("EnergyCrystal","TransferCrystal")):
        raise ValueError("Missing registered original energy or transfer crystal tier")
    memory_schema, memory_items=memory_bindings(common,synced,registry)
    all_schema=Settings(common)
    all_schema.rows.update(schema.rows)
    all_schema.rows.update(memory_schema.rows)
    if package is None: return all_schema.rows
    keys=sorted(schema.rows)
    rows=[]
    for tier in (False,True):
        item, fields=groups["EnergyCrystal"][tier]
        transfer_id, transfer=groups["TransferCrystal"][tier]
        capacity, rate, target, transfer_rate = [keys.index(k) for k in [*fields,*transfer]]
        rows.append(f'    Tier {{item:{json.dumps(item)}, transfer_item:{json.dumps(transfer_id)}, '
                    f'capacity:{capacity}, rate:{rate}, target:{target}, transfer_rate:{transfer_rate}}},')
    out=schema.rust()+"\nconst TIERS: [Tier;2] = [\n"+"\n".join(rows)+"\n];\n"
    memory_keys=sorted(memory_schema.rows)
    out+="\n"+memory_schema.rust().replace("const OPTIONS:", "const MEMORY_OPTIONS:")+"\n"
    out+="\n"+all_schema.rust().replace("const OPTIONS:", "const FILE_OPTIONS:")+"\n"
    out+="const MEMORY_ITEMS:&[(&str,usize)]=&[\n"+"".join(
        f"    ({json.dumps(ident)}, {memory_keys.index(key)}),\n" for ident,key in sorted(memory_items.items()))+"];\n"
    (package/"src/crystal_settings_generated.rs").write_text(out,encoding="utf8")
    return {"synced_common_settings":keys, "synced_memory_settings":memory_keys, "memory_items":memory_items, "energy_items":[g[0] for g in groups["EnergyCrystal"].values()],
            "transfer_items":[g[0] for g in groups["TransferCrystal"].values()]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-config",type=Path,required=True)
    parser.add_argument("--settings-output",type=Path,required=True)
    args=parser.parse_args()
    java=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"
    import_config(stage(java,None),args.import_config,args.settings_output)
