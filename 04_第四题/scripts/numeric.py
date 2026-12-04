"""Conservative decimal checks and replayable frequency-table selections."""
from decimal import Decimal, InvalidOperation, localcontext
import re

from common import stable

NUMBER = r"[+−-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
UNIT = r"[A-Za-zµμ°%]+"
SCALAR = re.compile(rf"^\s*({NUMBER})\s*({UNIT})?\s*$")
TOKEN = re.compile(rf"(?<![\w.−-])({NUMBER})(?:\s*({UNIT}))?(?!\w|\.\d)")
AMBIGUOUS = re.compile(r"±|∓|[<>≤≥≈~]|(?<![%\w])/(?!\w)|\b(?:about|approximately|around|to)\b|约", re.I)
SCALE = {
    "m": ("length", "1"), "cm": ("length", ".01"), "mm": ("length", ".001"),
    "s": ("time", "1"), "ms": ("time", ".001"), "g": ("mass", "1"),
    "kg": ("mass", "1000"), "mg": ("mass", ".001"), "Hz": ("frequency", "1"),
    "kHz": ("frequency", "1000"), "MHz": ("frequency", "1000000"),
    "%": ("fraction", ".01"), "fraction": ("fraction", "1"), "": ("unitless", "1"),
    "°C": ("celsius", "1"), "K": ("kelvin", "1"), "pp": ("percentage_points", "1"),
}
OP_NAMES = {"difference", "reduction", "relative_change_pct", "relative_reduction_pct",
            "ratio", "percentage_point_difference"}


def dec(value):
    if isinstance(value, bool):
        raise ValueError("Boolean is not a measurement")
    try:
        number = Decimal(str(value).replace("−", "-"))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal {value!r}") from exc
    if not number.is_finite() or abs(number.adjusted()) > 100 or len(number.as_tuple().digits) > 80:
        raise ValueError("Decimal magnitude or precision exceeds supported bounds")
    return number


def convert(value, unit, target):
    if unit == target:
        return value
    if unit not in SCALE or target not in SCALE or SCALE[unit][0] != SCALE[target][0]:
        raise ValueError(f"Incompatible units: {unit!r} and {target!r}")
    with localcontext() as ctx:
        ctx.prec = 120
        return value * Decimal(SCALE[unit][1]) / Decimal(SCALE[target][1])


def evidence_at(evidence, k):
    if type(k) is not int or not 1 <= k <= len(evidence):
        raise ValueError(f"Invalid 1-based evidence position: {k!r}")
    return evidence[k - 1]


def observed(spec, evidence):
    row = evidence_at(evidence, spec["evidence"])
    quote = row.get("exact", "")
    if row["role"] != "support":
        raise ValueError("Observed value requires support evidence")
    if AMBIGUOUS.search(quote):
        raise ValueError("Select an exact scalar, or review the reported expression manually")
    match = SCALAR.fullmatch(quote)
    if match:
        raw_value, unit = match.groups()
        prefix, suffix = row.get("prefix", ""), row.get("suffix", "")
        if (quote[0].isdigit() and re.search(r"[\d.−+-]$", prefix) or
                quote[-1].isdigit() and re.match(r"\.?\d", suffix)):
            raise ValueError("Witness clips a sign or digit from the original scalar")
        if not unit and re.match(r"\s*(?:%|°[CF]|(?:kg|mg|g|mm|cm|m|ms|s|Hz|kHz|MHz)\b)", suffix):
            raise ValueError("Include the original scalar unit in the quoted witness")
    else:
        tokens = TOKEN.findall(quote)
        if len(tokens) != 1:
            raise ValueError("Evidence must uniquely bind a scalar")
        raw_value, unit = tokens[0]
        if unit and unit not in SCALE:
            raise ValueError("Shorten the evidence to just the scalar and its unit")
        if re.search(r"\d\s*[/×^]\s*[\d\w]|[±∓]", quote):
            raise ValueError("Compound numeric expression needs manual review")
    if "unit_evidence" in spec:
        header = evidence_at(evidence, spec["unit_evidence"])
        cell = re.fullmatch(r"cell:R(\d+)C(\d+)", row["locator"])
        csv_header = bool(cell and int(cell[1])>=2 and header["locator"]=="cell:R1C"+cell[2])
        projected_header = header["locator"] in row.get("headers",[]) and header.get("table_id")==row.get("table_id")
        if header["file"] != row["file"] or not (csv_header or projected_header):
            raise ValueError("Unit header must be from the same table and column")
        explicit = re.findall(rf"[\[(]\s*({UNIT})\s*[\])]", header.get("exact", ""))
        if len(explicit) != 1 or (unit and unit != explicit[0]):
            raise ValueError("Missing or conflicting explicit column unit")
        unit = explicit[0]
    else:
        header = None
    value, target = dec(spec["value"]), spec.get("unit", "")
    if convert(dec(raw_value), unit or "", target) != value:
        raise ValueError(f"Reported {raw_value} {unit or ''} differs from {value} {target}")
    return {"value": str(value), "unit": target, "raw_value": raw_value, "raw_unit": unit or "",
            "evidence_id": row["id"], "unit_evidence_id": header["id"] if header else None}


