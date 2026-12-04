"""Trace explicit correction dependencies in a TSV or CSV register."""
import argparse
import heapq
from collections import defaultdict

from common import cli, table


def traverse(register, seeds):
    header, rows = table(register)
    fields = {"id", "kind", "depends_on", "scope", "location"}
    if fields - set(header):
        raise ValueError("missing register columns: " + ", ".join(sorted(fields - set(header))))
    by_id, children, upstream = {}, defaultdict(list), {}
    for index, row in rows:
        key = row["id"]
        if not key or key.split() != [key] or key in by_id:
            raise ValueError("invalid or repeated ID at logical row " + str(index))
        if not all(row[field].strip() for field in ("kind", "scope", "location")):
            raise ValueError("kind, scope and location required at logical row " + str(index))
        by_id[key] = dict(row, row=index)
        parents = row["depends_on"].split()
        if len(set(parents)) != len(parents):
            raise ValueError("repeat dependency for " + key)
        upstream[key] = parents
        for parent in parents:
            children[parent].append(key)
    unknown = (set(children) | set(seeds)) - set(by_id)
    if unknown:
        raise ValueError("unknown reference(s): " + ", ".join(sorted(unknown)))
    pending = {key: len(deps) for key, deps in upstream.items()}
    queue = [key for key, count in pending.items() if not count]
    heapq.heapify(queue)
    order, hits = [], {}
    seed_set = set(seeds)
    while queue:
        key = heapq.heappop(queue)
        order.append(key)
        related = {key} if key in seed_set else set()
        for parent in upstream[key]:
            related.update(hits[parent])
        hits[key] = related
        for child in children[key]:
            pending[child] -= 1
            if not pending[child]:
                heapq.heappush(queue, child)
    if len(order) != len(by_id):
        raise ValueError("dependency cycle prevents ordering: " + ", ".join(
            key for key in sorted(pending) if pending[key]))
    return {"changed": [by_id[key] for key in sorted(seed_set)],
            "affected": [dict(by_id[key], changed_via=sorted(hits[key])) for key in order
                         if hits[key] and key not in seed_set]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("register")
    parser.add_argument("--changed", action="append", required=True)
    args = parser.parse_args()
    return traverse(args.register, args.changed), 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
