"""Generate the pocket computer's NBT schema and bounded list operations from upstream."""
import json
import re

from stage_assets import stage_translations
from stage_mesh import source, body
from stage_crystal_settings import memory_bindings


def match(pattern, text, location):
    found = re.search(pattern, text, re.S)
    if not found:
        raise ValueError(f"Unrecognized Java memory rule: {location}")
    return found


def literal(code, field):
    return match(r'\bString\s+' + field + r'\s*=\s*"([^"]+)"', code, field)[1]


def method(code, name):
    signature = match(r"\b" + name + r"\([^;{}]*\)\s*\{", code, name)
    return body(code, signature.end() - 1)[0]


def verify(code, name, expected):
    normalize = lambda text: re.sub(r"\s+", "", text)
    if normalize(method(code, name)) != normalize(expected):
        raise ValueError(f"Unrecognized Java memory operation: {name}")


def connection_displays(java, base):
    """Object.toString() identity hashes do not survive saving a Java ItemStack."""
    verify(base, "entryString", "return this.entry.toString();")
    sg = java / "common/sgjourney"
    result_classes = (("STARGATE_CONNECTION_RESULT", "StargateConnection", "Result", "StargateConnectionEntry", None),
                      ("TRANSPORTER_ID_CONNECTION_RESULT", "TransporterConnection", "IDResult", "TransporterConnectionEntry", "ID"),
                      ("TRANSPORTER_COORDS_CONNECTION_RESULT", "TransporterConnection", "CoordsResult", "TransporterConnectionEntry", "Coordinates"))
    display = {}
    for kind, owner, result, entry, nested in result_classes:
        wrapper = source(sg / "memory_entry" / (entry + ".java"))
        if nested:
            decl = match(r"\bclass\s+" + nested + r"\s+extends\s+MemoryEntry<[^>]+>\s+implements\s+[^{}]+\{", wrapper, nested)
            wrapper = body(wrapper, decl.end() - 1)[0]
        if re.search(r"\bString\s+entryString\s*\(", wrapper):
            raise ValueError(f"New {entry} formatter for {kind}: update memory display conversion")
        target = source(sg / (owner + ".java"))
        decl = match(r"\bclass\s+" + result + r"\s*\{", target, owner + "." + result)
        members = body(target, decl.end() - 1)[0]
        if re.search(r"\bString\s+toString\s*\(", members):
            raise ValueError(f"New {owner}.{result}.toString: update memory display conversion")
        if re.search(r"\bint\s+hashCode\s*\(",members):
            raise ValueError(f"New {owner}.{result}.hashCode: review the saved-data identity suffix")
        package=match(r"\bpackage\s+([\w.]+);",target,owner+" package")[1]
        if not re.search(r'\bclass\s+'+owner+r'\b',target):raise ValueError("Unknown Java result owner")
        display[kind]=package+"."+owner+"$"+result
    return display


