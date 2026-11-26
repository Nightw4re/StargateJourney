"""Index Java registrations and resource families alongside the Horizon artifacts."""

import re
from collections import defaultdict


JAVA_TOKENS = re.compile(r'/\*.*?\*/|//[^\r\n]*|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)
DECLARATION = re.compile(
    r"\bstatic\s+final\s+[^=;{}]+?\s+([A-Z][A-Z0-9_]*)\s*=\s*([^;]*);",
    re.S,
)
REGISTRATION = re.compile(
    r'\b(?:\w+\.)?(register\w*|createKey|\w+Location)\s*\(\s*"([a-z0-9_:/.-]+)"',
)
IMPLEMENTATION = re.compile(r"\bnew\s+([A-Z][\w.]*)\s*\(|\b([A-Z]\w*)::new")
NATIVE_DEFINITIONS = {
    "BlockInit": "block",
    "ItemInit": "item",
    "EntityInit": "entity_type",
    "BlockEntityInit": "block_entity",
    "FluidInit": "fluid",
}


def without_comments(source):
    return JAVA_TOKENS.sub(
        lambda match: re.sub(r"[^\r\n]", " ", match[0]) if match[0].startswith("/") else match[0],
        source,
    )


def java_inventory(root, staged):
    packages = defaultdict(list)
    registrars = {}
    for source in sorted((root / "src/main/java").rglob("*.java")):
        path = source.relative_to(root).as_posix()
        module = path.partition("/sgjourney/")[2]
        package, _, _ = module.rpartition("/")
        packages[package or "(root)"].append(path)
        if not package.endswith("/init"):
            continue
        entries = []
        code = without_comments(source.read_text(encoding="utf-8-sig"))
        for match in DECLARATION.finditer(code):
            constant, initializer = match.groups()
            registration = REGISTRATION.search(initializer)
            if not registration:
                continue
            factory, name = registration.groups()
            implementations = sorted({a or b for a, b in IMPLEMENTATION.findall(initializer)})
            entry = {
                "constant": constant,
                "id": name,
                "factory": factory,
                "line": code.count("\n", 0, match.start()) + 1,
                "java_implementations": implementations,
            }
            kind = NATIVE_DEFINITIONS.get(source.stem)
            if kind:
                namespace, separator, name = name.partition(":")
                if not separator:
                    namespace, name = "sgjourney", namespace
                definition = f"data/{namespace}/horizon/{kind}/{name}.json"
                entry["staged_definition"] = definition if definition in staged else None
            entries.append(entry)
        registrars[path] = entries
    return {"packages": dict(packages), "literal_registrations": registrars}


def resource_inventory(root, staged):
    families = defaultdict(lambda: {"source_files": 0, "matching_staged_paths": 0})
    resources = root / "src/main/resources"
    for resource in sorted(resources.rglob("*")):
        if not resource.is_file():
            continue
        path = resource.relative_to(resources)
        tree, *rest = path.parts
        namespace, *parts = rest or ("",)
        if tree in {"assets", "data"} and parts:
            depth = 2 if parts[0] in {"tags", "worldgen", "horizon"} and len(parts) > 2 else 1
            family = "/".join((tree, namespace, *parts[:depth]))
        else:
            family = tree
        families[family]["source_files"] += 1
        families[family]["matching_staged_paths"] += path.as_posix() in staged
    return dict(families)
