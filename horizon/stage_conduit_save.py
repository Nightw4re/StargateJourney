"""Export the original ConduitNetworks saved diagnostics for Horizon's debugInfo."""

import argparse
import re
from pathlib import Path

import nbtlib

from stage_machine_harvest import method
from stage_mesh import source


JAVA = Path(__file__).resolve().parents[1] / "src/main/java/net/povstalec/sgjourney/common"
HEADER = "java-conduit-snapshot-v1"


def migrate(saved, java=JAVA):
    java_networks = source(java / "data/ConduitNetworks.java")
    key = re.search(r'\bString\s+CABLES\s*=\s*"([^"]+)";', java_networks)
    if not key:
        raise ValueError("Review the original conduit map key")
    for name, fragments in (
        ("serialize", ("tag.put(CABLES,cables);",)),
        ("serializeCables", ("if(!cableNetwork.outputs.isEmpty())",
                             "cables.put(id.toString(),cableNetwork.serializeNBT(provider));")),
        ("deserializeCables", ("blockEntityList.getCompound(CABLES)", "Integer.parseInt(idString)",
                               "cableNetwork.deserializeNBT(provider,cables.getCompound(idString));")),
        ("serializeNBT", ("tag.putIntArray(String.valueOf(i),newint[]{pos.getX(),pos.getY(),pos.getZ()});",)),
        ("deserializeNBT", ("tag.getIntArray(key)", "outputs.add(newBlockPos(xyz[0],xyz[1],xyz[2]));")),
    ):
        implementation = method(java_networks, name)
        if any(fragment not in implementation for fragment in fragments):
            raise ValueError(f"Review the original conduit serialization in {name}")

    data = saved.get("data")
    cables = data.get(key[1]) if isinstance(data, nbtlib.Compound) else None
    if not isinstance(cables, nbtlib.Compound):
        raise ValueError("Expected the original ID-keyed conduit map")
    networks = {}
    for name, positions in cables.items():
        if not re.fullmatch(r"-?[0-9]{1,10}", name):
            raise ValueError(f"Invalid signed Java network ID {name!r}")
        network = int(name)
        if not -(1 << 31) <= network < (1 << 31) or network in networks:
            raise ValueError(f"Out-of-range or duplicate Java network ID {name!r}")
        if not isinstance(positions, nbtlib.Compound):
            raise ValueError(f"Invalid Java output table for network {name}")
        outputs = set()
        for position in positions.values():
            if not isinstance(position, nbtlib.IntArray) or len(position) != 3:
                raise ValueError(f"Invalid Java output coordinates for network {name}")
            outputs.add(tuple(map(int, position)))
        networks[network] = outputs
    lines = [HEADER]
    for network, outputs in sorted(networks.items()):
        # A written Java save omits output-free networks. Its loader also
        # accepts empty compounds, so preserve them if found in imported data.
        lines.append("\t".join((str(network), *(f"{x},{y},{z}" for x, y, z in sorted(outputs)))))
    return "\n".join(lines) + "\n", len(networks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Java sgjourney-conduits.dat")
    parser.add_argument("output", type=Path, help="new Horizon java-conduits.tsv")
    args = parser.parse_args()
    rows, count = migrate(nbtlib.load(args.input))
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        output.write(rows)
    print(f"Conduits: exported {count} saved Java networks for diagnostics.")


if __name__ == "__main__":
    main()