def agrees(text, value, unit):
    for match in TOKEN.finditer(text):
        try:
            attached = match[2] or ""
            unitless_context = not unit and (not attached or
                                           attached not in SCALE and attached != attached.upper())
            if dec(match[1]) == value and (attached == unit or unitless_context):
                return True
        except ValueError:
            continue
    return False


def derivation(spec, evidence):
    op = spec["operation"]
    if op not in OP_NAMES:
        raise ValueError(f"Unknown operation: {op}")
    left = observed(spec["target"], evidence)
    right = observed(spec["reference"], evidence)
    if left["evidence_id"] == right["evidence_id"]:
        raise ValueError("Target and reference require distinct scalar anchors")
    base = "%" if op == "percentage_point_difference" else left["unit"]
    decimals = spec.get("decimals", 6)
    if type(decimals) is not int or not 0 <= decimals <= 18:
        raise ValueError("decimals must be an integer from 0 to 18")
    with localcontext() as ctx:
        ctx.prec = 120
        a = convert(dec(left["value"]), left["unit"], base)
        b = convert(dec(right["value"]), right["unit"], base)
        diff = a - b
        unit = base
        if op == "percentage_point_difference":
            result, unit = diff, "pp"
        elif op == "difference":
            result = diff
        elif op == "reduction":
            result = -diff
        else:
            if not b:
                raise ValueError("Reference value is zero")
            if right["unit"] != left["unit"]:
                raise ValueError("Use the same declared input scale for a relative computation")
            result, unit = a / b, ""
            if op.startswith("relative_"):
                result, unit = (result - 1) * 100, "%"
                if op == "relative_reduction_pct":
                    result = -result
        result = result.quantize(Decimal(1).scaleb(-decimals))
    if dec(spec["value"]) != result or spec.get("unit", "") != unit:
        raise ValueError(f"Ordered calculation gives {result} {unit}, disagrees with draft")
    return {"operation": op, "target": left, "reference": right, "scale": base,
            "decimals": decimals, "value": str(result), "unit": unit}


def rates(doc, spec):
    if doc["view"] not in {"csv-v1", "tsv-v1"}:
        raise ValueError("Rates require CSV or TSV")
    columns, rows = {}, {}
    for block in doc["blocks"].values():
        if block["row"] == 1:
            name = block["text"]
            if name in columns:
                raise ValueError(f"Duplicate column {name}")
            columns[name] = block["column"]
        rows.setdefault(block["row"], {})[block["column"]] = block["text"]
    groups, strata, event, count = (spec[k] for k in ("group", "stratum", "outcome", "count"))
    event_yes, event_no = spec["event"], spec["complement"]
    where = spec.get("where", {})
    names = [groups, strata, event, count]
    if len(set(names)) != len(names) or event_yes == event_no or set(names + list(where)) - columns.keys():
        raise ValueError("Invalid frequency table columns, filter, or outcome labels")
    chosen, aggregate = [], {}
    for ordinal, row in sorted(rows.items()):
        if ordinal == 1:
            continue
        if any(columns[key] not in row for key in names + list(where)):
            raise ValueError(f"Incomplete table row {ordinal}")
        if any(row[columns[key]] != value for key, value in where.items()):
            continue
        group, layer, outcome, amount = (row[columns[key]] for key in names)
        if not group or not layer or outcome not in (event_yes, event_no) or not re.fullmatch(r"[0-9]{1,18}", amount):
            raise ValueError(f"Invalid count/group/outcome in row {ordinal}")
        by_outcome = aggregate.setdefault(group, {}).setdefault(layer, {})
        if outcome in by_outcome:
            raise ValueError(f"Duplicate count for {group}/{layer}/{outcome} in row {ordinal}")
        by_outcome[outcome] = int(amount)
        chosen.append({"row": ordinal, "cells": {key: row[columns[key]] for key in dict.fromkeys(names + list(where))}})
    if not aggregate:
        raise ValueError("No frequency rows matched")
    expected_layers = set().union(*(by_layer.keys() for by_layer in aggregate.values()))
    summary = {}
    with localcontext() as ctx:
        ctx.prec = 40
        for group, by_layer in sorted(aggregate.items()):
            if by_layer.keys() != expected_layers:
                raise ValueError(f"Missing stratum for {group}")
            layers = {}
            for layer, pair in sorted(by_layer.items()):
                if set(pair) != {event_yes, event_no} or not sum(pair.values()):
                    raise ValueError(f"Missing complement or zero denominator for {group}/{layer}")
                n, total = pair[event_yes], sum(pair.values())
                layers[layer] = {"events": n, "total": total, "rate": str(Decimal(n) / total)}
            n = sum(layer["events"] for layer in layers.values())
            total = sum(layer["total"] for layer in layers.values())
            equal = sum(Decimal(layer["rate"]) for layer in layers.values()) / len(layers)
            summary[group] = {"events": n, "total": total, "rate": str(Decimal(n) / total),
                              "equal_strata_rate": str(equal), "strata": layers}
    anchor = {"file": doc["file"], "source_sha256": doc["sha256"], "view": doc["view"],
              "extractor_version": doc["extractor_version"], "selector": spec,
              "columns": {k: columns[k] for k in dict.fromkeys(names + list(where))}, "rows": chosen}
    return dict(anchor, id=stable("T-", anchor), groups=summary)
