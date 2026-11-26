"""Read generated DHD inventory slots and original fuel ranges from Java."""
import json
import re

from stage_assets import write_json
from stage_mesh import source


def match(pattern, text, description):
    found = re.search(pattern, text)
    if not found:
        raise ValueError(f"Unsupported Java DHD generation rule: {description}")
    return found


def lifecycle(common):
    code = source(common / "block_entities/StructureGenEntity.java")
    members = match(r"enum Step\s*\{([^;]+);", code, "generation steps")[1]
    names = [name.strip() for name in members.split(",")]
    steps = {key: names.index(key) for key in ("SETUP", "READY", "GENERATED")}
    name = match(r'String GENERATION_STEP\s*=\s*"([^"]+)"', code, "generation key")[1]
    abstract = source(common / "block_entities/dhd/AbstractDHDEntity.java")
    match(r"void generateInStructure\([^)]*\)\s*\{\s*if\(generationStep == Step.SETUP\)"
          r"\s*generationStep = Step.READY;\s*\}", abstract, "structure readiness")
    return name, steps


def advance(nbt, data, common):
    key, phases = lifecycle(common)
    value = data.get(key)
    if type(value) is nbt.Byte and int(value) == phases["SETUP"]:
        data[key] = nbt.Byte(phases["READY"])
        return True
    return False


