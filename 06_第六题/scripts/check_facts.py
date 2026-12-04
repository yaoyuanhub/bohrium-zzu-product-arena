"""Compare located evidence, original mentions and edited mentions."""
import argparse
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

from common import decode, digest, execute, json_bytes, nonempty, publish, read_json, require, within
from revise import NUMBER

RELATIONS = {"<": "<", ">": ">", "<=": "≤", ">=": "≥", "≤": "≤", "≥": "≥",
             "=": "=", "": "=", "≈": "≈", "≠": "≠", "!=": "≠", "±": "±"}
SUPERSCRIPTS = str.maketrans("⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹", "-+0123456789")
QUANTITY = re.compile(r"(?P<relation><=|>=|!=|[<>=≤≥≈≠±])?\s*(?P<number>" + NUMBER + r")\s*(?P<unit>.*)")
SCIENTIFIC = re.compile(r"\s*[×x]\s*10(?:\^([+\-−]?\d+)|([⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+))$")
UNIT_TOKEN = re.compile(r"([A-Za-zµμΩ]+|1)(?:\^?([+\-−]\d+|\d+|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+))?")
PREFIX = dict(zip(["f", "p", "n", "µ", "m", "c", "d", "da", "h", "k", "M", "G", "T"],
                  [-15, -12, -9, -6, -3, -2, -1, 1, 2, 3, 6, 9, 12]))
# Base dimensions in order: mass, length, time, current, temperature, amount.
UNITS = {
    "1": (0, (0, 0, 0, 0, 0, 0)), "m": (0, (0, 1, 0, 0, 0, 0)),
    "s": (0, (0, 0, 1, 0, 0, 0)), "g": (-3, (1, 0, 0, 0, 0, 0)),
    "L": (-3, (0, 3, 0, 0, 0, 0)), "l": (-3, (0, 3, 0, 0, 0, 0)),
    "A": (0, (0, 0, 0, 1, 0, 0)), "K": (0, (0, 0, 0, 0, 1, 0)),
    "mol": (0, (0, 0, 0, 0, 0, 1)), "Hz": (0, (0, 0, -1, 0, 0, 0)),
    "N": (0, (1, 1, -2, 0, 0, 0)), "Pa": (0, (1, -1, -2, 0, 0, 0)),
    "J": (0, (1, 2, -2, 0, 0, 0)), "W": (0, (1, 2, -3, 0, 0, 0)),
    "V": (0, (1, 2, -3, -1, 0, 0)), "Ω": (0, (1, 2, -3, -2, 0, 0)),
    "S": (0, (-1, -2, 3, 2, 0, 0)), "F": (0, (-1, -2, 4, 2, 0, 0)),
    "C": (0, (0, 0, 1, 1, 0, 0)),
}
SPECIAL = {"%": ("percent", Fraction(1)), "‰": ("percent", Fraction(1, 10)),
           "pp": ("percentage-points", Fraction(1)), "percentage points": ("percentage-points", Fraction(1)),
           "个百分点": ("percentage-points", Fraction(1)), "°C": ("celsius", Fraction(1))}
UNCERTAIN_CONTEXT = re.compile(r"\b(?:fold|IQR|CI)\b|置信区间")


def unit_value(unit):
    unit = unit.strip().replace("μ", "µ").replace("∙", "·")
    if unit in SPECIAL:
        return SPECIAL[unit]
    if not unit:
        return "unspecified", Fraction(1)
    parts = re.split(r"\s*/\s*", unit)
    require(len(parts) <= 2 and all(parts), "Ambiguous or unsupported unit: " + unit)
    dims = [0] * 6
    power = 0
    for sign, part in zip((1, -1), parts):
        for word in re.split(r"\s*[·⋅*]\s*|\s+", part):
            match = UNIT_TOKEN.fullmatch(word)
            require(match is not None, "Unsupported unit: " + unit)
            name, exponent = match.groups()
            exponent = sign * int((exponent or "1").translate(SUPERSCRIPTS).replace("−", "-"))
            require(abs(exponent) <= 20, "Unsupported unit exponent")
            prefix = 0
            if name not in UNITS:
                key = "da" if name.startswith("da") else name[:1]
                require(key in PREFIX and name[len(key):] in UNITS and name[len(key):] != "1",
                        "Unsupported unit symbol: " + name)
                prefix = PREFIX[key]
                name = name[len(key):]
            scale, axes = UNITS[name]
            power += (prefix + scale) * exponent
            dims = [value + amount * exponent for value, amount in zip(dims, axes)]
    return tuple(dims), Fraction(10) ** power


