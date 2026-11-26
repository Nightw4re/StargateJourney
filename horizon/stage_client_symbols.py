"""Resolve the two ClientSymbols branches from the original client registry and config."""
import json
import re
from stage_mesh import source


def option(java):
    client=source(java/"client/resourcepack/symbols/ClientSymbols.java")
    binding=re.search(r"boolean useSymbolSet\(\)\s*\{\s*return !ClientStargateConfig\.(\w+)\.get\(\) && this\.symbolSet != null;",client)
    if not binding or "if(useSymbolSet())" not in client:
        raise ValueError("Unknown ClientSymbols set/unique texture dispatch")
    return binding[1]


def shared_record(assets,record):
    ref=record.get("symbol_set")
    if not ref:
        return None
    ns,name=ref.split(":")
    return json.loads((assets/ns/"sgjourney/symbol_set"/(name+".json")).read_text(encoding="utf-8"))
