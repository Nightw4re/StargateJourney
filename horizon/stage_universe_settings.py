"""Lower the original StargateNetworkSettings boolean command tree to native literals."""
import json
import re


BINDINGS=("randomizeAddresses","generateRandomAddressRegions","randomAddressFromSeed","prioritizePrimaryStargates")


def commands(java,root):
    keys={key:i for i,key in enumerate(BINDINGS)}
    labels={}
    listing=re.search(r'private static int getSettings\([^{]+\)\s*[^{]*\{([^}]+)\}',java)
    variables=dict(re.findall(r'boolean (\w+) = StargateNetworkSettings.get\(level\).(\w+)\(\);',listing[1]))
    for label,var in re.findall(r'Component.translatable\("([^"]+)"\).append\(": " \+ (\w+)\)',listing[1]):
        labels[keys[variables[var]]]=label
    if len(labels)!=len(keys):raise ValueError("Unrecognized StargateNetworkSettings listing")
    rows=[]
    callbacks=set()
    for tree in java.split("dispatcher.register(")[1:]:
        tree=tree.split(";")[0]
        callback=re.search(r'\.executes\(CommandInit::(\w+)\)',tree)
        if not callback:continue
        handler=callback[1]
        method=re.search(r'private static int '+handler+r'\([^{]+\)\s*[^{]*\{([^}]+)\}',java)
        setter=re.search(r'StargateNetworkSettings.get\(level\).set(\w+)\((\w+)\);',method[1] if method else "")
        if handler!="getSettings" and (not setter or "BoolArgumentType.bool()" not in tree):continue
        callbacks.add(handler)
        atoms=re.findall(r'Commands.literal\(([^)]+)\)',tree)
        path=[]
        for a in atoms:
            if a=="StargateJourney.MODID":path.append(root)
            elif a.startswith('"'):path.append(json.loads(a))
            else:path.append(re.search(r'\b'+a+r' = "([^"]+)"',java)[1])
        permission=int(re.search(r'hasPermission\((\d+)\)',tree)[1])
        if setter:
            name=setter[1][0].lower()+setter[1][1:]
            key=keys[name]
            if not re.search(r'boolean '+setter[2]+r' = BoolArgumentType.getBool\(context, "[^"]+"\);',method[1]):
                raise ValueError("Changed network setting argument conversion")
            for v in ("false","true"):
                rows.append((" ".join([*path,v]),permission,f"Some(({key},{v}))"))
        else:rows.append((" ".join(path),permission,"None"))
    if len(set(a for a,_,_ in rows))!=1+2*len(keys):raise ValueError("Missing original Universe setting commands")
    changed=re.search(r'private static int randomizeAddresses\([^}]+?sendSuccess\(\(\) -> Component.translatable\("([^"]+)"\)',java)[1]
    return ["pub const NETWORK_SETTINGS:&[(&str,u8,Option<(usize,bool)>)]=&["+
            ",".join(f"({json.dumps(a)},{p},{v})" for a,p,v in rows)+"];",
            "pub const SETTING_LABELS:&[&str]=&"+json.dumps([labels[i] for i in range(len(keys))])+";",
            "pub const SETTINGS_CHANGED:&str="+json.dumps(changed)+";"],[*labels.values(),changed], sorted(callbacks)


def storage_keys(source):
    keys=[]
    for name in BINDINGS:
        constant=re.search(r'tag.putBoolean\((\w+), '+name+r'\)',source)[1]
        keys.append(re.search(r'private static final String '+constant+r' = "([^"]+)"',source)[1])
    return keys


def storage(source):
    return 'pub const SETTINGS_KEYS:&[&str]=&'+json.dumps(storage_keys(source))+';'

