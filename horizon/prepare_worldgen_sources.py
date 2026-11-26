"""Fetch the two original worldgen data archives once, without Gradle or a game launch."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

LOCK = Path(__file__).with_name("worldgen-source-lock.json")


def versions(project):
    properties = (project / "gradle.properties").read_text(encoding="utf-8-sig")
    found = dict(re.findall(r"^(minecraft_version|neo_version)=([^\r\n]+)", properties, re.M))
    return found["minecraft_version"], found["neo_version"]


def filenames(mc, neo):
    return f"minecraft_{mc}_client.jar", f"neoforge-{neo}-universal.jar"


def discover(project, cache, mc, neo):
    local = project/"horizon/target/source-archives"
    client, universal = filenames(mc, neo)
    cached_mc = cache/"neoformruntime/artifacts"/client
    cached_neo = cache/"modules-2/files-2.1/net.neoforged/neoforge"/neo
    return (local/client if (local/client).is_file() else cached_mc,
            local/universal if (local/universal).is_file() else next(iter(sorted(cached_neo.glob("*/"+universal))),local/universal))


def prepare(project, fetch=urlopen, lock=None):
    mc, neo = versions(project)
    entries = json.loads(LOCK.read_bytes()) if lock is None else lock
    names = filenames(mc, neo)
    missing = [name for name in names if name not in entries]
    if missing:
        raise ValueError("Worldgen source lock needs the new release checksum, or provide the exact source JAR via SGJ_MINECRAFT_JAR/SGJ_NEOFORGE_JAR: "+", ".join(missing))
    dest = project/"horizon/target/source-archives"
    dest.mkdir(exist_ok=True, parents=True)
    for name in names:
        pin = entries[name]
        path = dest/name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == pin["sha256"]:
            continue
        temp = None
        try:
            with NamedTemporaryFile(dir=dest,delete=False) as out:
                temp = Path(out.name)
                with fetch(pin["url"],timeout=60) as upstream:
                    shutil.copyfileobj(upstream,out)
            if hashlib.sha256(temp.read_bytes()).hexdigest() != pin["sha256"]:
                raise ValueError(f"Checksum mismatch for {name}")
            os.replace(temp,path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return [dest/name for name in names]


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    for path in prepare(Path(__file__).resolve().parents[1]):
        print(path)
