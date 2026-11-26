"""Extract the original command tree and its mutation of the registered ATA capability."""
import json
import re
from stage_machine_harvest import method


def commands(code, registry, genes):
    namespace = re.search(r'\bMODID\s*=\s*"([^"]+)"', registry)[1]
    strings = dict(re.findall(r'\bString\s+(\w+)\s*=\s*"([^"]+)";', code))
    compact = re.sub(r'\s+', '', code)
    entries = []
    for tree in re.findall(r'dispatcher\.register\(([^;]+)\);', compact):
        if "EntityArgument.entity()" not in tree:
            continue
        handler = re.search(r'CommandInit::(\w+)',tree)
        if not handler:
            continue
        run = method(re.sub(r'\s+throws\s+CommandSyntaxException\s*\{', '{', code), handler[1])
        if "AncientGene.ANCIENT_GENE_CAPABILITY" not in run:
            continue
        match = re.fullmatch(r'Entityentity=EntityArgument\.getEntity\(context,"([^"]+)"\);AncientGenecap=entity\.getCapability\(AncientGene\.ANCIENT_GENE_CAPABILITY\);if\(cap!=null\)cap\.setGene\(AncientGene\.ATAGene\.(\w+)\);returnCommand\.SINGLE_SUCCESS;',run)
        path = re.findall(r'Commands\.literal\((".*?"|[\w.]+)\)',tree)
        arg = re.search(r'Commands\.argument\("([^"]+)",EntityArgument\.entity\(\)\)',tree)
        permission = re.search(r'\.requires\((\w+)->\1\.hasPermission\((\d+)\)\)',tree)
        if not match or not arg or match[1]!=arg[1] or not permission or len(path)<3 or path[0]!="StargateJourney.MODID":
            raise ValueError("Review changed ATA command "+handler[1])
        if tree.index('Commands.argument') not in range(tree.index('Commands.literal('+path[1]+')'),tree.index('Commands.literal('+path[2]+')')):
            raise ValueError("Review moved ATA argument "+handler[1])
        literals=[namespace]+[json.loads(p) if p.startswith('"') else strings[p] for p in path[1:]]
        usage=" ".join([*literals[:2],f"<{arg[1]}:entity>",*literals[2:]])
        entries.append((usage,literals,arg[1],int(permission[2]),genes[match[2]],handler[1]))
    expected=set(re.findall(r'private\s+static\s+int\s+(\w+)\s*\([^)]*\)[^{]*\{\s*Entity\s+entity\s*=\s*EntityArgument\.getEntity[^;]+;\s*AncientGene\s+cap',code))
    if not entries or len(entries)!=len(expected):
        raise ValueError("ATA command registration/handler count changed")
    return entries


def rust(entries):
    return '\n'.join(['const GENE_COMMANDS:&[(&str,&[&str],&str,u8,&str)]=&[',*[
        f'({json.dumps(usage)},&{json.dumps(path)},{json.dumps(arg)},{level},{json.dumps(gene)}),'
        for usage,path,arg,level,gene,_ in entries],'];'])
