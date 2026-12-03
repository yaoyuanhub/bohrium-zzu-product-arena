"""Check exact source-to-target values at disambiguated locations. Python 3.8+."""
import argparse
import csv
from decimal import Decimal, DecimalException, localcontext, ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

from table_cells import locate_grid


def norm(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def locate(root, spec):
    path = (root / spec["file"]).resolve()
    if root not in path.parents:
        raise ValueError("file must be inside the supplied root")
    raw = path.read_bytes()
    lines = raw.decode("utf-8-sig").splitlines()
    if "grid" in spec:
        found = locate_grid(lines, spec["grid"])
        found.update(file=spec["file"], sha256=hashlib.sha256(raw).hexdigest())
        return found
    anchor = spec["anchor"]
    if not anchor.strip():
        raise ValueError("supply a nonempty unique line anchor")
    hits = [i for i, line in enumerate(lines) if anchor in line]
    if len(hits) != 1:
        raise ValueError("anchor matches {} lines in {}".format(len(hits), spec["file"]))
    i = hits[0]
    line = lines[i]
    if "column" in spec:
        separator = spec["separator"]
        if separator == "&":
            # Inline escaped ampersands belong to their cell. Complex macros need review.
            line = re.sub(r"\\\\\s*(?:%.*)?$", "", line)
            cells = re.split(r"(?<!\\)&", line)
        else:
            cells = next(csv.reader([line], delimiter=separator, strict=True))
        j = spec["column"]
        if type(j) is not int or not 1 <= j <= len(cells):
            raise ValueError("column outside selected row")
        selected = cells[j - 1]
    elif "literal" in spec:
        selected = spec["literal"]
        if not selected:
            raise ValueError("empty literal")
        # Avoid matching a shorter number in a signed, longer or decimal value.
        pattern = re.escape(selected)
        if selected[0].isalnum():
            pattern = (r"(?<![\w.+−-])" if selected[0].isdigit() else r"(?<!\w)") + pattern
        if selected[-1].isalnum():
            pattern += r"(?!\w|\.\d)" if selected[-1].isdigit() else r"(?!\w)"
        if len(re.findall(pattern, line)) != 1:
            raise ValueError("literal missing or repeated on anchored line")
    else:
        selected = line
    return {"file": spec["file"], "line": i + 1, "value": norm(selected),
            "sha256": hashlib.sha256(raw).hexdigest()}


def number(value):
    value = value.strip().replace("−", "-")
    if len(value) > 80 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?", value):
        raise ValueError("Expected a single decimal; check unit, missing value or cell boundaries")
    return Decimal(value)


def calculate(node, inputs, trace, used):
    if isinstance(node, str):
        if node not in inputs:
            raise ValueError("Unknown operand: " + node)
        used.add(node)
        return number(inputs[node]["value"])
    if not isinstance(node, list) or len(node) < 2:
        raise ValueError("A calculation needs an operator and operands")
    op = node[0]
    args = [calculate(term, inputs, trace, used) for term in node[1:]]
    if op == "sum":
        value = sum(args)
    elif op == "mean":
        value = sum(args) / len(args)
    elif op == "product":
        value = Decimal(1)
        for a in args:
            value *= a
    elif len(args) == 2 and op in ("difference", "ratio", "percent"):
        a, b = args
        if op == "difference":
            value = a - b
        else:
            if not b:
                raise ValueError("Denominator is zero")
            value = a / b
            if op == "percent":
                value *= 100
    else:
        raise ValueError("Unsupported operator or arity: " + str(op))
    trace.append({"operation": op, "arguments": [str(a) for a in args], "result": str(value)})
    return value


def derived(spec, sources, targets, row):
    places = spec["places"]
    if type(places) is not int or not 0 <= places <= 12:
        raise ValueError("places must be an integer between 0 and 12")
    if not spec["definition"].strip() or not spec["unit"].strip():
        raise ValueError("Identify the source definition and intended output unit")
    row.update(definition=spec["definition"], unit=spec["unit"], operands={}, steps=[])
    for key, loc in spec["operands"].items():
        row["operands"][key] = locate(sources, loc)
    if "unit_source" in spec:
        row["unit_source"] = locate(sources, spec["unit_source"])
        if row["unit_source"]["value"] != spec.get("source_unit", spec["unit"]):
            raise ValueError("Source unit does not match the declared input unit")
    expr = spec["expression"]
    if "denominator" in spec:
        if (not isinstance(expr, list) or len(expr) != 3 or expr[0] not in {"ratio", "percent"}
                or spec["denominator"] != expr[2]):
            raise ValueError("Declared denominator differs from the ratio/percent expression")
        row["denominator"] = expr[2]
    conventions = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN, "toward_zero": ROUND_DOWN}
    rounding = spec.get("rounding", "half_up")
    if rounding not in conventions:
        raise ValueError("Unsupported rounding convention")
    row["rounding"] = rounding
    row["target"] = locate(targets, spec["target"])
    used = set()
    with localcontext() as ctx:
        ctx.prec = 50
        value = calculate(spec["expression"], row["operands"], row["steps"], used)
        if used != set(row["operands"]):
            raise ValueError("Unused source operand; verify the calculation definition")
        expected = value.quantize(Decimal(1).scaleb(-places), rounding=conventions[rounding])
    row["expected_display"] = format(expected, "f")
    actual = number(row["target"]["value"])
    equal = actual == expected
    if spec.get("fixed_places"):
        equal = equal and row["target"]["value"].replace("−", "-") == row["expected_display"]
    row["status"] = "match" if equal else "mismatch"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("ledger", "sources", "targets", "report"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    data = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
    rows = []
    if not isinstance(data, list) or not data:
        parser.error("ledger must be a non-empty array")
    ids = set()
    for spec in data:
        row = {"id": spec.get("id") if isinstance(spec, dict) else None, "status": "unverified"}
        try:
            if not row["id"] or row["id"] in ids:
                raise ValueError("missing or duplicate id")
            ids.add(row["id"])
            if "expression" in spec:
                derived(spec, args.sources.resolve(), args.targets.resolve(), row)
            else:
                row["source"] = locate(args.sources.resolve(), spec["source"])
                row["target"] = locate(args.targets.resolve(), spec["target"])
                equal = row["source"]["value"] == row["target"]["value"]
                row["status"] = "match" if equal else "mismatch"
            # A change to a scientific quantity may appear in the abstract, table and conclusion.
            row["related_targets"] = []
            for target in spec.get("also_targets", []):
                related = locate(args.targets.resolve(), target)
                row["related_targets"].append(related)
                if "expression" in spec:
                    same = number(related["value"]) == Decimal(row["expected_display"])
                    if spec.get("fixed_places"):
                        same = same and related["value"].replace("−", "-") == row["expected_display"]
                else:
                    same = related["value"] == row["source"]["value"]
                if not same:
                    row["status"] = "mismatch"
        except (KeyError, OSError, ValueError, TypeError, DecimalException, csv.Error) as err:
            row["reason"] = str(err)
            if row["status"] != "mismatch":
                row["status"] = "unverified"
        rows.append(row)
    report = {"scope": "located literal values and declared numeric derivations", "rows": rows,
              "all_matched": all(r["status"] == "match" for r in rows)}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("{} / {} matched".format(sum(r["status"] == "match" for r in rows), len(rows)))
    return 0 if report["all_matched"] else 2


if __name__ == "__main__":
    sys.exit(main())
