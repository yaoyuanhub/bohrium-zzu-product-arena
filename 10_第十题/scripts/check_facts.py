"""Check literal facts and Decimal arithmetic against their original cells."""
import argparse
from decimal import Decimal, DecimalException, ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
from pathlib import Path
import re

from scope_table import instruction, select_group
from table_cells import locate
from tex_source import Review, dump, inventory, load, normalized, tree, ws


NUMBER = re.compile(r"[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?")
ROUNDING = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN, "toward_zero": ROUND_DOWN}
OPERATIONS = {"sum", "mean", "product", "difference", "ratio", "percent"}


def parse_number(value, unit=None, require_unit=False):
    hit = NUMBER.match(value.strip())
    if not hit:
        raise Review(f"Expected a literal number: {value!r}")
    suffix = value.strip()[hit.end():].strip()
    if suffix and (not unit or normalized(suffix) != normalized(unit)):
        raise Review(f"Unexpected unit {suffix!r}, expected {unit!r}")
    if not suffix and require_unit:
        raise Review(f"Unit {unit!r} does not appear at the declared position")
    return Decimal(hit[0].replace("−", "-")), hit[0].replace("−", "-")


def evaluate(node, operands, chain, divisors, level=0):
    if level > 32:
        raise ValueError("Expression nesting exceeds 32 levels")
    if isinstance(node, str) and node in operands:
        return operands[node]
    if not isinstance(node, list) or len(node) < 2 or node[0] not in OPERATIONS:
        raise ValueError(f"Unsupported expression node: {node!r}")
    op, *children = node
    if op in {"difference", "ratio", "percent"} and len(children) != 2:
        raise ValueError(f"{op} requires two operands")
    values = [evaluate(child, operands, chain, divisors, level + 1) for child in children]
    if op == "sum":
        result = sum(values, Decimal(0))
    elif op == "mean":
        result = sum(values, Decimal(0)) / len(values)
    elif op == "product":
        result = Decimal(1)
        for value in values:
            result *= value
    elif op == "difference":
        result = values[0] - values[1]
    else:
        if not values[1]:
            raise Review("Denominator is zero")
        divisors.append(children[1])
        result = (100 if op == "percent" else 1) * values[0] / values[1]
    chain.append({"operation": op, "arguments": children, "inputs": list(map(str, values)),
                  "output": str(result)})
    return result


def group_check(item, actual, signed):
    grouped = [entry for entry in actual if entry[1].get("column_path")]
    if not signed or not grouped:
        return None
    all_groups = []
    for loc, cell, root in grouped:
        spec = loc["grid"]
        from table_cells import anchored, csv_records, tex_split
        from tex_source import read, within
        path = within(root, loc["file"])
        source = read(path)
        head = spec["headers"][0]["anchor"]
        number, line = anchored(source, head)
        keys = {k["column"] for k in spec["row_keys"]}
        if path.suffix.lower() in {".tex", ".ltx"}:
            raw, spans = tex_split(line)
            names = [value for i, value in enumerate(raw, 1) if i not in keys and
                     (i == 1 or spans[i - 1] == 1 or value != raw[i - 2])]
        else:
            rows = csv_records(source, spec.get("separator", "\t" if path.suffix == ".tsv" else ","))
            row = next(r for r in rows if r["line"] == number)
            names = [value for i, value in enumerate(row["cells"], 1) if i not in keys]
        candidates = [name for name in names if name.strip()]
        selected = select_group(signed["text"], candidates)
        group = cell["column_path"][0]
        all_groups.append({"file": cell["file"], "selected": selected, "actual": group,
                           "candidates": candidates, "match": normalized(selected) == normalized(group)})
    return all_groups


