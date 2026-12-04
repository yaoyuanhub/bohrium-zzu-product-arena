"""Select a table group independently from a signed instruction line."""
import argparse
from pathlib import Path
import re

from table_cells import anchored, carry, check_row_keys, csv_records, one, physical
from tex_source import Review, dump, normalized, read, sha


def instruction(path, anchor=None):
    text = read(path)
    if anchor:
        number, line = anchored(text, anchor)
    else:
        number, line = one(((i, x) for i, x in enumerate(text.splitlines(), 1) if x.strip()),
                           "Signed instruction line; use --anchor")
    return {"path": str(path.resolve()), "line": number, "text": line, "sha256": sha(path)}


def select_group(line, groups):
    text = normalized(line)
    groups = [name for name in groups if name.strip()]
    if len(set(map(normalized, groups))) != len(groups):
        raise Review("Repeated candidate group name in physical header")
    if re.search(r"\b(?:not|no|except|excluding|exclude|unless|neither|without|only if)\b|除外|不是|排除|不包括|不要|不得", text):
        raise Review("Instruction has negation or exception; adjudicate scope from the original")
    return one((name for name in groups if re.search(r"(?<!\w)" + re.escape(normalized(name)) +
                                                    r"(?!\w)", text)), f"Signed group among {groups}")


def evaluate(path, brief, anchor, filters, fill, series, delimiter):
    report = {"status": "review", "source_sha256": sha(path), "selected_group": None,
              "columns": [], "rows": [], "candidates": []}
    try:
        sign = instruction(brief, anchor)
        report.update(instruction=sign, instruction_sha256=sign["sha256"])
        top, second, *rows = csv_records(read(path), delimiter)
        if len(top["cells"]) != len(second["cells"]) or not rows:
            raise Review("Two full-width header levels and data rows are required")
        keys = [{"column": int(col), "is": value} for col, value in filters]
        key_cols = {key["column"] for key in keys}
        raw = top["cells"]
        columns = carry(raw) if fill else raw
        candidates = [v for i, v in enumerate(raw, 1) if i not in key_cols and v.strip()]
        report["candidates"] = candidates
        if not fill and any(not v.strip() for i, v in enumerate(raw, 1) if i not in key_cols):
            raise Review("Blank group header; use --carry only if the source declares merged headers")
        group = select_group(sign["text"], candidates)
        report["selected_group"] = group
        report["columns"] = [{"column": i, "parent": parent, "child": metric,
                              "raw_parent": raw[i - 1]} for i, (parent, metric) in enumerate(
                                  zip(columns, second["cells"]), 1)
                             if i not in key_cols and normalized(parent) == normalized(group)]
        if any(len(row["cells"]) != len(raw) for row in rows):
            raise Review("Data row width differs from the declared header")
        matches = [row for row in rows if check_row_keys(row, keys)]
        if not matches or not series and len(matches) != 1:
            raise Review(f"Expected {'at least one' if series else 'one'} matching data row; found {len(matches)}")
        for row in matches:
            values = [dict(c, value=physical(row, c["column"])) for c in report["columns"]]
            if not values or any(not v["value"].strip() or not v["child"].strip() for v in values):
                raise Review(f"Missing selected field at record beginning line {row['line']}")
            report["rows"].append(dict(row, selected=values))
        report["status"] = "checked"
    except Review as exc:
        report["reason"] = str(exc)
    return report


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path)
    parser.add_argument("--brief", required=True, type=Path)
    parser.add_argument("--anchor")
    parser.add_argument("--where", required=True, action="append", nargs=2)
    parser.add_argument("--carry", action="store_true")
    parser.add_argument("--series", action="store_true")
    parser.add_argument("--delimiter", default=",")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        result = evaluate(args.table, args.brief, args.anchor, args.where, args.carry, args.series, args.delimiter)
        dump(result, args.report)
        return 0 if result["status"] == "checked" else 2
    except (OSError, ValueError) as exc:
        dump({"status": "failed", "error": str(exc)}, args.report)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
