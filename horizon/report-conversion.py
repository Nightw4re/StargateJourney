"""Record the inputs and known gaps of a Horizon conversion for comparison after rebase."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from conversion_inventory import java_inventory, resource_inventory


ROOT = Path(__file__).resolve().parent.parent
SHARED_JAVA = ROOT / "src/main/java/net/povstalec/sgjourney/common/sgjourney"
SCHEMA = 1


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(root, relative_to=ROOT):
    return {
        path.relative_to(relative_to).as_posix(): fingerprint(path)
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def converter_sources(root):
    horizon = root / "horizon"
    files = [path for pattern in ("stage*.py", "stage*.ps1", "run-dev.ps1",
                                   "report-conversion.py", "conversion_inventory.py", "upstream-base.json",
                                   "crates/*/build.rs")
             for path in horizon.glob(pattern) if path.is_file()]
    return {path.relative_to(root).as_posix(): fingerprint(path) for path in sorted(files)}


def generated_modules(path):
    modules = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        source, output = line.split("\t")
        source_path = SHARED_JAVA / source
        output_path = path.parent / output
        if not source_path.is_file() or not output_path.is_file():
            raise ValueError(f"Missing Java input or generated Rust module: {source} -> {output}")
        modules[source_path.relative_to(ROOT).as_posix()] = {"module": output, "sha256": fingerprint(output_path)}
    if not modules:
        raise ValueError("Cargo reported no generated Rust sources")
    return modules


def changes(before, after):
    return {
        "added": sorted(after.keys() - before.keys()),
        "removed": sorted(before.keys() - after.keys()),
        "changed": sorted(key for key in before.keys() & after.keys() if before[key] != after[key]),
    }


def registrations(inventory):
    return {
        f"{source}#{entry['constant']}": {key: value for key, value in entry.items() if key != "line"}
        for source, entries in inventory["literal_registrations"].items()
        for entry in entries
    }


def known_gaps(report, prefix=""):
    gaps = {}
    for category, values in report.items():
        path = f"{prefix}{category}/"
        if category.startswith(("skipped_", "deferred_", "fallback_", "unhandled_")) or category.endswith("_gaps"):
            if isinstance(values, dict):
                gaps.update({f"{path}{key}": value for key, value in values.items()})
            elif isinstance(values, list):
                gaps.update({f"{path}{key}": True for key in values})
            elif isinstance(values, str) and values:
                gaps[f"{prefix}{category}"] = values
        elif isinstance(values, dict):
            gaps.update(known_gaps(values, path))
    return gaps


def registry_coverage(report, root):
    """Reconcile the initial data census with exact successful generator inputs."""
    def converted_paths(section):
        yield from section.get("converted_registry_sources", ())
        for value in section.values():
            if isinstance(value, dict):
                yield from converted_paths(value)

    source = root / "src/main/resources/data"
    registry = source / "sgjourney/sgjourney"
    if not registry.is_dir() or "deferred_data" not in report:
        return None
    original = {path.relative_to(source).as_posix() for path in registry.rglob("*") if path.is_file()}
    converted = original & set(converted_paths(report))
    remaining = original - converted
    if remaining:
        report["deferred_data"]["sgjourney"] = len(remaining)
    else:
        report["deferred_data"].pop("sgjourney", None)
    return {"converted": sorted(converted), "unconverted": sorted(remaining)}


def new_gap_details(before, after):
    def added_details(path, old, new):
        if isinstance(old, dict) and isinstance(new, dict):
            for key in sorted(new.keys() - old.keys()):
                yield f"{path}/{key}: {new[key]}"
            for key in sorted(old.keys() & new.keys()):
                yield from added_details(f"{path}/{key}", old[key], new[key])
        elif isinstance(old, list) and isinstance(new, list):
            yield from (f"{path}: {item}" for item in new if item not in old)
        elif path.startswith("deferred_data/") and type(old) is int and type(new) is int and new > old:
            yield f"{path}: {old} -> {new}"

    return [detail for key in sorted(before.keys() & after.keys())
            for detail in added_details(key, before[key], after[key])]

def build_identity(root, stage):
    cargo_path, mod_path = (stage / name for name in ("Cargo.toml", "horizon-mod.toml"))
    base_path = root / "horizon/upstream-base.json"
    if not all(path.is_file() for path in (cargo_path, mod_path, base_path)):
        return None
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib

    with cargo_path.open("rb") as cargo_file, mod_path.open("rb") as mod_file:
        cargo = tomllib.load(cargo_file)["package"]
        mod = tomllib.load(mod_file)
    base = json.loads(base_path.read_text(encoding="utf-8"))
    version = mod["version"]
    if cargo["version"] != version or not version.startswith(base["release"] + "-horizon."):
        raise ValueError("Cargo and Horizon versions must match the recorded upstream release")
    revision = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], text=True,
                              capture_output=True, check=False)
    compiler = Path(os.environ["SGJ_JAVA2RUST"]) if os.environ.get("SGJ_JAVA2RUST") else None
    return {
        "release": version,
        "upstream_release": base["release"],
        "upstream_commit": base["commit"],
        "fork_commit": revision.stdout.strip() if revision.returncode == 0 else None,
        "native_target": mod["native"],
        "java2rust_revision": base["java2rust"],
        "java2rust_binary_sha256": fingerprint(compiler) if compiler and compiler.is_file() else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--generated-sources", type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--fail-on-new-gaps", action="store_true")
    args = parser.parse_args()
    if args.fail_on_new_gaps and args.compare is None:
        parser.error("--fail-on-new-gaps requires --compare")

    report = json.loads(args.report.read_text(encoding="utf-8"))
    original_registries = registry_coverage(report, ROOT)
    staged = {**inventory(args.stage / "assets", args.stage), **inventory(args.stage / "data", args.stage)}
    worldgen = "assets/sgjourney/datapacks/worldgen/"
    resource_paths = staged.keys() | {
        name[len(worldgen):] for name in staged if name.startswith(worldgen + "data/")
    }
    build_files = inventory(args.stage / "src", args.stage)
    for name in ("Cargo.toml", "horizon-mod.toml", "LICENSE.txt"):
        path = args.stage / name
        if path.is_file():
            build_files[name] = fingerprint(path)
    snapshot = {
        "schema": SCHEMA,
        "source_files": inventory(ROOT / "src/main", ROOT),
        "converter_sources": converter_sources(ROOT),
        "native_adapter_sources": inventory(ROOT / "horizon/native-dev/src", ROOT),
        "java2rust_modules": generated_modules(args.generated_sources) if args.generated_sources else None,
        "staged_pack_files": staged,
        "staged_build_files": build_files,
        "build_identity": build_identity(ROOT, args.stage),
        "generated_stage_rust": {
            path.relative_to(args.stage).as_posix(): fingerprint(path)
            for path in sorted((args.stage / "src").glob("*_generated.rs"))
        },
        "reported_gaps": known_gaps(report),
    }
    # A staged definition is evidence for a registry entry, not for gameplay parity.
    snapshot["java_inventory"] = java_inventory(ROOT, staged)
    gap_counts = {"current": len(snapshot["reported_gaps"])}
    if args.compare:
        previous = json.loads(args.compare.read_text(encoding="utf-8"))
        if previous.get("schema") != SCHEMA:
            raise ValueError("The comparison snapshot uses a different coverage schema")
        snapshot["comparison"] = {
            category: changes(previous[category], snapshot[category])
            for category in snapshot if category not in {"schema", "java_inventory"}
            if previous.get(category) is not None and snapshot[category] is not None
        }
        if previous.get("java_inventory") is not None:
            snapshot["comparison"]["java_registrations"] = changes(
                registrations(previous["java_inventory"]), registrations(snapshot["java_inventory"])
            )
        snapshot["new_gap_details"] = new_gap_details(previous["reported_gaps"], snapshot["reported_gaps"])
        delta = snapshot["comparison"]["reported_gaps"]
        gap_counts.update(
            compared_with=args.compare.name,
            baseline=len(previous["reported_gaps"]),
            shared_keys=gap_counts["current"] - len(delta["added"]),
            added_keys=len(delta["added"]),
            absent_baseline_keys=len(delta["removed"]),
            changed_shared_keys=len(delta["changed"]),
        )
    snapshot["reported_gap_counts"] = gap_counts
    snapshot["resource_inventory"] = resource_inventory(ROOT, resource_paths)
    if original_registries is not None:
        snapshot["java_registry_sources"] = original_registries
    args.output.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Conversion coverage: {len(snapshot['source_files'])} source files tracked, "
          f"{len(snapshot['reported_gaps'])} known conversion gaps. Report: {args.output}")
    for category, delta in snapshot.get("comparison", {}).items():
        counts = ", ".join(f"{len(paths)} {kind}" for kind, paths in delta.items())
        print(f"  {category}: {counts}")
    if args.fail_on_new_gaps:
        new_gaps = snapshot["comparison"]["reported_gaps"]["added"] + snapshot["new_gap_details"]
        if new_gaps:
            for key in new_gaps:
                print(f"  New conversion gap: {key}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