def check(item, sources, draft, signed):
    result = {"id": item["id"], "status": "unverified", "sources": [], "targets": []}
    located = []
    locators = [item["target"], *item.get("also_targets", [])]
    try:
        derived = "operands" in item
        source_locs = item["operands"] if derived else {"literal": item["source"]}
        sources_by_name = {}
        for name, loc in source_locs.items():
            cell = locate(sources, loc)
            result["sources"].append(dict(cell, operand=name))
            sources_by_name[name] = cell
            located.append((loc, cell, sources))
        target_cells = []
        for locator in locators:
            try:
                cell = locate(draft, locator)
                result["targets"].append(cell)
                located.append((locator, cell, draft))
                target_cells.append((locator, cell))
            except Review as exc:
                result["targets"].append({"file": locator["file"], "status": "unverified", "reason": str(exc)})
        grouped = group_check(item, located, signed)
        if grouped:
            result["scope"] = grouped
            if not all(g["match"] for g in grouped):
                return dict(result, status="mismatch", reason="Physical group conflicts with signed instruction.")
        if derived:
            places = item["places"]
            if type(places) is not int or not 0 <= places <= 20 or not item["definition"].strip() or not item["unit"].strip():
                raise ValueError("Provide definition, nonempty output unit and 0 to 20 decimal places")
            unit = item["unit"]
            unit_source = item.get("unit_source")
            if unit_source:
                located_unit = locate(sources, unit_source)
                result["sources"].append(located_unit)
                if normalized(located_unit["value"]) != normalized(item.get("source_unit", unit)):
                    raise Review("Unit in the declared source differs")
            operands = {name: parse_number(value["value"],
                                           source_locs[name].get("unit", item.get("source_unit", unit)))[0]
                        for name, value in sources_by_name.items()}
            chain, divisors = [], []
            rounding = item.get("rounding", "half_up")
            with localcontext() as context:
                context.prec = 64
                expected = evaluate(item["expression"], operands, chain, divisors)
                rounded = expected.quantize(Decimal(1).scaleb(-places), rounding=ROUNDING[rounding])
            requested = item.get("denominator")
            if isinstance(requested, dict):
                requested = list(requested)
            if requested:
                if isinstance(requested, str):
                    requested = [requested]
                if sorted(map(str, requested)) != sorted(map(str, divisors)):
                    raise Review("Declared denominator does not match the expression")
            result.update(definition=item["definition"], unit=unit, rounding=rounding, places=places,
                          operations=chain, divisors=divisors, raw=str(expected), expected=str(rounded))
        else:
            result["expected"] = sources_by_name["literal"]["value"]
        for locator, cell in target_cells:
            try:
                if derived:
                    value, visible = parse_number(cell["value"], unit, locator.get("require_unit", False))
                    same = value == rounded and (not item.get("fixed_places") or visible == str(rounded))
                else:
                    same = ws(cell["value"]) == ws(result["expected"])
                cell["status"] = "match" if same else "mismatch"
            except Review as exc:
                cell.update(status="unverified", reason=str(exc))
        states = {target["status"] for target in result["targets"]}
        result["status"] = "mismatch" if "mismatch" in states else "unverified" if "unverified" in states else "match"
    except (Review, DecimalException) as exc:
        result["reason"] = str(exc)
    return result


def input_inventory(root):
    accepted = {".tex", ".ltx", ".csv", ".tsv", ".md", ".txt", ".bib", ".pdf", ".docx",
                ".json", ".yaml", ".yml", ".png", ".jpg", ".xlsx", ".xml", ".svg", ".cls", ".sty"}
    return inventory(root, (p for p in tree(root) if p.suffix.lower() in accepted))


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("sources", type=Path)
    parser.add_argument("draft", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--brief", type=Path)
    parser.add_argument("--scope-anchor")
    parser.add_argument("--id", action="append", default=[])
    args = parser.parse_args()
    try:
        sources, draft = args.sources.resolve(strict=True), args.draft.resolve(strict=True)
        ledger = load(args.ledger)
        ids = [item["id"] for item in ledger]
        if len(set(ids)) != len(ids) or set(args.id).difference(ids) or not ledger:
            raise ValueError("Ledger needs unique IDs and every requested ID must exist")
        signed = instruction(args.brief, args.scope_anchor) if args.brief else None
        items = [check(item, sources, draft, signed) for item in ledger if not args.id or item["id"] in args.id]
        report = {"status": "checked" if all(i["status"] == "match" for i in items) else "review",
                  "facts": items, "signed_instruction": signed, "source_files": input_inventory(sources),
                  "source_root": str(sources), "target_root": str(draft)}
        report["target_files"] = {cell["file"]: cell["sha256"] for item in items for cell in item["targets"]
                                  if "sha256" in cell}
        dump(report, args.report)
        return 0 if report["status"] == "checked" else 2
    except Review as exc:
        dump({"status": "review", "reason": str(exc)}, args.report)
        return 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        dump({"status": "failed", "error": str(exc)}, args.report)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