def stage(java, package):
    common = java / "common"
    key, phases = lifecycle(common)
    code = source(common / "block_entities/dhd/AbstractDHDEntity.java")
    crystal = source(common / "block_entities/dhd/CrystalDHDEntity.java")
    match(r"void generate\(\)\s*\{\s*generateCrystals\(\);\s*super.generate\(\);\s*\}",
          crystal, "crystal generation before core")
    match(r"void generate\(\)\s*\{\s*generateEnergyCore\(\);\s*generateAdditional\(Step.READY\);"
          r"\s*generationStep = Step.GENERATED;\s*\}", code, "core generation sequencing")
    match(r"!tag.contains\(ENERGY_INVENTORY\)\s*&&\s*tag.contains\(CRYSTAL_INVENTORY\)\)\s*generateEnergyCore",
          crystal, "legacy generated energy core")
    energy_inv = match(r'String ENERGY_INVENTORY\s*=\s*"([^"]+)"', code, "core inventory key")[1]
    crystal_inv = match(r'String CRYSTAL_INVENTORY\s*=\s*"([^"]+)"', crystal, "crystal inventory key")[1]
    block_source = source(common / "blocks/dhd/AbstractDHDBlock.java")
    for fragment in ("!level.isClientSide() && !player.isCreative()",
                     "new ItemStack(getDHD())", "blockentity.saveToItem(itemstack, level.registryAccess())",
                     "itementity.setDefaultPickUpDelay()", "level.addFreshEntity(itementity)"):
        if fragment not in block_source:
            raise ValueError("Review Java DHD player harvest: " + fragment)
    energy = source(common / "block_entities/tech/EnergyBlockEntity.java")
    protected = source(common / "block_entities/ProtectedBlockEntity.java")
    protected_key = match(r'String PROTECTED\s*=\s*"([^"]+)"', protected, "DHD protection key")[1]
    saved_fields = [
        key,
        match(r'String ENERGY\s*=\s*"([^"]+)"', energy, "DHD saved energy")[1],
        protected_key,
        *(match(rf'String {name}\s*=\s*"([^"]+)"', code, name)[1] for name in ("POINT_OF_ORIGIN", "SYMBOLS")),
    ]
    permission = source(common / "config/CommonPermissionConfig.java")
    permission_level = int(match(r'"server\.protected_dhd_permissions",\s*(\d+),', permission,
                                 "DHD protection level")[1])
    registrations = source(common / "init/BlockEntityInit.java")
    blocks = source(common / "init/BlockInit.java")
    items = source(common / "init/ItemInit.java")
    components = source(common / "init/DataComponentInit.java")
    namespace = match(r'MODID\s*=\s*"([^"]+)"', source(java / "StargateJourney.java"), "mod ID")[1]

    def item(field):
        return f"{namespace}:" + match(rf'\b{field}\s*=\s*ITEMS.register\("([^"]+)"', items, field)[1]

    def component(field):
        return f"{namespace}:" + match(rf'\b{field}\s*=\s*register\("([^"]+)"', components, field)[1]

    def fuel_type(class_name):
        folder = "energy_cores/" if class_name == "FusionCoreItem" else ""
        body = source(common / "items" / (folder + class_name + ".java"))
        item_field, component_field = match(
            r"static ItemStack random(?:FusionCore|FuelRod)\(int minCapacity, int maxCapacity\)\s*\{\s*"
            r"ItemStack (\w+) = new ItemStack\(ItemInit\.(\w+)\.get\(\)\);\s*Random random = new Random\(\);"
            r"\s*\1.set\(DataComponentInit\.(\w+), random.nextInt\(minCapacity, maxCapacity \+ 1\)\);",
            body, class_name).groups()[1:]
        return item(item_field), component(component_field)

    def slots(method, handler, definition, length):
        body = match(rf"void {method}\(\)\s*\{{([^{{}}]*)\}}", definition, method)[1].strip()
        parts = re.findall(rf"{handler}\.setStackInSlot\((\d+),\s*([^;\n]+)\);", body)
        if not parts or len(parts) != body.count(";"):
            raise ValueError(f"Unrecognized Java {method} statements")
        out = {}
        for index, constructor in parts:
            index = int(index)
            if index in out or not 0 <= index < length:
                raise ValueError(f"Invalid Java {method} slot {index}")
            plain = re.fullmatch(r"new ItemStack\(ItemInit\.(\w+)\.get\(\)\)", constructor)
            random = re.fullmatch(
                r"(FusionCoreItem|NaquadahFuelRodItem)\.random(?:FusionCore|FuelRod)"
                r"\((Common\w+Config)\.(\w+)\.get\(\) / (\d+), \2\.\3\.get\(\)\)", constructor)
            if plain:
                out[index] = (item(plain[1]), None)
            elif random:
                config = source(common / "config" / (random[2] + ".java"))
                cap = int(match(rf'\.defineInRange\("server\.{random[3]}",\s*([\d_]+),', config,
                                random[3])[1].replace("_", ""))
                if not 0 < cap < 2**31 - 1 or int(random[4]) == 0:
                    raise ValueError(f"Invalid fuel range for {random[1]}")
                id, data_field = fuel_type(random[1])
                out[index] = (id, (data_field, cap // int(random[4]), cap))
            else:
                raise ValueError(f"Unsupported generated DHD item: {constructor}")
        return out

    profiles = {}
    pattern = (r'BLOCK_ENTITIES.register\("([^"]+)",\s*\(\)\s*->\s*'
               r'BlockEntityType.Builder.of\((\w+DHDEntity)::new,\s*BlockInit\.(\w+)\.get\(\)')
    for entity, name, java_field in re.findall(pattern, registrations):
        block = match(rf'\b{java_field}\s*=\s*\w+\("([^"]+)"', blocks, java_field)[1]
        java_block = source(common / "blocks/dhd" / (name.removesuffix("Entity") + "Block.java"))
        match(rf"Block getDHD\(\)\s*\{{\s*return BlockInit\.{java_field}\.get\(\);",
              java_block, f"{name} dropped item")
        loot = f"data/{namespace}/loot_table/blocks/{block}.json"
        if (java.parents[3] / "resources" / loot).is_file():
            raise ValueError(f"Review original loot alongside {name}'s explicit player drop")
        write_json(package / loot, {"type": "minecraft:block", "pools": []})
        body = source(common / "block_entities/dhd" / (name + ".java"))
        profiles[f"{namespace}:{block}"] = (f"{namespace}:{entity}",
                                            slots("generateCrystals", "crystalHandler", body, 9),
                                            slots("generateEnergyCore", "energyItemHandler", body, 2))
    if not profiles:
        raise ValueError("Missing Java DHD block-entity registrations")

    def rust_slots(entries):
        chunks = []
        for index, (id, fuel) in entries.items():
            if fuel:
                field, minimum, maximum = fuel
                fuel_data = f"Some(({json.dumps(field)}, {minimum}, {maximum}))"
            else:
                fuel_data = "None"
            chunks.append(f"({index}, {json.dumps(id)}, {fuel_data})")
        return "&[" + ", ".join(chunks) + "]"

    rows = [f'    ({json.dumps(name)}, {json.dumps(entity)}, {rust_slots(crystals)}, {rust_slots(energy)}),'
            for name, (entity, crystals, energy) in profiles.items()]
    constants = {"STEP": key, "ENERGY_INVENTORY": energy_inv, "CRYSTAL_INVENTORY": crystal_inv,
                 "PROTECTED_KEY": protected_key}
    (package / "src/dhd_generated_loadouts.rs").write_text(
        "// Generated from the original DHD subclasses and fuel item factories.\n"
        + "".join(f"pub(super) const {name}: &str = {json.dumps(value)};\n" for name, value in constants.items())
        + f"pub(super) const SAVED_FIELDS: &[&str] = &{json.dumps(saved_fields)};\n"
        + f"pub(super) const HARVEST_PERMISSION: u8 = {permission_level};\n"
        + "".join(f"const {name}: i8 = {phases[name]};\n" for name in ("SETUP", "READY", "GENERATED"))
        + "const PROFILES: &[(&str, &str, &[GeneratedSlot], &[GeneratedSlot])] = &[\n"
        + "\n".join(rows) + "\n];\n", encoding="utf-8")
    return {"registered_loadouts": len(profiles), "ready_step": phases["READY"]}
