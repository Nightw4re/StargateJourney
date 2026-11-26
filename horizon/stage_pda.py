"""Read the original PDA scanner messages in their declared order."""
import json
import re
from pathlib import Path

from stage_assets import stage_translations
from stage_mesh import source


def require(text, pattern):
    found = re.search(pattern, text)
    if found is None:
        raise ValueError("PDA source changed: " + pattern)
    return found.group(1)


def stage(resources, output):
    common = resources.parent / "java/net/povstalec/sgjourney/common"
    registry = source(common / "init/ItemInit.java")
    item = require(registry, r'ITEMS.register\("([^"]+)",\s*\(\) -> new PDAItem\(')
    pda = source(common / "items/PDAItem.java")
    from stage_gate_feedback import generate as feedback_messages
    from stage_incoming_gate_reset import generate as incoming_reset
    rows, keys = feedback_messages(common)
    rows.extend(incoming_reset(common))
    from stage_gate_address_filters import stage as stage_filters
    stage_filters(common, output)
    from stage_java_connection_runtime import stage as stage_java_recovery
    stage_java_recovery(common,output/'src')
    pending = {}
    groups = {"Gate":"stargate/AbstractStargateEntity","Iris":"stargate/IrisStargateEntity",
              "Dhd":"dhd/AbstractDHDEntity","Rings":"transporter/AbstractTransporterEntity",
              "Panel":"transporter_controller/TransporterControllerEntity"}
    known = {"recent_feedback","point_of_origin","symbols","times_opened","dhd_connected","no_dhd_connected","autoclose","last_traveler_time",
             "encoded_address","9_chevron_address","add_to_network","is_primary","open_time","energy","network_restrictions",
             "networks","stargate_connected","no_stargate_connected","iris","iris_durability","iris_texture","transporter_id",
             "transporter_controller_connected","no_transporter_controller_connected","transporter_connected","no_transporter_connected"}
    report = {}
    for kind, cls in groups.items():
        java = source(common / ("block_entities/"+cls+".java"))
        body = java.split("List<Component> getStatus()", 1)[1].split("return status;",1)[0]
        listed = []
        for statement in body.split(";"):
            matches = list(re.finditer(r'(?:Component.translatable|ComponentHelper.tickTimer|ComponentHelper.energy)\("([^"]+)"',statement))
            if not matches:
                if "status.add(" in statement:raise ValueError("Unsupported status statement: "+statement)
                continue
            for i,match in enumerate(matches):
                fragment = statement[match.start():matches[i+1].start() if i+1 < len(matches) else None]
                key = match[1]
                field = key.removeprefix("info.sgjourney.")
                if field not in known:
                    pending[kind+"/"+key] = "Java status provider required"
                    continue
                color = re.findall(r'ChatFormatting\.(\w+)',fragment)
                keys.add(key)
                listed.append((field,key,color[-1].lower() if color else ""))
        report[kind]=[k for _,k,_ in listed]
        rows.append(f'const {kind.upper()}:&[Row]=&['+",".join(
            f'Row{{kind:{json.dumps(field)},key:{json.dumps(k)},color:{json.dumps(c)}}}' for field,k,c in listed)+"];")
    if not re.search(r'instanceof SGJourneyEnergy \w+\)\s*player.sendSystemMessage\(ComponentHelper.energy\("[^"]+", \w+.getTrueEnergyStored\(\)\)\);\s*else\s*player.sendSystemMessage\(ComponentHelper.energy\("[^"]+", \w+.getEnergyStored\(\)\)\);', pda):
        raise ValueError("PDA energy signature branches changed")
    label_color = require(pda,r'block.getDescriptionId\(\)\).withStyle\(ChatFormatting\.(\w+)')
    name_color = require(pda,r'target.getName\(\).copy\(\).withStyle\(ChatFormatting\.(\w+)')
    energy = require(pda,r'showEnergySignature\([\s\S]+?ComponentHelper.energy\("([^"]+)"')
    rows += [f'const ITEM:&str="sgjourney:{item}";',f'const BLOCK_COLOR:&str="{label_color.lower()}";',
             f'const ENTITY_COLOR:&str="{name_color.lower()}";',f'const ENERGY_LABEL:&str="{energy}";']
    address = source(common / "sgjourney/Address.java")
    transporter = source(common / "sgjourney/TransporterID.java")
    helper = source(common / "misc/ComponentHelper.java")
    for name, text, pattern in [
        ("ADDRESS_COPY", address, r'HoverEvent.Action.SHOW_TEXT,\s*Component.translatable\("([^"]+)"\)'),
        ("TRANSPORTER_COPY", transporter, r'HoverEvent.Action.SHOW_TEXT,\s*Component.translatable\("([^"]+)"\)'),
        ("TRANSPORTER_COLOR", transporter, r'getChatFormatting\(\)\s*\{\s*return ChatFormatting\.(\w+)'),
        ("COORDINATE_COLOR", helper, r'coordinate\(int x, int y, int z\)[\s\S]+?ChatFormatting\.(\w+)'),
        ("ENERGY_COLOR", helper, r'energy\(String name, long energy\)[\s\S]+?ChatFormatting\.(\w+)'),
    ]:
        value = require(text, pattern).lower()
        rows.append(f'const {name}:&str={json.dumps(value)};')
        if name.endswith("_COPY"):
            keys.add(value)
    for variant, color in re.findall(r'ADDRESS_(\w+)\(\(byte\)\s*\d+,\s*ChatFormatting\.(\w+)\)', address):
        rows.append(f'const COLOR_{variant}:&str={json.dumps(color.lower())};')
    from stage_pda_hosts import bindings, HEADER, FILENAME
    attachment, field, kinds = bindings(common)
    for key, value in (("HOST_ATTACHMENT",attachment),("HOST_FIELD",field),("HOST_HEADER",HEADER),
                       ("HOST_FILE","stargatejourney_dev/"+FILENAME)):
        rows.append(f"const {key}:&str={json.dumps(value)};")
    rows.append("const HOST_KINDS:&[&str]=&"+json.dumps(kinds)+";")
    scan_actions=re.findall(r'if\(canUse(\w+)\(livingEntity\)\)\s*user.sendSystemMessage\(Component.translatable\("([^"]+)"\).withStyle\(ChatFormatting\.(\w+)\)\);',pda)
    if sorted(action for action,_,_ in scan_actions) != ["AncientTech","GoauldTech"]:
        raise ValueError("Review the PDA entity scan branches")
    rows.append("const SCANS:&[(Scan,&str,&str)]=&["+ ",".join(
        f'(Scan::{action},{json.dumps(label)},{json.dumps(color.lower())})' for action,label,color in scan_actions)+"];")
    keys.update(label for _,label,_ in scan_actions)
    genes = source(common / "capabilities/AncientGene.java")
    active = re.findall(r'\w+\("([^"]+)",\s*true\)', genes)
    if not active or "return this.gene.canActivate();" not in genes:
        raise ValueError("ATA gene activation changed")
    scan = re.search(r'if\(canUseAncientTech\(livingEntity\)\)\s*user.sendSystemMessage\(Component.translatable\("([^"]+)"\).withStyle\(ChatFormatting\.(\w+)',pda)
    if not scan:
        raise ValueError("PDA ATA gene scan changed")
    rows.append("const ACTIVE_GENES:&[&str]=&"+json.dumps(active)+";")
    keys.add(scan[1])
    structure = source(common / "block_entities/StructureGenEntity.java")
    step_key = require(structure, r'GENERATION_STEP\s*=\s*"([^"]+)"')
    default = require(structure, r'default\s*->\s*(\w+);')
    if default != "GENERATED":
        raise ValueError("StructureGenEntity changed its default generation state")
    waiting = [int(number) for number, state in re.findall(r'case\s+(-?\d+)\s*->\s*(\w+);',structure)
               if state != "GENERATED"]
    rows.append(f'const GENERATION_STEP:&str={json.dumps(step_key)};')
    rows.append('const WAITING:&[i32]=&'+json.dumps(waiting)+';')
    gen=output/"src/pda_generated.rs"
    gen.parent.mkdir(parents=True,exist_ok=True);gen.write_text("\n".join(rows)+"\n",encoding="utf-8")
    keys.add(energy)
    stage_translations(resources/"assets/sgjourney",output/"assets/sgjourney",keys,all_languages=True)
    return {
        "item": "sgjourney:" + item,
        "statusRows": report,
        "unhandled_status_rows": pending,
        "deferred_runtime": {
            "goauld_host_lifecycle": (
                "PDA reads the original saved flag on registered capability holders, including UUID-matched offline imports. "
                "New host takeover, AI changes and Goauld departure require the original living-entity implementation."
            ),
            "entity_scan_targets": (
                "The original PDA scans LivingEntity targets at Item.interactLivingEntity. Horizon item_interact_mob "
                "runs after a passed ordinary interaction but excludes players and armor stands. Its general "
                "entity_interact hook fires before the target can consume the interaction."
            ),
        },
        "feedback_notes": (
            "Native-only failures have no Java feedback. An endpoint that the host cannot load cannot receive a "
            "termination notice. Incoming resets run once the receiving gate transaction succeeds."
        ),
    }

