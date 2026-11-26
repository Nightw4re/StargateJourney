"""Read the three registered InterfaceMenu variants and their shared Java screen."""
import re
import shutil
import json
from pathlib import Path
from stage_mesh import source


def stage(java, package):
    screen = source(java / "client/screens/InterfaceScreen.java")
    menu = source(java / "common/menu/InterfaceMenu.java")
    init = source(java / "common/init/MenuInit.java")
    widget = source(java / "client/widgets/InterfaceModeButton.java")
    items = source(java / "common/block_entities/tech/EnergySlotBlockEntity.java")
    def capture(pattern, text):
        m = re.search(pattern, text)
        if not m:
            raise ValueError("Review changed interface screen: " + pattern)
        return m.groups()
    def vector(words):
        return "[" + ",".join(f"{float(n):g}.0" for n in words) + "]"
    root = java.parents[3] / "resources/assets/sgjourney/textures"
    def sprite(path):
        target = package / "assets/sgjourney/textures" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / path, target)
        return json.dumps("sgjourney:" + path[:-4])
    rows = []
    menus = dict(re.findall(r'registerMenuType\(InterfaceMenu\.(\w+)::new,\s*"([^"]+)"\)', init))
    for family, block in re.findall(r'class (\w+) extends InterfaceMenu<[^>]+>.*?BlockInit\.(\w+)\.get\(\)', menu,re.S):
        body = screen.split("class " + family + " extends InterfaceScreen", 1)[1]
        image = capture(r'sgjourneyLocation\("textures/(.*?)"\)',body)[0]
        rows.append(f'("sgjourney:{block.lower()}","sgjourney:{menus.pop(family)}",{sprite(image)})')
    if not rows or menus:
        raise ValueError("InterfaceMenu and InterfaceScreen variants differ")
    field = capture(r'new EditBox\(this.font, this.width / 2 - (\d+), this.height / 2 - (\d+), (\d+), (\d+)',screen)
    size = capture(r'this.imageWidth = (\d+);\s*this.imageHeight = (\d+);',screen)
    slot = capture(r'energyItemHandler, 0, (\d+), (\d+)\)',menu)
    inventory = capture(r'addPlayerInventory\(inventory, (\d+), (\d+)\)',menu)
    mode = capture(r'new InterfaceModeButton\(x \+ (\d+), y \+ (\d+)',screen) + capture(r'super\(WIDGETS_LOCATION, x, y, (\d+), (\d+)',widget)
    gauge = capture(r'renderEnergyVertical\(graphics, texture, x \+ (\d+), y \+ (\d+), (\d+), (\d+), (\d+), (\d+)',screen)
    hint = capture(r'ENERGY_HINT_OFFSET_X = (\d+)',screen) + capture(r'HINT_OFFSET_Y = (\d+)',screen)
    limit = capture(r'editBox.setMaxLength\((\d+)\)',screen)[0]
    locations = re.findall(r'graphics.drawString\([^\n]*?, (\d+), (\d+), 0xffffff',screen)
    if len(locations)!=5 or 'return 1;' not in items or 'getCapability(Capabilities.EnergyStorage.ITEM)' not in items:
        raise ValueError("Review interface status or slot rules")
    modes = source(java/"common/blockstates/InterfaceMode.java")
    ids = re.findall(r'^\s*[A-Z_]+\("([^"]+)", Component.translatable',modes,re.M)
    from stage_assets import stage_translations
    language_keys=set(re.findall(r'"((?:tooltip|info|block)\.sgjourney\.[^"]+)"', screen + modes))
    language_keys.add("tooltip.sgjourney.energy")
    stage_translations(root.parent,package/"assets/sgjourney", language_keys)
    title_adjust=capture(r'this.titleLabelX \+= (\d+)',screen)[0]
    helper = source(java/"common/misc/ComponentHelper.java")
    max_checks = re.findall(r'if\(maxTicks\s*(<=|<)\s*(-?\d+)\)\s*return tickTimer\((?:name,\s*)?ticks,\s*formatting\);', helper)
    if len(max_checks) != 2 or max_checks[0] != max_checks[1]:
        raise ValueError("Review ComponentHelper.tickTimer maximum display for labeled and standalone values")
    operator, threshold = max_checks[0]
    output = [f"fn show_timer_max(maximum:i64)->bool {{ !(maximum {operator} {threshold}) }}",'// Generated from InterfaceScreen, InterfaceMenu, InterfaceMode and MenuInit.',
              'const THEMES:&[(&str,&str,&str)] = &[' + ','.join(rows) + '];',
              'const MODES:&[&str]=&['+','.join(map(json.dumps,ids))+'];',
              'const WIDGET:&str='+sprite(capture(r'sgjourneyLocation\("textures/(.*?)"\)',widget)[0])+';',
              f'const LIMIT:usize={limit};',f'const TITLE_INDENT:f32={title_adjust}.0;','const STATUS:[[f32;2];5]=['+','.join(map(vector,locations))+'];']
    for name, words in [('SIZE',size),('SLOT',slot),('INV',inventory),('FIELD',field),('MODE',mode),('GAUGE',gauge),('HINT',hint)]:
        output.append(f'const {name}:[f32;{len(words)}]={vector(words)};')
    (package / 'src/interface_screen_generated.rs').write_text('\n'.join(output)+'\n',encoding='utf-8')
    return len(rows)
