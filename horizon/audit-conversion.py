"""Reconcile each original conversion gap with explicit review evidence."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re


STATUSES = {"ported", "blocked", "partial", "open", "unverified"}
ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*([a-z]+)\s*\|\s*(\S.*?)\s*\|\s*$")


def load_snapshot(path):
    content = path.read_bytes()
    return json.loads(content.decode("utf-8-sig")), hashlib.sha256(content).hexdigest()


def reconcile(baseline_path, current_path, evidence_paths):
    baseline, baseline_hash = load_snapshot(baseline_path)
    current, current_hash = load_snapshot(current_path)
    original = set(baseline["reported_gaps"])
    now = set(current["reported_gaps"])
    reviews = {}
    for path in evidence_paths:
        for line, text in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            match = ROW.fullmatch(text)
            if not match:
                continue
            key, status, evidence = match.groups()
            if key not in original or status not in STATUSES:
                raise ValueError(f"{path}:{line}: unknown original key or status: {key} ({status})")
            if key in reviews:
                raise ValueError(f"{path}:{line}: duplicate review of {key}")
            reviews[key] = {"status": status, "evidence": evidence, "source": f"{path.name}:{line}"}
    entries = {
        key: {"same_key_in_current_report": key in now, **reviews.get(key, {"status": "unreviewed"})}
        for key in sorted(original)
    }
    return {
        "baseline_sha256": baseline_hash,
        "current_coverage_sha256": current_hash,
        "release": (current.get("build_identity") or {}).get("release"),
        "original_key_count": len(original),
        "review_counts": dict(sorted(Counter(row["status"] for row in entries.values()).items())),
        "original_entries": entries,
        "new_current_keys": sorted(now - original),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--coverage", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("evidence", type=Path, nargs="+")
    args = parser.parse_args()
    audit = reconcile(args.baseline, args.coverage, args.evidence)
    args.output.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Original keys: {audit['original_key_count']}. Review counts: {audit['review_counts']}")


if __name__ == "__main__":
    main()
