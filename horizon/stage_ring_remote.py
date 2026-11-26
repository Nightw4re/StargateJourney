"""Extract the RingRemoteItem dispatch and holder policy from the upstream sources."""
import json
import re

from stage_assets import stage_translations
from stage_crystal_programming import capture, require, tooltip_style
from stage_dhd_crystals import registered_items
from stage_mesh import source


def generate(java, assets, stage):
    remote = source(java / "common/items/RingRemoteItem.java")
    registry = source(java / "common/init/ItemInit.java")
    components = source(java / "common/init/DataComponentInit.java")
    locator = source(java / "common/misc/LocatorHelper.java")
    namespace = capture(r'MODID\s*=\s*"([^"]+)"', source(java / "StargateJourney.java"), "remote namespace")
    ids = registered_items(java)
    remote_id, = ids["RingRemoteItem"]
    field = capture(r'(\w+)\s*=\s*ITEMS\.register\("' + re.escape(remote_id.split(":")[1]) + r'"', registry, "ring remote registration")
    require(source(java / "StargateJourney.java"),
            f"event.registerItem(Capabilities.ItemHandler.ITEM, (stack, context) -> new RingRemoteItem.ItemHandler(stack, DataComponents.CONTAINER), ItemInit.{field});",
            "ring remote holder capability")
    index = capture(r'INDEX\s*=\s*register\("([^"]+)",\s*builder\s*->\s*builder\.persistent\(Codec.INT\)', components, "remote index codec")
    accepted = capture(r'case\s+([\w,\s]+)\s*->\s*true;', remote, "remote crystal filter")
    families = [name.strip().title() + "CrystalItem" for name in accepted.split(",")]
    limits = {}
    for family in families:
        for cls in [family, family + ".Advanced"]:
            for entry in ids.get(cls, []):
                name = entry.split(":")[1]
                props = capture(r'ITEMS\.register\("' + re.escape(name) + r'"\s*,([^;]+);', registry, "remote crystal registration")
                limits[entry] = int(capture(r'\.stacksTo\((\d+)\)', props, "remote crystal limit"))
    if not limits:
        raise ValueError("No registered crystals match RingRemoteItem")
    require(locator, "level.getChunk(x, z)", "remote source chunk acquisition")
    radius = int(capture(r'getNearestTransporter\(level, player.blockPosition\(\), (\d+)\)', remote, "remote discovery range"))
    require(locator, "int chunkDistance = SectionPos.blockToSectionCoord(maxDistance);", "ring remote chunk radius")
    require(locator, "transportRings.sort(Comparator.comparing(transporter -> CoordinateHelper.Relative.distanceSqr(centerPos, transporter.getBlockPos())));", "remote source ordering")
    require(remote, "switch(type) { case MEMORY -> handleMemoryTransport(player, ringRemoteStack, crystalStack, transporter); default -> nearestTransport((ServerLevel) level, player, transporter); }", "remote destination modes")
    require(remote, "!connectedTransporter.getID().equals(transporter.getID()) && !transporter.isNetworkRestricted(connectedTransporter.getNetworks()) && !connectedTransporter.isNetworkRestricted(transporter.getNetworks())", "remote destination network")
    require(remote, "if(player.isShiftKeyDown()) handleDestinationSelect(stack, player); else if(!player.isShiftKeyDown()) handleTransport(level, player, hand);", "remote use dispatch")
    require(remote, "if(MemoryCrystalItem.getMemoryListSize(getHeldItem(ringRemoteStack)) == 0) return;", "remote empty selection")
    advance = capture(r'if\(index (>=|>) getTotalIndexCount\(ringRemoteStack\)\)', remote, "remote wrap comparison")
    require(remote, "int index = incrementIndex(ringRemoteStack);", "selection increment")
    reset = capture(r'if\(memoryListSize (>=|>) index\)\s*setIndex\(ringRemoteStack, 0\);', remote, "remote index reset")
    require(remote, "case MEMORY -> MemoryCrystalItem.getMemoryListSize(getHeldItem(ringRemoteStack));", "memory entry count")
    require(remote, "return stack.isEmpty() || stack.getItem() instanceof AbstractCrystalItem crystal && RingRemoteItem.isCorrectCrystalType(crystal.getType());", "remote slot filter")
    require(locator, "for(int x = chunkX - chunkDistance; x <= chunkX + chunkDistance; x++) { for(int z = chunkZ - chunkDistance; z <= chunkZ + chunkDistance; z++)", "remote source chunk window")
    require(locator, "if(level.getBlockEntity(pos) instanceof AbstractTransporterEntity<?> transporter) transporters.add(transporter); } } } return transporters;", "remote source candidates")
    index_prefix = re.search(r'if\(isSelected\)\s*return "([^"]*)" \+ index \+ "([^"]*)";\s*return "([^"]*)" \+ index \+ "([^"]*)";', remote)
    if not index_prefix:
        raise ValueError("Unsupported ring remote tooltip index prefix")
    keys = {}
    for prefix, variable in (("no_transport_rings_nearby","NO_RINGS"),("transport_rings_busy","BUSY"),("invalid_entry","INVALID")):
        keys[variable] = capture(r'"(message\.[\w.]+\.' + prefix + r')"', remote, variable)
    for var, pat in (("HOLDING",r'itemComponent = Component.translatable\("([^"]+)"\)'),
                     ("INVALID_TOOLTIP",r'return Component.translatable\("([^"]+)"\)\.withStyle\(ChatFormatting.DARK_RED\)')):
        keys[var] = capture(pat, remote, var)
    # idTransport, coordTransport and the fallback nearest mode emit original error components.
    display = r'if\(feedback.feedback\(\).isError\(\)\)\s*player.displayClientMessage\(feedback.getMessageComponent\(\), true\);'
    for method in ["idTransport", "coordTransport", "nearestTransport"]:
        signature = re.search(r'void '+method+r'\([^)]*\)\s*\{', remote)
        if signature is None or not re.search(display,remote[signature.end():].split("void ",1)[0]):
            raise ValueError("Review remote feedback delivery in "+method)
    helper = source(java / "common/misc/ComponentHelper.java")
    hints = re.findall(r'tooltipComponents.add\(ComponentHelper\.(usage|description)\("([^"]+)"\)\);', remote)
    lines = [f'pub const REMOTE: &str = "{remote_id}";', f'pub const INDEX: &str = "{namespace}:{index}";',
             f'pub const SEARCH_BLOCKS: i32 = {radius};',
             f'pub const ACCEPTED: &[&str] = &{json.dumps(sorted(limits))};',
             'pub fn limit(id: &str) -> u32 { match id {']
    lines += [f'    "{k}" => {v},' for k, v in sorted(limits.items())]
    lines += ['    _ => 0,', '} }',
              'pub fn next(index: i32, count: usize) -> Option<i32> {',
              '    if count == 0 { return None; }',
              '    let next = index.wrapping_add(1);',
              f'    Some(if i64::from(next) {advance} count as i64 {{ 0 }} else {{ next }})',
              '}',
              f'pub fn reset(size: usize, index: i32) -> bool {{ size as i64 {reset} i64::from(index) }}']
    memory_ids = ids["MemoryCrystalItem"] + ids.get("MemoryCrystalItem.Advanced", [])
    lines.extend(["#[derive(Clone, Copy, Debug, PartialEq, Eq)]",
                  "pub enum UseMode { Select, Memory, Nearest }",
                  "pub fn use_mode(sneaking: bool, item: Option<&str>) -> UseMode {",
                  "    if sneaking { return UseMode::Select; }",
                  "    match item {",
                  "        Some(" + " | ".join(json.dumps(name) for name in sorted(memory_ids)) + ") => UseMode::Memory,",
                  "        _ => UseMode::Nearest,", "    }", "}"])
    lines.append("pub const PREFIX: [&str;4] = " + json.dumps(index_prefix.groups()) + ";")
    lines.extend(["pub fn source_chunks(block:i32) -> std::ops::RangeInclusive<i32> {",
                  "    let center = block.div_euclid(16);",
                  "    let radius = SEARCH_BLOCKS.div_euclid(16);",
                  "    center-radius..=center+radius", "}"])
    lines += [f'pub const {k}: &str = {json.dumps(v)};' for k, v in keys.items()]
    lines.append('pub const HINTS: &[(&str,u32,bool)] = &[')
    for kind, key in hints:
        shade, italic = tooltip_style(helper,kind)
        lines.append(f'    ({json.dumps(key)},{shade},{str(italic).lower()}),')
    lines.append('];')
    for name in ["NO_RINGS","BUSY","INVALID"]:
        color = capture(r'player.displayClientMessage\(Component.translatable\("'+re.escape(keys[name])+r'"\).withStyle\(ChatFormatting\.(\w+)\), true\)',remote,name+" error color")
        lines.append(f'pub const {name}_COLOR: &str="{color.lower()}";')
    path = stage / "src/ring_remote_generated.rs"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text("\n".join(lines)+"\n",encoding="utf-8")
    stage_translations(assets,stage / "assets" / namespace,[*keys.values(),*(k for _,k in hints)])
    return {"item": remote_id, "holderLimits": limits, "searchBlocks": radius,
            "generatedModule": path.relative_to(stage).as_posix(),
            "deferred_source_discovery": [], "source_discovery": "Original complete chunk window. Missing chunks use transient scoped tickets before distance ranking, with a 200-tick timeout."}

