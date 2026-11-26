"""Compile the original Ancient Gene Detector's state, range and comparator table."""
import json
import re

from stage_mesh import source


def capture(text, pattern):
    match = re.search(pattern, text, re.S)
    if not match:
        raise ValueError(f"Unsupported Ancient Gene Detector source: {pattern}")
    return match.group(1)


def stage(resources, output):
    java = resources.parent / "java/net/povstalec/sgjourney/common"
    block = source(java / "blocks/ATAGeneDetectorBlock.java")
    registry = source(java / "init/BlockInit.java")
    name = capture(registry, r'registerBlock\("([^"]+)",\s*\(\)\s*->\s*new ATAGeneDetectorBlock')
    prop = capture(block, r'IntegerProperty.create\("([^"]+)"')
    numbers = {name:int(value) for name,value in re.findall(r'private static final int (\w+) = (\d+);', block)}
    method = capture(block, r'getAnalogOutputSignal\([^)]*\)\s*\{(.*?)@Override')
    cases = {int(i):numbers[key] for i,key in re.findall(r'case (\d+):\s*return (\w+);', method)}
    default = numbers[capture(method, r'default:\s*return (\w+);')]
    initial = int(capture(block,r'registerDefaultState\([^;]+?setValue\(MEASURED_GENE, (\d+)\)'))
    radius = int(capture(block,r'detectATAGene\(state, level, pos, \(double\) signalStrength \* (\d+)\)'))
    if "GeneDetectorRules.nextStrength(signalStrength, newSignalStrength)" not in block:
        raise ValueError("Changed detector signal latch")
    if "GeneDetectorRules.shouldScan(level.hasNeighborSignal(pos), signalStrength, newSignalStrength)" not in block:
        raise ValueError("Changed detector trigger condition")
    updates = set(re.findall(r'level.setBlock\(pos, state.setValue\(MEASURED_GENE, \w+\), (\d+)\)',block))
    if updates != {"3"}:
        raise ValueError("Changed detector update flags")
    states = json.loads((resources / f"assets/sgjourney/blockstates/{name}.json").read_text(encoding="utf-8"))["variants"]
    variants = sorted(int(key.split("=")[1]) for key in states if key.startswith(prop+"="))
    if set(variants) != set(cases) | {initial}:
        raise ValueError("Detector's state model and comparator differ")
    target = output / "src/gene_detector_generated.rs"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f'const BLOCK:&str="sgjourney:{name}";\nconst PROPERTY:&str="{prop}";\n'
        f'const RANGE:f64={radius}.0;\nconst DURATION:i32={numbers["TICKS_ACTIVE"]};\n'
        f'const IDLE:i32={initial};\nconst FLAGS:i32={updates.pop()};\n'
        'fn signal(value:i32)->i32 {match value{'+
        ''.join(f'{i}=>{v},' for i,v in sorted(cases.items()))+f'_=>{default}'+'}}\n',
        encoding="utf-8")
    return {"block":"sgjourney:"+name,"states":variants,"analogueOutput":{str(i):cases.get(i,default) for i in variants},
            "pulseTicks":numbers["TICKS_ACTIVE"],"radiusPerSignal":radius,
            "timing":"Redstone queries use entity positions at the end of the notification tick."}

