"""Import PDA bloodstream readings from original player data and Anvil entity regions."""
import argparse
import gzip
from io import BytesIO
from pathlib import Path
import re
from uuid import UUID
import zlib

import nbtlib
from stage_machine_harvest import method
from stage_mesh import source

COMMON = Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney/common"
FILENAME = "pda-hosts.tsv"
HEADER = "sgjourney-pda-hosts-v1"


def bindings(common=COMMON):
    def capture(pattern, text):
        found=re.search(pattern,text)
        if not found:
            raise ValueError("Review Java Goauld host binding: "+pattern)
        return found[1]
    cap=source(common/"capabilities/GoauldHost.java")
    tech=source(common/"tech/GoauldTech.java")
    mod=source(common.parent/"StargateJourney.java")
    namespace=capture(r'\bMODID\s*=\s*"([^"]+)"',mod)
    attach=capture(r'getData\(AttachmentTypeInit\.(\w+)\)',cap)
    field=capture(r'this.naquadahInBloodstream\s*=\s*goauldHost.getBoolean\((\w+)\)',cap)
    if f"goauldHost.putBoolean({field}, this.naquadahInBloodstream)" not in cap or method(cap,"hasNaquadahInBloodstream")!="returnthis.naquadahInBloodstream;":
        raise ValueError("Review GoauldHost saved bloodstream predicate")
    if method(tech,"canUseGoauldTech")!="GoauldHostcap=user.getCapability(GoauldHost.GOAULD_HOST_CAPABILITY);if(cap!=null)returncap.hasNaquadahInBloodstream();returnfalse;":
        raise ValueError("Review GoauldTech capability requirements")
    name=capture(rf'\b{attach}\s*=\s*ATTACHMENT_TYPES.register\("([^"]+)",\s*\(\) -> AttachmentType.builder\(\(\) -> new CompoundTag\(\)\)\s*\.serialize\(CompoundTag.CODEC',source(common/"init/AttachmentTypeInit.java"))
    registry=source(common/"init/EntityInit.java")
    kinds=[]
    registration=r'event\.registerEntity\(GoauldHost\.GOAULD_HOST_CAPABILITY, (EntityType|EntityInit)\.(\w+)(?:\.get\(\))?, \(entity, context\) -> new GoauldHost\(entity\)\);'
    for owner,key in re.findall(registration,mod):
        kinds.append("minecraft:"+key.lower() if owner=="EntityType" else namespace+":"+capture(rf'\b{key}\s*=\s*ENTITIES.register\("([^"]+)"',registry))
    if not kinds or len(kinds)!=mod.count("event.registerEntity(GoauldHost.GOAULD_HOST_CAPABILITY,"):
        raise ValueError("Unsupported GoauldHost capability target")
    return namespace+":"+name, capture(rf'\b{field}\s*=\s*"([^"]+)"',cap), sorted(kinds)


def entities(path):
    """Yield vanilla entity roots and mounted passengers, including external chunks."""
    m=re.fullmatch(r"r\.(-?\d+)\.(-?\d+)\.mca",path.name)
    if not m:
        raise ValueError(f"Invalid region name: {path}")
    with path.open("rb") as stream:
        offsets=stream.read(4096)
        if len(offsets)!=4096:
            raise ValueError(f"Truncated region header: {path}")
        for index in range(1024):
            start=int.from_bytes(offsets[index*4:index*4+3],"big")
            if not start:
                continue
            stream.seek(start*4096)
            size=int.from_bytes(stream.read(4),"big")
            encoding=stream.read(1)
            if size<1 or not encoding:
                raise ValueError(f"Invalid entity chunk at {path}#{index}")
            compression=encoding[0] & 127
            if encoding[0]&128:
                x,z=int(m[1])*32+index%32,int(m[2])*32+index//32
                payload=path.with_name(f"c.{x}.{z}.mcc").read_bytes()
            else:
                payload=stream.read(size-1)
                if len(payload)!=size-1:
                    raise ValueError(f"Truncated entity chunk at {path}#{index}")
            if compression==1: payload=gzip.decompress(payload)
            elif compression==2: payload=zlib.decompress(payload)
            elif compression!=3: raise ValueError(f"Unsupported Anvil compression {compression} at {path}#{index}")
            chunk=nbtlib.File.parse(BytesIO(payload))
            todo=list(chunk.get("Entities",()))
            while todo:
                entity=todo.pop()
                yield entity
                todo.extend(entity.get("Passengers",()))


def import_readings(world, original):
    attachment, field, kinds=original
    rows={}
    def read(entity, kind, fallback=None):
        if kind not in kinds:
            return
        data=entity.get("neoforge:attachments",{}).get(attachment)
        if data is None and fallback is None and (kind != "minecraft:player" or "UUID" not in entity):
            return
        raw=entity.get("UUID")
        if raw is None and fallback is not None:
            ident=fallback
        elif isinstance(raw,nbtlib.IntArray) and len(raw)==4:
            ident=UUID(bytes=b"".join((int(v)&0xffffffff).to_bytes(4,"big") for v in raw))
        else:
            raise ValueError(f"Missing or invalid UUID for saved {kind}")
        if fallback is not None and ident!=fallback:
            raise ValueError(f"Mismatched player filename and UUID {ident}")
        value=data.get(field,nbtlib.Byte(0)) if data is not None else nbtlib.Byte(0)
        if not isinstance(value,nbtlib.Byte):
            raise ValueError(f"Unexpected saved bloodstream tag on {ident}")
        rows[(kind,ident)]=bool(value)
    for path in sorted((world/"playerdata").glob("*.dat")):
        read(nbtlib.load(path),"minecraft:player",UUID(path.stem))
    # Singleplayer loads its owner's Data.Player in preference to the separate player file.
    level=nbtlib.load(world/"level.dat")
    if "Player" in level["Data"]:
        player=level["Data"]["Player"]
        if "UUID" in player:
            read(player,"minecraft:player")
    roots=[world/"entities",world/"DIM-1/entities",world/"DIM1/entities"]
    roots.extend((world/"dimensions").rglob("entities"))
    for directory in roots:
        for path in sorted(directory.glob("r.*.*.mca")):
            for entity in entities(path):
                read(entity,str(entity.get("id","")))
    return sorted((kind,ident.hex) for (kind,ident),present in rows.items() if present)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java-world",type=Path,required=True)
    parser.add_argument("--world-data",type=Path,required=True,help="Horizon world's mod data root")
    args=parser.parse_args()
    rows=import_readings(args.java_world,bindings())
    output=args.world_data/"stargatejourney_dev"/FILENAME
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("x",encoding="utf8",newline="\n") as stream:
        stream.write(HEADER+"\n"+"".join(f"{kind}\t{ident}\n" for kind,ident in rows))
    print(f"Imported {len(rows)} positive PDA readings into {output}")


if __name__=="__main__":
    main()

