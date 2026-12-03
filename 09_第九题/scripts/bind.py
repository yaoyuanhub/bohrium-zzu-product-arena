"""Compile a working draft with source marks into clean prose and exact, reusable evidence."""
import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from io import StringIO
from pathlib import Path

sys.dont_write_bytecode = True
from evidence import decode, records, require

MARK = re.compile(r"\{\{#\}\}|\{\{@([^{}\n]*)\}\}")
KEY = re.compile(r"[\w.-]+")
RANGE = re.compile(r"L([1-9]\d*)-L([1-9]\d*)")


def source_catalog(root, table):
    by_file = defaultdict(list)
    ids = set()
    for i, fields in enumerate(csv.reader(StringIO(decode(table)), delimiter="\t"), 1):
        if not fields or fields[0].startswith("#"):
            continue
        require(len(fields) == 3, f"index row {i} needs id, file, location")
        key, filename, loc = fields
        require(KEY.fullmatch(key) and key not in ids, f"invalid or repeated id {key!r}")
        path = (root / filename).resolve()
        require(not Path(filename).is_absolute() and root in path.parents, f"invalid source path {filename}")
        by_file[path].append((key, filename, loc))
        ids.add(key)
    out = {}
    for path, rows in by_file.items():
        requests = {}
        targets = set()
        for key, filename, loc in rows:
            match = RANGE.fullmatch(loc)
            if match:
                start, end = map(int, match.groups())
                require(0 <= end - start <= 49, f"{key}: use a focused excerpt of 1 to 50 lines")
                parts = [f"L{n}" for n in range(start, end + 1)]
            else:
                parts = [loc]
            requests[key] = parts
            targets.update(parts)
        found = {}
        for loc, value in records(path):
            if loc in targets:
                found[loc] = value
                if len(found) == len(targets):
                    break
        require(targets <= set(found), f"{path.name}: missing locations {sorted(targets - set(found))}")
        for key, filename, loc in rows:
            snippet = "\n".join(found[part] for part in requests[key])
            require(snippet.strip(), f"empty source excerpt {key}")
            out[key] = {"file": filename, "at": loc, "quote": snippet}
    return out


def compile_draft(draft, sources):
    pieces, claims = [], []
    prev = offset = 0
    begin = None
    used = set()
    for m in MARK.finditer(draft):
        part = draft[prev:m.start()]
        require("{{@" not in part and "{{#" not in part, "broken source marker")
        pieces.append(part)
        offset += len(part)
        if m.group(1) is None:
            require(begin is None, "nested source marker")
            begin = offset
        else:
            require(begin is not None and part.strip(), "empty claim or missing opening marker")
            refs = [v.strip() for v in m.group(1).split(",")]
            require(len(set(refs)) == len(refs), "duplicate source on claim")
            require(all(k in sources for k in refs), f"unknown source in {refs}")
            used.update(refs)
            claims.append({"text": part, "start": begin, "end": offset, "source_ids": refs})
            begin = None
        prev = m.end()
    tail = draft[prev:]
    require(begin is None and "{{@" not in tail and "{{#" not in tail, "unclosed source marker")
    require(claims, "no located claims")
    pieces.append(tail)
    article = "".join(pieces)
    return {"article": article, "claims": claims,
            "sources": {k: v for k, v in sources.items() if k in used},
            "unused_ids": sorted(set(sources) - used)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "source_index", "draft"):
        p.add_argument(key, type=Path)
    args = p.parse_args()
    try:
        sources = source_catalog(args.root.resolve(), args.source_index)
        result = compile_draft(decode(args.draft), sources)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, csv.Error) as exc:
        print(f"bind: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
