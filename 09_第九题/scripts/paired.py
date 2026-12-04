"""Recompute paired descriptive quantities over explicit independent-unit keys."""
import argparse
from collections import defaultdict
from decimal import Decimal, localcontext

from common import cli, decimal, table


def mean(values):
    return sum(values) / Decimal(len(values))


def selection(args, header):
    keys = [key.strip() for spec in args.id for key in spec.split(",")]
    conditions = [entry.split("=", 1) for entry in args.where]
    if len(set(keys)) != len(keys) or not all(keys) or any(len(entry) != 2 for entry in conditions):
        raise ValueError("invalid composite key or --where FIELD=VALUE")
    if args.left == args.right or bool(args.group) != bool(args.value):
        raise ValueError("choose distinct sides and provide both --group and --value for a long table")
    data_columns = [args.group, args.value] if args.group else [args.left, args.right]
    if len(set(data_columns)) != 2 or set(keys) & ({args.value} if args.group else set(data_columns)):
        raise ValueError("independent-unit key overlaps measurement column")
    if set(keys + data_columns + [field for field, _ in conditions]) - set(header):
        raise ValueError("key, measurement or filter column missing from table")
    return keys, conditions


def calculate(args):
    header, records = table(args.table)
    keys, conditions = selection(args, header)
    groups, missing, excluded = defaultdict(lambda: [[], []]), [], []
    for row, record in records:
        key = tuple(record[k] for k in keys)
        if any(record[field] != value for field, value in conditions):
            excluded.append({"row": row, "id": key, "reason": "filter"})
            continue
        if not all(value.strip() for value in key):
            raise ValueError("missing independent-unit key at row " + str(row))
        if args.group:
            side = record[args.group]
            if side not in (args.left, args.right):
                excluded.append({"row": row, "id": key, "reason": "other group"})
                continue
            measurements = [(0 if side == args.left else 1, record[args.value])]
        else:
            measurements = [(0, record[args.left]), (1, record[args.right])]
        group = groups[key]
        for index, value in measurements:
            if value.strip():
                group[index].append((row, decimal(value)))
            else:
                excluded.append({"row": row, "id": key, "reason": "missing observation",
                                 "side": ("left", "right")[index]})

    pairs, duplicate_errors = [], []
    left_values, right_values, differences = [], [], []
    for key, (left, right) in sorted(groups.items()):
        trace = {"id": key, "left_rows": [row for row, _ in left], "right_rows": [row for row, _ in right],
                 "left_values": [str(value) for _, value in left],
                 "right_values": [str(value) for _, value in right]}
        if args.repeats == "error" and (len(left) > 1 or len(right) > 1):
            duplicate_errors.append(dict(trace, reason="repeated unit requires explicit policy"))
        elif not left or not right:
            missing.append(trace)
        else:
            a, b = mean([v for _, v in left]), mean([v for _, v in right])
            pairs.append(dict(trace, left=str(a), right=str(b), difference=str(b - a),
                              absolute_difference=str(abs(b - a))))
            left_values.append(a)
            right_values.append(b)
            differences.append(b - a)
    summary = None
    if pairs and not duplicate_errors:
        a, b = mean(left_values), mean(right_values)
        summary = {"left_mean": str(a), "right_mean": str(b), "mean_right_minus_left": str(mean(differences)),
                   "absolute_mean_difference": str(abs(mean(differences))),
                   "mean_absolute_paired_difference": str(mean([abs(d) for d in differences])),
                   "relative_mean_change": str((b - a) / a) if a else None,
                   "relative_mean_change_percent": str((b - a) / a * 100) if a else None}
    return {"keys": keys, "left": args.left, "right": args.right, "repeats": args.repeats,
            "where": conditions, "n": len(pairs) if not duplicate_errors else None,
            "included": pairs, "missing_pairs": missing, "excluded": excluded,
            "errors": duplicate_errors, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table")
    parser.add_argument("--id", required=True, action="append")
    parser.add_argument("--left", required=True)
    parser.add_argument("--right", required=True)
    parser.add_argument("--group")
    parser.add_argument("--value")
    parser.add_argument("--where", action="append", default=[])
    parser.add_argument("--repeats", choices=("error", "mean"), default="error")
    args = parser.parse_args()
    with localcontext() as ctx:
        ctx.prec = 50
        report = calculate(args)
    return report, 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
