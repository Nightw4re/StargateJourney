"""Read the ZPM item, holder registrations and device rules from upstream Java."""
import json
import os
from pathlib import Path
import re

from stage_zpm_settings import schema
from stage_render_light import from_java_light
from stage_assets import read_json, stage_translations, write_json
from stage_mesh import source
from stage_zpm_vanilla_light import rules as vanilla_light_rules
from stage_zpm_vanilla_light import source_release as vanilla_source_release
from prepare_worldgen_sources import versions


def extract(pattern, text, description):
    found = re.search(pattern, text)
    if not found:
        raise ValueError("Unsupported Java ZPM " + description)
    return found[1]


def stage(java, package):
    common = java / "common"
    item = source(common / "items/ZeroPointModule.java")
    regs = source(common / "init/ItemInit.java")
    zpm = extract(r'\bZPM = ITEMS.register\("([^"]+)"', regs, "item registration")
    components = source(common / "init/DataComponentInit.java")
    entropy = extract(r'\bENTROPY = register\("([^"]+)",\s*builder -> builder.persistent\(Codec.INT\)\)',
                      components, "entropy component")
    cfg = source(common / "config/CommonZPMConfig.java")
    permissions = source(common / "config/CommonPermissionConfig.java")

    def numeric(key):
        return int(extract(r'\.defineInRange\("server\.' + key + r'",\s*([\d_]+)L?,',
                           cfg, key).replace("_", ""))

    def enabled(key):
        return extract(r'\.define\("server\.' + key + r'",\s*(true|false)', cfg, key)

    general = source(common / "config/StargateJourneyConfig.java")
    disable = extract(r'"server.disable_energy_requirements",\s*(true|false)', general, "energy requirement")
    max_entropy = numeric("zpm_max_entropy")
    options, _ = schema(common, source)
    level_energy = next(iter(options.rows.values()))[1]
    if not 0 < max_entropy <= 2**31 - 1 or not 0 < level_energy <= 2**63 - 1:
        raise ValueError("Invalid Java Zero Point Module bounds")
    bar = extract(r'Math.round\(([\d.]+)F \* getFullPercentage\(stack\)\)', item, "item bar")
    color = extract(r'getBarColor\([^)]*\)\s*\{\s*return (\d+);', item, "item bar color")
    labels = re.findall(r'Component.translatable\("([^"]+)"\).*?ChatFormatting\.(\w+)', item, re.S)
    description = extract(r'ComponentHelper.description\("([^"]+)"\)', item, "description")
    if len(labels) != 2 or "return !StargateJourneyConfig.disable_energy_use.get();" not in item:
        raise ValueError("Review ZeroPointModule display")
    lines = [f'pub const ITEM: &str = "sgjourney:{zpm}";',
             f'pub const ENTROPY: &str = "sgjourney:{entropy}";',
             f"pub const MAX_ENTROPY: i32 = {max_entropy};",
             f"pub const LEVEL_ENERGY: i64 = {level_energy};",
             f"pub const BAR_WIDTH: f32 = {bar};",
             f"pub const BAR_COLOR: u32 = {color};",
             f"pub const ENERGY_DISABLED: bool = {disable};",
             f"pub const EXTERNAL_ITEM_CAPABILITY: bool = {enabled('zpm_has_energy_capability')};",
             f"pub const EXTERNAL_EXTRACTION: bool = {enabled('other_mods_use_zero_point_energy')};",
             f"pub const DESCRIPTION: &str = {json.dumps(description)};"]
    keys = [description]
    for symbol, (key, style) in zip(("ENTROPY_LINE", "ENERGY_LINE"), labels):
        lines.append(f"pub const {symbol}: (&str, &str) = ({json.dumps(key)}, {json.dumps(style.lower())});")
        keys.append(key)
    base = source(common / "block_entities/zpm/AbstractZPMHolderEntity.java")
    inventory = extract(r'String INVENTORY = "([^"]+)"', base, "holder inventory")
    slots = extract(r'new ItemStackHandler\((\d+)\)', base, "holder slot count")
    if slots != "1" or "stack.isEmpty() || stack.is(ItemInit.ZPM.get())" not in base:
        raise ValueError("Review the original ZPM holder slot policy")
    permission = source(common / "block_entities/ProtectedBlockEntity.java")
    protected = extract(r'String PROTECTED = "([^"]+)"', permission, "protected field")
    lines.extend([f"pub const INVENTORY: &str = {json.dumps(inventory)};",
                  f"pub const PROTECTED: &str = {json.dumps(protected)};"])

    blocks = source(common / "init/BlockInit.java")
    registrations = source(common / "init/BlockEntityInit.java")
    caps = source(java / "StargateJourney.java")
    renderer = java / "client/render/block_entity/zpm"
    base_render = source(renderer / "AbstractZPMHolderRenderer.java")
    light = extract(r'WORKING_ZPM_LIGHT = (\d+);', base_render, "powered item light")
    if "ItemDisplayContext.FIRST_PERSON_RIGHT_HAND" not in base_render:
        raise ValueError("Review the ZPM renderer's item transform")
    if not re.search(r"ZeroPointModule\.hasEnergy\(itemStack\)\s*\?\s*WORKING_ZPM_LIGHT\s*:\s*combinedLight", base_render):
        raise ValueError("Review the charged and discharged ZPM lighting policy")
    lines.append(f"pub const WORKING_LIGHT: u32 = {from_java_light(int(light))};")
    interaction = source(common / "blocks/zpm/AbstractZPMHolderBlock.java")
    for rule in ("!hasPermissions(level, pos, state, player, true)",
                 "itemHandler.extractItem(0, 1, false)",
                 "itemHandler.insertItem(0, itemInHand, false)", "zpmHolder.drops()"):
        if rule not in interaction:
            raise ValueError(f"Review Java ZPM holder interaction: {rule}")
    export = source(common / "block_entities/zpm/AbstractZPMEnergyExtractorEntity.java")
    if "level.getCapability(Capabilities.EnergyStorage.BLOCK, otherPos, outputDirection.getOpposite())" not in export:
        raise ValueError("Review ZPM output target or side")

    lines.append("const DEVICES: &[Device] = &[")
    device_ids = []
    for role in ("Holder", "Plug", "Port", "Hub"):
        lower = role.lower()
        cls = f"ZPM{role}"
        field = f"ZPM_{role.upper()}"
        block = extract(rf'{field} = registerBlock\("([^"]+)"', blocks, f"{role} block")
        entity = extract(rf'{field} = BLOCK_ENTITIES.register\("([^"]+)"', registrations, f"{role} block entity")
        if f"BlockEntityType.Builder.of({cls}Entity::new, BlockInit.{field}.get())" not in registrations:
            raise ValueError(f"Unexpected {role} block entity type")
        if f"Capabilities.ItemHandler.BLOCK, BlockEntityInit.{field}.get()" not in caps:
            raise ValueError(f"Review Java {role} automation availability")
        rules = source(common / "block_entities/zpm" / (cls + "Entity.java"))
        deny = extract(r'Component.translatable\("([^"]+)"\).withStyle\(ChatFormatting.DARK_RED\)', rules, f"{role} permission feedback")
        keys.append(deny)
        level = int(extract(rf'"server.protected_zpm_{lower}_permissions",\s*(\d+),', permissions, f"{role} permissions"))
        view = source(renderer / (cls + "Renderer.java"))
        center = [float(value) for value in extract(r'stack.translate\(([^)]+)\)', view, f"{role} render offset").split(",")]
        light_sample = "None"
        if role == "Hub":
            sample = re.search(
                r'(\w+)\.setWithOffset\(zpmHub.getBlockPos\(\), Direction\.(UP|DOWN|NORTH|SOUTH|WEST|EAST)\);\s*'
                r'int (\w+) = LevelRenderer\.getLightColor\(zpmHub.getLevel\(\), \1\);\s*'
                r'renderZPM\(zpmHub.getHeldItemStack\(\), stack, source, \3, combinedOverlay\);',
                view,
            )
            if not sample:
                raise ValueError("Review Java ZPM Hub light sampling")
            light_sample = f"Some(Direction::{sample[2].title()})"
        if role != "Holder":
            if f"Capabilities.EnergyStorage.BLOCK, BlockEntityInit.{field}.get()" not in caps:
                raise ValueError(f"Review Java {role} energy availability")
            transfer = numeric(extract(r'return CommonZPMConfig\.(\w+)\.get\(\);', rules, f"{role} max extraction"))
            directions = re.findall(r'outputEnergy\(Direction\.(\w+)\)', rules)
            expected = {"Hub": ["DOWN"], "Plug": ["DOWN", "WEST", "EAST", "NORTH", "SOUTH"], "Port": []}
            if directions != expected[role] or (role == "Port" and ".getOpposite());" not in rules):
                raise ValueError(f"Review Java {role} output rules")
        else:
            transfer = 0
        device_ids.append(f"sgjourney:{block}")
        lines.append(f'    Device {{ block: "sgjourney:{block}", entity: "sgjourney:{entity}", role: Role::{role},'
                     f' reach: {transfer}, permission: {level}, deny: {json.dumps(deny)},'
                     f' center: {center}, light_sample: {light_sample} }},')
        path = package / f"data/sgjourney/horizon/block/{block}.json"
        desc = read_json(path)
        initializer = extract(rf'{field} = registerBlock\("{re.escape(block)}",\s*\(\) -> new {cls}Block\(([^;]+)',
                              blocks, f"{role} block properties")
        desc.setdefault("properties", {})["requires_tool"] = ".requiresCorrectToolForDrops()" in initializer
        behavior = source(common / "blocks/zpm" / (cls + "Block.java"))
        if role in ("Holder", "Plug"):
            boxes = {key: [float(value.strip().rstrip("D")) / 16 for value in dimensions.split(",")]
                     for key, dimensions in re.findall(r"VoxelShape (\w+) = Block\.box\(([^)]+)\)", behavior)}
            if role == "Holder":
                shape = extract(r"return (ZPM_HOLDER);", behavior, "holder shape")
                desc["shapes"] = {"default": [boxes[shape]]}
            else:
                shape = re.search(r"getAxis\(\) == Direction.Axis.X \? (\w+) : (\w+)", behavior)
                choices = {key: [boxes[name.strip()] for name in parts.split(",")]
                           for key, parts in re.findall(r"VoxelShape (\w+) = Shapes.or\(([^)]+)\)", behavior)}
                if not shape:
                    raise ValueError("Unsupported ZPM Plug shape selection")
                states = {name: choices[shape[1] if name in ("east", "west") else shape[2]]
                          for name in ("north", "south", "east", "west")}
                desc["shapes"] = {"properties": ["facing"], "values": states}
        write_json(path, desc)
    lines.append("];")
    transfer = source(common / "block_entities/zpm/AbstractZPMEnergyExtractorEntity.java")
    if not all(fragment in transfer for fragment in (
        "if(blockEntity == null)", "if(otherEnergy instanceof SGJourneyEnergy sgjourneyEnergy)",
        "sgjourneyEnergy.receiveZeroPointEnergy(simulatedOutputAmount, true)",
    )):
        raise ValueError("Review Java ZPM destination selection")
    assets = java.parents[3] / "resources/assets/sgjourney"
    stage_translations(assets, package / "assets/sgjourney", keys)
    vanilla_root = os.environ.get("SGJ_VANILLA_JAVA_SOURCES")
    vanilla_release = None
    if vanilla_root:
        vanilla_root = Path(vanilla_root)
        vanilla_release = vanilla_source_release(vanilla_root, versions(java.parents[5])[0])
        vanilla_full, vanilla_emissive, vanilla_digests = vanilla_light_rules(vanilla_root)
    else:
        vanilla_full, vanilla_emissive, vanilla_digests = 0, [], {}
    lines.append(f"const VANILLA_FULL_LIGHT: u32 = {from_java_light(vanilla_full)};")
    lines.append("const VANILLA_EMISSIVE: &[(&str, Option<(&str, &str)>)] = &[")
    for block, condition in vanilla_emissive:
        predicate = "None" if condition is None else f"Some(({json.dumps(condition[0])}, {json.dumps(condition[1])}))"
        lines.append(f"    ({json.dumps(block)}, {predicate}),")
    lines.append("];")
    (package / "src/zpm_settings_generated.rs").write_text(options.rust()+"\n", encoding="utf-8")
    (package / "src/zpm_generated.rs").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "item": f"sgjourney:{zpm}", "holders": device_ids, "max_entropy": max_entropy,
        "energy_per_entropy_level": level_energy,
        "energy_path": "Native 64-bit receivers cover the original gates, DHDs, interfaces, rings, ring panel, cables, batteries, liquidizers, and crystallizers. The separate generic Horizon EnergyHandler uses Java's regular-energy bounds.",
        "render_light": {"working_java": int(light), "working_horizon": from_java_light(int(light)),
                         "discharged_hub": "Resamples propagated sky and block light and the original neighboring state's static emission on each draw.",
                         "vanilla_emissive_blocks": dict(vanilla_emissive),
                         "vanilla_java_source_release": vanilla_release,
                         "vanilla_java_source_sha256": vanilla_digests},
        "deferred_runtime": {
            "hub_lighting": (
                "The pinned client exposes LevelRef.brightness and BlockStates.light_emission(state), but no lookup for "
                "third-party emissiveRendering or separate raw dynamic emission. "
                + ("The original vanilla emissive rules are staged from the supplied Java sources."
                   if vanilla_digests else "Set SGJ_VANILLA_JAVA_SOURCES to the original NeoForm Minecraft Java source tree to convert the stock emissive rules.")
            ),
        },
    }
