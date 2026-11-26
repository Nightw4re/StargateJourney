"""Extract route settings and ring network registrations used by TransporterNetwork."""

from pathlib import Path
import json
import re
from stage_assets import write_json
from stage_dhd_crystals import registered_items


def capture(pattern, text):
    match = re.search(pattern, text)
    if not match:
        raise ValueError(f"Unsupported Java transporter setting: {pattern}")
    return match.group(1)


def generate_route(java: Path, stage: Path):
    common = java / "common"
    settings = (common / "config/CommonTransporterConfig.java").read_text(encoding="utf-8")
    controller = (common / "block_entities/transporter_controller/TransporterControllerEntity.java").read_text(encoding="utf-8")
    rings = (common / "block_entities/transporter/AbstractTransportRingsEntity.java").read_text(encoding="utf-8")
    general = (common / "config/StargateJourneyConfig.java").read_text(encoding="utf-8")
    energy = capture(r'"server\.disable_energy_requirements",\s*(true|false)', general) == "false"
    config = lambda key: int(capture(rf'"server\.{key}",\s*([\d_]+)L?', settings).replace("_", ""))
    id_class = (common / "sgjourney/TransporterID.java").read_text(encoding="utf-8")
    id_tag = capture(r'\bString TRANSPORTER_ID\s*=\s*"([^"]+)"', id_class)
    # The Horizon save index and ticket adapter implement these game-side Java calls.
    # Stop staging on an incompatible rebase so a changed policy cannot silently drift.
    block_list = (common / "data/BlockEntityList.java").read_text(encoding="utf-8")
    contracts = [
        (id_class, r"return\s+AddressGenerationRules\.sample\(0,\s*FULL_ID_LENGTH,\s*MAX_SYMBOL\s*\+\s*1,\s*seed,\s*false\);", "ID sampler"),
        (block_list, r"transporterID\s*=\s*TransporterID\.Immutable\.randomID\(randomSource\.nextLong\(\)\);\s*\}\s*while\(containsTransporter\(transporterID\)\);", "ID uniqueness"),
        (rings, r"void setConnected\(boolean connected\)\s*\{[^}]*loadChunk\(connected\);", "chunk lifetime"),
    ]
    for text, pattern, name in contracts:
        if not re.search(pattern, text):
            raise ValueError(f"Unsupported Java transporter {name}")
    connection = (common / "sgjourney/TransporterConnection.java").read_text(encoding="utf-8")
    relay = capture(r"isRelayed\([^{}]+\)\s*\{\s*(?://[^\n]*\n\s*)*return (false);\s*\}", connection)
    surcharge = capture(r'SYSTEM_WIDE\("system_wide",\s*(\w+),\s*false\)', connection)
    setting = capture(rf"long {surcharge}\s*=\s*CommonTransporterConfig\.(\w+)\.get\(\)", connection)
    center_slot = capture(r"allowInterdimensionalTransport\s*=\s*crystalItemHandler\.getStackInSlot\((\d+)\)\.getItem\(\) instanceof MaterializationCrystalItem;", rings)
    code = [
        f"pub const DIMENSION_COST: i64 = {config(setting)};",
        f"pub const RELAY_AVAILABLE: bool = {relay};",
        f"pub const MATERIALIZATION_SLOT: i32 = {center_slot};",
        f"pub const ID_TAG: &str = {json.dumps(id_tag)};",
        "// Generated from original ring entity registrations and Java configuration defaults.",
        f"pub const REQUIRE_ENERGY: bool = {str(energy).lower()};",
        f"pub const BASE_COST: i64 = {config('transporter_transport_energy_cost')};",
        f"pub const DISTANCE_COST: i64 = {config('transporter_transport_distance_energy_cost')};",
        "pub const LINK_RANGE: i32 = " + capture(r"DEFAULT_CONNECTION_DISTANCE\s*=\s*(\d+)\s*;", controller) + ";",
        "pub const DEFAULT_EFFICIENCY: i32 = " + capture(r"DEFAULT_TRANSFER_EFFICIENCY\s*=\s*(\d+)\s*;", rings) + ";",
        "pub const RINGS: &[(&str, i32, i64)] = &[",
    ]
    init = (common / "init/BlockEntityInit.java").read_text(encoding="utf-8")
    receive_rows = []
    for path in sorted((common / "block_entities/transporter").glob("*.java")):
        source = path.read_text(encoding="utf-8")
        if not re.search(r"extends\s+AbstractTransportRingsEntity\b", source):
            continue
        reg = re.search(r"super\(BlockEntityInit\.(\w+)\.get\(\),\s*TransporterInit\.\w+\.get\(\),\s*pos,\s*state,\s*(\d+)\);", source)
        if not reg:
            raise ValueError(f"Unsupported ring constructor in {path}")
        key = capture(rf'{reg[1]}\s*=\s*BLOCK_ENTITIES\.register\("([^"]+)"', init)
        capacity = capture(r"getEnergyCapacity\(\)\s*\{\s*return SyncedConfig\.(\w+)\.get\(\);", source)
        code.append(f'    ({json.dumps("sgjourney:" + key)}, {reg[2]}, {config(capacity)}),')
        setting = capture(r"getMaxEnergyReceive\(\)\s*\{\s*return CommonTransporterConfig\.(\w+)\.get\(\);", source)
        receive = config(setting)
        maximum = (1 << 32) - 1  # Horizon's EnergyHandler.extract takes a u32.
        if receive > maximum:
            raise ValueError(
                f"CommonTransporterConfig.java: server.{setting}={receive} for sgjourney:{key} "
                f"exceeds Horizon's u32 energy transfer limit ({maximum})"
            )
        receive_rows.append(f'    ({json.dumps("sgjourney:" + key)}, {receive}),')
    if not receive_rows:
        raise ValueError("No ring network registrations found")
    code.append("];")
    menu = (common / "menu/TransportRingsMenu.java").read_text(encoding="utf-8")
    init_menu = (common / "init/MenuInit.java").read_text(encoding="utf-8")
    screen = (java / "client/screens/TransportRingsScreen.java").read_text(encoding="utf-8")
    permission = (common / "config/CommonPermissionConfig.java").read_text(encoding="utf-8")
    perm = capture(r'"server\.protected_transporter_permissions",\s*(\d+)', permission)
    code.append(f"pub const PERMISSION: u8 = {perm};")
    slots = re.findall(r'new SlotItemHandler\(this\.blockEntity\.(\w+),\s*(\d+),\s*(\d+),\s*(\d+)\)', menu)
    if [(a, int(b)) for a,b,*_ in slots] != [("crystalItemHandler", i) for i in range(9)] + [("energyItemHandler",0)]:
        raise ValueError("Transport rings menu inventory mapping changed")
    code.append(f"pub const CELL_SLOT: u32 = {len(slots)-1};")
    code.append(f"pub const SLOTS: [[f32;2]; {len(slots)}] = [" + ", ".join(f"[{x}.0,{y}.0]" for _,_,x,y in slots) + "];")
    xy = re.search(r"addPlayerInventory\(inventory, (\d+), (\d+)\)",menu)
    if not xy: raise ValueError("Missing transport rings player slots")
    code.append(f"pub const INVENTORY: [f32;2] = [{xy[1]}.0,{xy[2]}.0];")
    by_class = registered_items(java)
    all_crystals = [item for family, items in by_class.items() if family.endswith(("CrystalItem","CrystalItem.Advanced")) for item in items]
    center = by_class["MaterializationCrystalItem"] + by_class["MaterializationCrystalItem.Advanced"]
    for name, ids in [("CRYSTALS",all_crystals),("CENTER_ITEMS",center)]:
        code.append(f"pub const {name}: &[&str] = &{json.dumps(ids)};")
    code.append("pub const MENUS: &[(&str,&str)] = &[")
    for variant, menu_id in re.findall(r'registerMenuType\(TransportRingsMenu\.(\w+)::new, "([\w/]+)"\)', init_menu):
        variant_body = screen[screen.index(f"class {variant} "):]
        asset = capture(r'super\(menu, playerInventory, title, StargateJourney\.sgjourneyLocation\("(textures/[^"]+\.png)"\)', variant_body)
        sprite = asset.removeprefix("textures/").removesuffix(".png")
        path = stage / "assets/sgjourney" / asset
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes((java.parents[3]/"resources/assets/sgjourney"/asset).read_bytes())
        write_json(stage / f"data/sgjourney/horizon/menu/{menu_id}.json", {"slots": len(slots)})
        code.append(f'    ("sgjourney:{menu_id}","sgjourney:{sprite}"),')
    code.append("];")
    code.append("pub const RECEIVE: &[(&str,u32)] = &[")
    code.extend(receive_rows)
    code.append("];")
    (stage / "src/ring_route_generated.rs").write_text("\n".join(code) + "\n", encoding="utf-8")