def quantity(value, separate_unit=""):
    match = QUANTITY.fullmatch(value)
    require(match is not None, "Unsupported quantity: " + value)
    parts = match.groupdict()
    relation = RELATIONS[parts["relation"] or ""]
    require(relation != "±", "Uncertainty intervals require manual review")
    number = SCIENTIFIC.sub(lambda m: "e" + (m[1] or m[2]).translate(SUPERSCRIPTS), parts["number"])
    number = number.replace("−", "-")
    mantissa, _, exponent = number.lower().partition("e")
    require(not exponent or abs(int(exponent)) <= 100, "Unsupported numeric exponent")
    decimal = Decimal(number)
    require(not separate_unit or not parts["unit"], "A value with an inline unit cannot declare a separate unit")
    dimensions, factor = unit_value(separate_unit or parts["unit"])
    # Integer trailing zeros have ambiguous significance unless written with a decimal or exponent.
    digits = mantissa.lstrip("+-").replace(".", "").lstrip("0")
    if "." not in mantissa and not exponent:
        digits = digits.rstrip("0")
    return relation, dimensions, Fraction(decimal) * factor, len(digits) or len(decimal.as_tuple().digits)


def comparison(left, right):
    if left.get("status") == "unlocated" or right.get("status") == "unlocated":
        return "unlocated"
    if "quantity" not in left or "quantity" not in right:
        return "manual_quantity_review"
    a, b = left["quantity"], right["quantity"]
    if a[0] != b[0]:
        return "relation_mismatch"
    if a[1] != b[1]:
        return "dimension_mismatch"
    if a[2] != b[2]:
        return "value_mismatch"
    if a[3] != b[3]:
        return "precision_review"
    if (left["value"], left.get("unit", "")) != (right["value"], right.get("unit", "")):
        return "equivalent_form"
    return "match"


def locate(text, quote, unique=False):
    require(nonempty(quote), "Missing quote")
    index = text.find(quote)
    require(index >= 0, "Verbatim quote missing")
    require(not unique or text.find(quote, index + 1) < 0, "Verbatim quote is ambiguous")
    return index


def token_value(quote, value, label):
    require(nonempty(value), "Missing " + label)
    # A value must be separately identifiable even at an adjacent CJK character.
    prefix = r"(?<![0-9A-Za-z_.+\-−<>≤≥≈≠±])"
    suffix = r"(?![0-9A-Za-z_/µμΩ°%‰⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]|\.\d|\s*[×x]\s*10\b)"
    pattern = re.compile(prefix + r"\s*".join(re.escape(part) for part in value.split()) + suffix)
    matches = list(pattern.finditer(quote))
    require(len(matches) == 1, label + " is missing, partial or ambiguous inside the quote")
    return matches[0]


def verified_value(item, quote, unit_text=None):
    value = item.get("value")
    token = token_value(quote, value, "quantity")
    # Symbols in the source cannot disappear merely by being left out of the plan.
    prefix = quote[:token.start()].rstrip()
    require(not re.search(r"(?:<=|>=|!=|[<>≤≥≈≠±])$", prefix), "Quantity omits an adjacent relation")
    remainder = quote[token.end():]
    ambiguous = bool(UNCERTAIN_CONTEXT.search(quote) or re.match(
        r"\s*(?:±|[–—]\s*[+\-−]?\d|-\s*\d|to\s+\d|/\s*\d)", remainder))
    unit = item.get("unit")
    record = {"quote": quote, "value": value}
    if "unit" in item or "unit_quote" in item:
        unit_quote = item.get("unit_quote")
        require(nonempty(unit), "Missing unit")
        locate(unit_text if unit_text is not None else quote, unit_quote, unique=True)
        token_value(unit_quote, unit, "unit")
        record.update({"unit": unit, "unit_quote": unit_quote})
    try:
        require(not ambiguous, "Range, uncertainty or denominator requires manual review")
        record["quantity"] = quantity(value, unit or "")
        record["status"] = "located"
    except (ValueError, InvalidOperation, OverflowError) as error:
        record.update(status="manual_quantity_review", error=str(error))
    return record