def stage(project_root, stage_dir):
    java = project_root / "src/main/java/net/povstalec/sgjourney"
    entries = java / "common/sgjourney/memory_entry"
    memory = source(java / "common/items/crystals/MemoryCrystalItem.java")
    base = source(entries / "MemoryEntry.java")
    registry = source(java / "common/init/DataComponentInit.java")
    namespace = literal(source(java / "StargateJourney.java"), "MODID")
    component = match(r'CRYSTAL_MEMORY\s*=\s*register\("([^"]+)"\s*,\s*builder\s*->\s*builder.persistent\(CompoundTag.CODEC\)', registry, "CRYSTAL_MEMORY")[1]
    schema, bindings = memory_bindings(java/"common",source(java/"common/config/SyncedConfig.java"),
                                       source(java/"common/init/ItemInit.java"))
    capacities = {item:schema.rows[key][1] for item,key in bindings.items()}

    kinds = re.findall(r'\bType<[\w.]+>\s+(\w+)\s*=\s*register\(Component.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting\.\w+\),\s*[\w.]+::new\);', base)
    if len(kinds) != len(re.findall(r'\bType<[\w.]+>\s+\w+\s*=\s*register\(', base)):
        raise ValueError("Unrecognized MemoryEntry.Type registration")
    verify(base, "register", "Type<T> type = new Type<>(MEMORY_TYPES.size(), component, function); MEMORY_TYPES.add(type); return type;")
    free_space=re.findall(r'\bboolean\s+hasFreeSpace\(([^()]*)\)\s*\{([^{}]+)\}',memory)
    expected={"ItemStack stack":"return getMemoryListSize(stack) < getMemoryCapacity();",
              "ListTag list":"return list.size() < getMemoryCapacity();"}
    if {arg.strip():" ".join(body.split()) for arg,body in free_space}!=expected:
        raise ValueError("Unrecognized original memory crystal free-space rule")
    verify(memory, "deleteMemoryEntry", "ListTag list = getMemoryList(stack); if(index < 0 || index >= list.size()) return false; list.remove(index); setMemoryList(stack, list); return true;")
    verify(memory, "overwriteMemoryEntry", "ListTag list = getMemoryList(stack); if(index < 0 || index >= list.size()) return false; list.remove(index); list.add(index, memoryEntry.save()); setMemoryList(stack, list); return true;")
    verify(memory, "swapMemoryEntries", "ListTag list = getMemoryList(stack); if(indexA < 0 || indexB < 0 || indexA >= list.size() || indexB >= list.size()) return false; int low = Math.min(indexA, indexB); int high = Math.max(indexA, indexB); Tag highTag = list.remove(high); Tag lowTag = list.remove(low); list.add(low, highTag); list.add(high, lowTag); setMemoryList(stack, list); return true;")
    verify(memory, "saveCompound", """
        ListTag list = getMemoryList(stack);
        if(hasFreeSpace(list)) { ListTag newList = new ListTag(); newList.add(savedTag);
            newList.addAll(list); setMemoryList(stack, newList); return null; }
        if(!overrideOldMemory) return null;
        ListTag newList = new ListTag(); newList.add(savedTag); newList.addAll(list);
        Tag tag = newList.remove(newList.size() - 1); setMemoryList(stack, newList);
        if(tag.getId() == Tag.TAG_COMPOUND) return (CompoundTag) tag; return null;
    """)
    verify(base, "save", "CompoundTag tag = new CompoundTag(); if(!name.isEmpty()) tag.putString(NAME, name); tag.putLong(TIME_STAMP, timeStamp); tag.putInt(ENTRY_TYPE, entryType.getId()); saveEntry(tag); return tag;")
    coord = source(entries / "CoordinateEntry.java")
    verify(coord, "saveEntry", "tag.putIntArray(COORDINATES, Conversion.vecToIntArray(entry));")
    trans = source(java / "common/sgjourney/TransporterID.java")
    verify(source(entries / "TransporterIDEntry.java"), "saveEntry", "entry.saveToCompoundTag(tag, TRANSPORTER_ID);")
    verify(trans, "saveToCompoundTag", "tag.putIntArray(name, idArray);")
    address = source(java / "common/sgjourney/Address.java")
    conversion = source(java / "common/misc/Conversion.java")
    coordinate_format = match(r"""return\s+("[^"]*")\s*\+\s*coords.getX\(\)\s*\+\s*("[^"]*")\s*\+\s*coords.getY\(\)\s*\+\s*("[^"]*")\s*\+\s*coords.getZ\(\)\s*\+\s*'([^']*)';""", method(conversion, "vec3iToString"), "vec3iToString")
    fragments = [json.loads(s) for s in coordinate_format.groups()[:3]] + [coordinate_format[4]]
    constants = {
        "COMPONENT": f"{namespace}:{component}", "LIST": literal(memory, "MEMORY_LIST"),
        "NAME": literal(base, "NAME"), "TIME": literal(base, "TIME_STAMP"), "KIND": literal(base, "ENTRY_TYPE"),
        "COORDS": literal(coord, "COORDINATES"), "TRANS_ID": literal(trans, "TRANSPORTER_ID"),
        "TRANS_DIVIDER": literal(trans, "DIVIDER"), "ADDRESS_KEY": literal(address, "ADDRESS"),
        "ADDRESS_DIVIDER": literal(address, "ADDRESS_DIVIDER"), "TEXT_KEY": literal(source(entries / "TextEntry.java"), "TEXT"),
    }
    displays = connection_displays(java, base)
    if not re.search(r"""Component.literal\('\[' \+ name \+ "\] "\).withStyle\(ChatFormatting\.\w+\)""",base):
        raise ValueError("Changed Java display name decoration")
    numbers = {k: i for i, (k, _) in enumerate(kinds)}
    required = {"UNKNOWN", "TEXT", "TRANSPORTER_ID", "ADDRESS", "COORDINATES", "STARGATE_CONNECTION_RESULT", "TRANSPORTER_COORDS_CONNECTION_RESULT", "TRANSPORTER_ID_CONNECTION_RESULT"}
    if not required <= numbers.keys():
        raise ValueError("Missing Java memory entry kind")
    lines = [f"pub const {k}: &str = {json.dumps(v)};" for k,v in constants.items()]
    lines += [f"const TYPE_{k}: i32 = {numbers[k]};" for k in sorted(required)]
    lines.append("pub fn result_class(kind:i32)->Option<&'static str> { match kind {")
    lines += [f"    TYPE_{kind} => Some({json.dumps(cls)})," for kind,cls in displays.items()]
    lines.append("    _ => None, } }")
    lines.append("const LABELS: &[&str] = &" + json.dumps([s for _,s in kinds]) + ";")
    lines.append("const COORD_FORMAT: [&str;4] = " + json.dumps(fragments) + ";")
    lines += ["pub fn capacity(id: &str) -> Option<usize> {", "    match id {"]
    lines += [f"        {json.dumps(k)} => Some({v})," for k,v in sorted(capacities.items())]
    lines += ["        _ => None,", "    }", "}"]
    for page in ("Edit", "Save"):
        screen = source(java / f"client/screens/crystal_computer/PocketCrystalComputer{page}Screen.java")
        limit = match(r"editBox\.setMaxLength\((\d+)\);", screen, page + " name limit")[1]
        lines.append(f"pub const {page.upper()}_NAME_LIMIT: usize = {limit};")
    main = source(java / "client/screens/crystal_computer/PocketCrystalComputerMainScreen.java")
    verify(main, "copyEntry", """
        executeOnCrystal(selectedCrystal, stack -> { if(stack.getItem() instanceof MemoryCrystalItem) {
            copiedIndex = index; copiedCrystal = selectedCrystal; copiedEntry = MemoryCrystalItem.loadMemoryEntry(stack, index);
        } return false; }); updateButtons();
    """)
    verify(main, "pasteEntry", "overwriteMemoryEntry(index, copiedEntry); stopCopy();")
    verify(main, "stopCopy", "copiedIndex = -1; copiedCrystal = SelectedCrystal.NONE; copiedEntry = null; updateButtons();")
    overwrite = match(r"memoryCrystalItem\.saveMemoryEntry\(stack,\s*copiedEntry,\s*(true|false)\)", method(main, "pasteNewEntry"), "pasteNewEntry")[1]
    verify(main, "pasteNewEntry", """
        executeOnCrystal(selectedCrystal, stack -> { if(stack.getItem() instanceof MemoryCrystalItem memoryCrystalItem) {
            memoryCrystalItem.saveMemoryEntry(stack, copiedEntry, OVERWRITE); return true;
        } return false; });
        copiedIndex = -1; copiedCrystal = SelectedCrystal.NONE; copiedEntry = null; updateButtons();
    """.replace("OVERWRITE", overwrite))
    lines.append(f"pub const PASTE_NEW_OVERWRITE: bool = {overwrite};")
    lines.append("pub fn copy_entry<T: Clone>(entries: &[T], hand: bool, index: usize) -> Option<(bool, usize, T)> {"
                 " Some((hand, index, entries.get(index)?.clone())) }")
    lines.append(OPERATIONS)
    dest = stage_dir / "src/crystal_memory_generated.rs"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assets = project_root / f"src/main/resources/assets/{namespace}"
    stage_translations(assets, stage_dir / f"assets/{namespace}", (s for _,s in kinds))
    return {"generatedModule": "src/crystal_memory_generated.rs", "memoryComponent": constants["COMPONENT"],
            "defaultCapacities": capacities, "entryTypes": numbers, "result_display_classes":displays, "deferred_entry_displays":{kind:f"{qualified} inherits Object.toString() and Object.hashCode(). Its class name is available; the JVM identity hash is absent from the entry's saved NBT." for kind,qualified in displays.items()}}


OPERATIONS = """pub fn append<T>(list: &mut Vec<T>, entry: T, capacity: usize, overwrite: bool) -> bool {
    let full = list.len() >= capacity;
    if full && !overwrite { return false; }
    push_with_overflow(list, entry, capacity);
    true
}

pub fn push_with_overflow<T>(list: &mut Vec<T>, entry: T, capacity: usize) -> Option<T> {
    let full = list.len() >= capacity;
    list.insert(0, entry);
    if full { list.pop() } else { None }
}

pub fn remove<T>(list: &mut Vec<T>, index: usize) -> bool {
    if index >= list.len() { return false; }
    list.remove(index);
    true
}

pub fn replace<T>(list: &mut [T], index: usize, entry: T) -> bool {
    let Some(slot) = list.get_mut(index) else { return false };
    *slot = entry;
    true
}

pub fn swap<T>(list: &mut [T], a: usize, b: usize) -> bool {
    if a == b || a >= list.len() || b >= list.len() { return false; }
    list.swap(a, b);
    true
}"""

