"""Compute equally weighted, matched-unit contrasts from an explicit wide or long table."""
import argparse
import csv
import json
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse_filters(items):
    pairs = [item.partition("=") for item in items]
    require(all(k and eq for k, eq, v in pairs), "use --where column=value")
    require(len({k for k, eq, v in pairs}) == len(pairs), "repeated filter column")
    return {k: v for k, eq, v in pairs}


def measure(text):
    if text.strip().casefold() in {"", "na", "n/a", "nan", "null"}:
        return None
    value = Decimal(text.strip())
    require(value.is_finite(), f"nonfinite measurement {text!r}")
    return value


def mean(values):
    return sum(values) / Decimal(len(values))


def paired(args):
    filters = parse_filters(args.where)
    require(bool(args.group) == bool(args.value), "long layout needs both --group and --value")
    require(args.left != args.right, "left and right must differ")
    columns = set(args.id) | set(filters)
    if args.group:
        columns.update([args.group, args.value])
    else:
        columns.update([args.left, args.right])
    units = defaultdict(lambda: [[], []])
    filtered = outside = total = 0
    with args.table.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t" if args.table.suffix.lower() == ".tsv" else ",")
        headers = reader.fieldnames or []
        require(len(headers) == len(set(headers)), "duplicate column header")
        require(columns <= set(headers), f"missing columns: {sorted(columns - set(headers))}")
        for row_no, row in enumerate(reader, 2):
            total += 1
            require(None not in row and None not in row.values(), f"malformed row R{row_no}")
            if any(row[k] != v for k, v in filters.items()):
                filtered += 1
                continue
            if args.group and row[args.group] not in (args.left, args.right):
                outside += 1
                continue
            key = tuple(row[k] for k in args.id)
            require(all(v.strip() for v in key), f"empty unit identifier in R{row_no}")
            entries = units[key]
            sides = [(int(row[args.group] == args.right), args.value)] if args.group else enumerate([args.left, args.right])
            for side, col in sides:
                try:
                    value = measure(row[col])
                except (ValueError, InvalidOperation) as exc:
                    raise ValueError(f"R{row_no}, column {col}: {exc}") from exc
                entries[side].append((row_no, value))

    used, omitted, lefts, rights, diffs = [], [], [], [], []
    for key, sides in units.items():
        unit = dict(zip(args.id, key))
        addresses = [[r for r, v in obs] for obs in sides]
        if args.repeats == "error" and any(len(obs) > 1 for obs in sides):
            raise ValueError(f"repeated unit/group {unit} at {addresses}; check key or repeat policy")
        if any(not obs or any(v is None for r, v in obs) for obs in sides):
            omitted.append({"id": unit, "source_rows": addresses, "reason": "missing side or value"})
            continue
        a, b = [mean([v for r, v in obs]) for obs in sides]
        diff = b - a
        lefts.append(a)
        rights.append(b)
        diffs.append(diff)
        used.append({"id": unit, "source_rows": addresses, "left": str(a), "right": str(b),
                     "right_minus_left": str(diff), "absolute_difference": str(abs(diff))})
    summary = None
    if used:
        a, b = mean(lefts), mean(rights)
        summary = {"left_mean": str(a), "right_mean": str(b), "mean_signed_difference": str(mean(diffs)),
                   "mean_absolute_difference": str(mean([abs(v) for v in diffs])),
                   "relative_change_of_means_pct": None if a == 0 else str((b-a) / a * 100)}
    return {"table": args.table.name, "id_columns": args.id, "left": args.left, "right": args.right,
            "filters": filters, "repeat_policy": args.repeats, "logical_rows": total,
            "filtered_rows": filtered, "other_group_rows": outside, "complete_units": len(used),
            "incomplete_units": omitted, "summary": summary, "pairs": used}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path)
    parser.add_argument("--id", action="append", required=True, help="matching key column, repeat for a composite key")
    parser.add_argument("--left", required=True)
    parser.add_argument("--right", required=True)
    parser.add_argument("--group", help="group column for long layout")
    parser.add_argument("--value", help="measurement column for long layout")
    parser.add_argument("--where", action="append", default=[])
    parser.add_argument("--repeats", choices=["error", "mean"], default="error")
    args = parser.parse_args()
    try:
        with localcontext() as ctx:
            ctx.prec = 40
            result = paired(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["summary"] is not None else 1
    except (ValueError, OSError, ArithmeticError, csv.Error) as exc:
        print(f"paired: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
