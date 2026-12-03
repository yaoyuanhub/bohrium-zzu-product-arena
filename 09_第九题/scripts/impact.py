"""List the recorded consequences of a scoped correction without editing the manuscript."""
import argparse
import csv
import json
import sys
from collections import defaultdict, deque
from pathlib import Path


def read_register(path):
    columns = ["id", "kind", "depends_on", "scope", "location"]
    kinds = {"source", "fact", "claim", "gap"}
    entries = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != columns:
            raise ValueError("expected tab-separated columns: " + ", ".join(columns))
        for row in reader:
            if None in row or None in row.values():
                raise ValueError("wrong column count at line %d" % reader.line_num)
            key, kind, parents, scope, location = (row[col].strip() for col in columns)
            if not key or any(c.isspace() for c in key) or key in entries:
                raise ValueError("empty, repeated, or spaced id at line %d" % reader.line_num)
            if kind not in kinds or not scope or not location:
                raise ValueError("missing scope, location or valid kind at " + key)
            dependencies = parents.split()
            if len(set(dependencies)) != len(dependencies):
                raise ValueError("repeated dependency at " + key)
            entries[key] = dict(id=key, kind=kind, depends_on=dependencies, scope=scope,
                                location=location)
    return entries


def affected(entries, changed):
    children = defaultdict(list)
    remaining = {}
    for key, row in entries.items():
        for parent in row["depends_on"]:
            if parent not in entries:
                raise ValueError("unknown dependency %s at %s" % (parent, key))
            children[parent].append(key)
        remaining[key] = len(row["depends_on"])
    missing = sorted(changed - entries.keys())
    if missing:
        raise ValueError("unknown changed id(s): " + ", ".join(missing))
    ready = deque(key for key in entries if not remaining[key])
    reached = set(changed)
    review = []
    visited = 0
    while ready:
        key = ready.popleft()
        visited += 1
        if key in reached:
            row = entries[key]
            via = [parent for parent in row["depends_on"] if parent in reached]
            review.append(dict(id=key, kind=row["kind"], scope=row["scope"],
                               location=row["location"], explicitly_changed=key in changed, via=via))
        for child in children[key]:
            if key in reached:
                reached.add(child)
            remaining[child] -= 1
            if not remaining[child]:
                ready.append(child)
    if visited != len(entries):
        raise ValueError("dependency cycle; check: " + ", ".join(k for k in entries if remaining[k]))
    return review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("register", type=Path)
    parser.add_argument("--changed", action="append", required=True, help="scoped record id; repeatable")
    args = parser.parse_args()
    try:
        review = affected(read_register(args.register), set(args.changed))
    except (OSError, ValueError, csv.Error) as exc:
        print("impact: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"review": review}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