def source_record(source, root):
    require(isinstance(source, dict) and nonempty(source.get("locator")), "Missing source locator")
    require(source.get("kind") in ("supplied-source", "draft-reference"), "Unknown source kind")
    path = within(root, source.get("file"))
    data = path.read_bytes()
    text = decode(data)
    line = source.get("line")
    if line is None:
        index = locate(text, source.get("quote"), unique=True)
        actual_line = len(re.findall(r"\r\n|\r|\n", text[:index])) + 1
    else:
        lines = re.split(r"\r\n|\r|\n", text)
        require(type(line) is int and 1 <= line <= len(lines), "Invalid evidence line")
        locate(lines[line - 1], source.get("quote"), unique=True)
        actual_line = line
    return dict(verified_value(source, source["quote"], text), file=source["file"],
                kind=source["kind"], locator=source["locator"], line=actual_line, sha256=digest(data))


def mention_record(mention, side, row, rows):
    require(row is not None, "Unknown change row")
    item = mention.get(side)
    require(isinstance(item, dict), "Missing " + side + " mapping")
    locate(row[side], item.get("quote"), unique=True)
    unit_row = item.get("unit_row")
    unit_text = row[side] if unit_row is None else rows[unit_row][side]
    result = verified_value(item, item["quote"], unit_text)
    if unit_row is not None:
        result.update(unit_row=unit_row, unit_location=rows[unit_row]["location"])
    return result


def attempt(function, *args):
    try:
        return function(*args)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return {"status": "unlocated", "error": str(error)}


def clean(record):
    return {key: value for key, value in record.items() if key != "quantity"}


def audit_facts(plan, changes, root):
    require(isinstance(plan, dict) and isinstance(plan.get("facts"), list), "Expected facts array")
    require(isinstance(changes, list), "Expected changes array")
    rows = {row["id"]: row for row in changes}
    require(len(rows) == len(changes), "Duplicate change ID")
    results, seen = [], set()
    for fact in plan["facts"]:
        require(isinstance(fact, dict) and nonempty(fact.get("id")) and fact["id"] not in seen
                and nonempty(fact.get("context")) and isinstance(fact.get("mentions"), list),
                "Invalid or duplicate fact, missing context or mentions")
        seen.add(fact["id"])
        source_spec = fact.get("source")
        source = attempt(source_record, source_spec, root)
        comparisons = []
        for mention in fact["mentions"]:
            require(isinstance(mention, dict) and nonempty(mention.get("row")), "Invalid mention")
            row = rows.get(mention["row"])
            before = attempt(mention_record, mention, "before", row, rows)
            after = attempt(mention_record, mention, "after", row, rows)
            source_before = comparison(source, before)
            before_after = comparison(before, after)
            source_after = comparison(source, after)
            outcome = "review"
            if source.get("kind") == "supplied-source" and source_after == "match":
                if source_before in {"value_mismatch", "dimension_mismatch", "relation_mismatch", "precision_review"}:
                    outcome = "corrected_to_source"
                elif source_before == "match":
                    outcome = "match"
            comparisons.append({"row": mention["row"], "location": row.get("location") if row else None,
                                "before": clean(before), "after": clean(after),
                                "source_vs_draft": source_before, "draft_vs_edited": before_after,
                                "source_vs_edited": source_after, "status": outcome})
        results.append({"id": fact["id"], "context": fact["context"], "source": clean(source),
                        "source_mapping": source_spec, "mentions": comparisons})
    mention_count = sum(len(fact["mentions"]) for fact in results)
    open_count = sum(sum(m["status"] == "review" for m in fact["mentions"]) if fact["mentions"] else 1
                     for fact in results)
    return {"status": "no_mapped_facts" if not mention_count else "review" if open_count else "checked",
            "fact_count": len(results), "mention_count": mention_count,
            "draft_reference_count": sum(isinstance(fact["source_mapping"], dict)
                                         and fact["source_mapping"].get("kind") == "draft-reference"
                                         for fact in results),
            "open_count": open_count, "facts": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("facts", type=Path)
    parser.add_argument("changes", type=Path)
    parser.add_argument("evidence_root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    require(args.out.resolve() not in (args.facts.resolve(), args.changes.resolve()), "Output collides with input")
    report = audit_facts(read_json(args.facts), read_json(args.changes), args.evidence_root)
    publish(args.out.parent, {args.out.name: json_bytes(report)})
    print("{}; {} mentions; {} open".format(report["status"], report["mention_count"], report["open_count"]))


if __name__ == "__main__":
    raise SystemExit(execute(main))
