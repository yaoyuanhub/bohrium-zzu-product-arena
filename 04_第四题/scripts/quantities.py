"""Match quantitative expressions to the actual location and statistical meaning."""
from dataclasses import dataclass
from decimal import Decimal
import re

from numeric import SCALE, convert, dec
from science import ClaimDiagnostic, groups, normal, text, tokens

NUM = r"[+\u2212-]?(?:\d{1,3}(?:[ ,]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
UNITS = r"(?:percentage[ -]points?|百分点|pp|°[CF]|°\s*[CF]|GHz|MHz|kHz|Hz|km|mm|cm|m|μm|µm|kg|mg|g|ms|µs|μs|s|V|mV|K|%|years?|days?|counts?)"
BOUND = (r"(?:less\s+than|lower\s+than|greater\s+than|more\s+than|at\s+most|at\s+least|"
         r"below|above|under|over|about|approximately|around|up\s+to|[≤≥<>≈~]|±|∓|约|低于|高于|不超过|至少)")
SCALAR = re.compile(
    rf"(?<![\w.])(?:(?P<bound>{BOUND})\s*)?(?P<a>{NUM})\s*"
    rf"(?:(?P<join>±|∓|[–—]|-|\bto\b|至)\s*(?P<b>{NUM})\s*)?"
    rf"(?P<unit>{UNITS})(?![a-zA-Z]|[\d.]{{1}}\d)", re.I)
RATE = re.compile(rf"(?:(?P<bound>{BOUND})\s*)?(?P<a>{NUM})\s+in\s+(?P<b>{NUM})\s*(?P<unit>years?|days?)\b", re.I)
COEFFICIENT = re.compile(rf"(?:\br\s*=|\b(?:correlation(?:\s+coefficient)?|coefficient)\s*(?:is|was|=|of)|相关系数(?:为|是|=))\s*(?P<a>{NUM})(?![\d.]\d)", re.I)
BIN = re.compile(rf"\bbin width(?:\s+(?:is|was|of)|\s*=)?\s+(?P<a>{NUM})(?![\d.]\d)", re.I)
HEAD = re.compile(rf"[\[(]\s*(?P<unit>{UNITS})\s*[\])]", re.I)
CELL = re.compile(r"cell:R(\d+)C(\d+)$")
GROUP_RATE = re.compile(rf"(?P<amount>{NUM})\s*%\s+(?:in|for)\s+(?:group |arm )?(?P<group>[A-Za-z]\d*)\b", re.I)
COMPLEX = re.compile(r"(?i)\b(?:confidence interval|credible interval|CI|standard deviation)\b|置信区间|可信区间")
BOUNDARY = re.compile(r"(?<=[.!?。！？])\s+(?=[A-Z\u3400-\u9fff])|[;；]")
ALIAS = {
    "<": "lt", "less than": "lt", "lower than": "lt", "below": "lt", "under": "lt", "低于": "lt",
    ">": "gt", "greater than": "gt", "more than": "gt", "above": "gt", "over": "gt", "高于": "gt",
    "≤": "le", "at most": "le", "up to": "le", "不超过": "le",
    "≥": "ge", "at least": "ge", "至少": "ge",
    "≈": "approx", "~": "approx", "about": "approx", "around": "approx", "approximately": "approx", "约": "approx",
    "±": "margin", "∓": "opposite_margin",
}
QUANT_RELATIONS = {"measured_value", "greater_than", "less_than", "increases", "decreases", "equivalent_within"}
MORE_SCALES = {"km": ("length", "1000"), "μm": ("length", ".000001"), "µm": ("length", ".000001"),
               "µs": ("time", ".000001"), "μs": ("time", ".000001"), "GHz": ("frequency", "1000000000"),
               "V": ("voltage", "1"), "mV": ("voltage", ".001")}


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    unit: str
    operator: str
    other: Decimal
    original: str

    def as_dict(self):
        return {"value": str(self.value), "unit": self.unit, "operator": self.operator,
                "other": str(self.other) if self.other is not None else None, "original": self.original}


def unit_name(unit):
    value = unit.strip()
    low = normal(value)
    if low in ("percentage point", "percentage points", "percentage-point", "percentage-points", "百分点", "pp"):
        return "pp"
    if low in ("year", "years", "day", "days", "count", "counts"):
        return low.rstrip("s")
    if value in SCALE or value in MORE_SCALES:
        return value
    return value.replace(" ", "")


def number(value):
    return dec(value.replace(",", "").replace(" ", ""))


def from_match(match, unit=None, kind=None):
    parts = match.groupdict()
    name = unit or unit_name(parts.get("unit", ""))
    op = ALIAS.get(normal(parts.get("bound") or ""), "exact")
    right = parts.get("b")
    if kind == "rate":
        name = "events/" + name
    if parts.get("join"):
        op = {"±": "error", "∓": "opposite_error"}.get(parts["join"], "range")
    return Quantity(number(parts["a"]), name, op, number(right) if right else None, match[0])


def quantities(phrase):
    found, ranges = [], []
    for pattern, unit, kind in ((RATE, None, "rate"), (COEFFICIENT, "coefficient", None), (BIN, "bin width", None),
                                (SCALAR, None, None)):
        for match in pattern.finditer(phrase):
            if any(match.start() < end and start < match.end() for start, end in ranges):
                continue
            # Adjacent slashes and exponents change the scale or meaning.
            if re.match(r"\s*[/^]\s*\w", phrase[match.end():]) or re.search(r"(?:\d[eE]|×)\s*$", phrase[:match.start()]):
                continue
            ranges.append(match.span())
            found.append((match.start(), from_match(match, unit, kind)))
    return [item for _, item in sorted(found)]


def scaled(value, unit, target):
    extended = SCALE | MORE_SCALES
    if unit == target:
        return value
    if unit not in extended or target not in extended or extended[unit][0] != extended[target][0]:
        raise ValueError("Incompatible quantitative dimensions")
    if unit not in MORE_SCALES and target not in MORE_SCALES:
        return convert(value, unit, target)
    return value * Decimal(extended[unit][1]) / Decimal(extended[target][1])


def equivalent(original, candidate):
    if original.operator != candidate.operator or (original.other is None) != (candidate.other is None):
        return False
    try:
        return (scaled(original.value, original.unit, candidate.unit) == candidate.value
                and (original.other is None or
                     scaled(original.other, original.unit, candidate.unit) == candidate.other))
    except ValueError:
        return False


def table_context(blocks, locator):
    cell = CELL.fullmatch(locator)
    if locator.startswith("pdf-table:"):
        block = blocks[locator]
        row = blocks.get(block.get("row_id") or "",{})
        label = next((col for col in row.get("columns",[]) if col and col != locator),None)
        return [key for key in dict.fromkeys([label,*block.get("headers",[]),*block.get("notes",[])])
                if key in blocks and blocks[key]["text"].strip()]
    if locator.startswith("jats:") and "/tbody/" in locator and blocks[locator]["kind"] == "table":
        table = locator.split("/tbody/", 1)[0]
        return [key for key, block in blocks.items() if block["text"].strip() and (
                key.startswith(table + "/thead/") and block["kind"] == "table"
                or key.startswith(table + "/") and block["kind"] == "table_note")]
    if not cell or int(cell[1]) < 2:
        return []
    row, col = cell.groups()
    header = "cell:R1C" + col
    label = "cell:R" + row + "C1"
    return [loc for loc in dict.fromkeys((header, label)) if loc in blocks and loc != locator
            and blocks[loc]["text"].strip()]


def containing_clause(witness, documents):
    if "exact" not in witness or CELL.fullmatch(witness["locator"]):
        return text(witness)
    entire = documents[witness["file"]]["blocks"][witness["locator"]]["text"]
    start, end = witness["start"], witness["end"]
    if end - start > 350:
        return text(witness)
    start_limit = max(0, start - 280)
    previous = list(BOUNDARY.finditer(entire[start_limit:start]))
    next_match = BOUNDARY.search(entire, end, min(len(entire), end + 280))
    left = start_limit + previous[-1].end() if previous else start_limit
    right = next_match.start() if next_match else min(len(entire), end + 280)
    return entire[left:right]


def target_quantities(row):
    values = quantities(row["object"])
    return values or (quantities(row["statement"]) if row["relation"] in QUANT_RELATIONS else [])


def source_quantities(row, witness, documents):
    phrase = text(witness)
    if "exact" not in witness:
        return []
    located = quantities(phrase)
    if witness.get("table_id") and not located and re.fullmatch(NUM,phrase.strip()):
        blocks = documents[witness["file"]]["blocks"]
        headers = [blocks[loc]["text"] for loc in witness.get("headers",[]) if loc in blocks]
        units = {unit_name(found["unit"]) for value in headers if (found := HEAD.search(value))}
        if len(units)==1:
            located = [Quantity(number(phrase.strip()),units.pop(),"exact",None,phrase)]
    if witness.get("prefix") and re.match(r"^[+\u2212-]?\d", phrase.strip()):
        prefix = witness["prefix"]
        if re.search(r"[\d.\u2212+-]$", prefix) or re.search(rf"(?<!\w){BOUND}\s*$", prefix, re.I):
            raise ClaimDiagnostic("clipped_quantitative_expression",
                                  "The citation clips a sign, digit, bound or approximation immediately before the value.",
                                  [witness], "Quote the complete original quantity.")
        if re.match(r"\s*(?:±|∓|[–—-]\s*\d)", witness.get("suffix", "")):
            raise ClaimDiagnostic("clipped_quantitative_expression",
                                  "The citation clips an interval or uncertainty after the value.", [witness],
                                  "Quote the complete original quantity.")
    cell = CELL.fullmatch(witness["locator"])
    if cell and cell[1] != "1" and re.fullmatch(NUM, phrase.strip()):
        blocks = documents[witness["file"]]["blocks"]
        header = blocks.get("cell:R1C" + cell[2], {}).get("text", "")
        unit = HEAD.search(header)
        if unit:
            value = number(phrase.strip())
            located = [Quantity(value, unit_name(unit["unit"]), "exact", None, phrase)]
            described = set(tokens(HEAD.sub("", header)))
            endpoint = row["qualifiers"].get("endpoint") or row["qualifiers"].get("metric")
            if endpoint and described and not described & set(tokens(str(endpoint))):
                raise ClaimDiagnostic("table_endpoint_mismatch", f"Column header {header!r} disagrees with endpoint {endpoint!r}.", [witness],
                                      "Bind the correct endpoint column and its header.")
            subject = set(tokens(row["subject"]))
            other_headers = [value["text"] for key, value in blocks.items() if key.startswith("cell:R1C")
                             and key != "cell:R1C" + cell[2] and HEAD.search(value["text"])]
            if not described & subject and any(subject & set(tokens(HEAD.sub("", h))) for h in other_headers):
                raise ClaimDiagnostic("table_endpoint_mismatch", f"Column header {header!r} does not match the subject's table endpoint.",
                                      [witness], "Select the matching column even if its number is identical.")
    return located


def same_amount(a, b):
    return equivalent(Quantity(a.value, a.unit, "exact", None, a.original),
                      Quantity(b.value, b.unit, "exact", None, b.original))


def clauses(phrase):
    return re.split(r"(?<=[.!?。！？])\s+(?=[A-Z\u3400-\u9fff])|[;；]+|"
                    r"\b(?:and|but|while|whereas)\s+(?=(?:group|arm|cohort|sensor|channel)\s+\w)", phrase, flags=re.I)


def scoped_values(row, supports, documents):
    entries = []
    target_group = groups(row["subject"] + " " + " ".join(
        key + " " + str(val) for key, val in row["qualifiers"].items() if key in {"arm", "group", "cohort", "sensor", "channel"}))
    for witness in supports:
        phrase = text(witness)
        validated = source_quantities(row, witness, documents)
        original_scope = containing_clause(witness, documents)
        if phrase != original_scope and len(quantities(phrase)) == 1:
            scoped_clauses = [part for part in clauses(original_scope) if phrase in part]
            if len(scoped_clauses) == 1:
                original_scope = scoped_clauses[0]
        if target_group and groups(original_scope) and target_group.isdisjoint(groups(original_scope)):
            raise ClaimDiagnostic("scope_mismatch", "Original containing clause names a different group.", [witness],
                                  "Attach evidence for the claimed group and time.")
        candidates = ([(witness, item, clause) for clause in clauses(phrase) for item in quantities(clause)]
                      if not CELL.fullmatch(witness["locator"]) and not witness.get("table_id") else
                      [(witness, item, phrase) for item in validated])
        if not candidates:
            candidates = [(witness, item, phrase) for item in validated]
        cell = CELL.fullmatch(witness["locator"])
        if cell and cell[1] != "1":
            blocks = documents[witness["file"]]["blocks"]
            key = normal(blocks.get("cell:R1C1", {}).get("text", ""))
            label = blocks.get("cell:R" + cell[1] + "C1", {}).get("text", "")
            if key in {"group", "arm", "cohort", "sensor", "channel"} and label and target_group:
                if not ({normal(label)} | groups(label)) & target_group:
                    raise ClaimDiagnostic("table_group_mismatch", f"Table row {label!r} is outside the named group.",
                                          [witness], "Bind the correct row and link its label.")
        for entry in candidates:
            names = groups(entry[2])
            if target_group and names and names.isdisjoint(target_group):
                continue
            if not CELL.fullmatch(witness["locator"]):
                header_context = row["qualifiers"].get("endpoint") or row["qualifiers"].get("metric")
                if header_context and len(candidates) > 1 and not set(tokens(header_context)) & set(tokens(entry[2])):
                    continue
            entries.append(entry)
    return entries


def check_frequencies(row):
    table = row["table_selection"]
    pairs = list(GROUP_RATE.finditer(row["statement"]))
    if not pairs:
        return
    wording = normal(row["statement"] + " " + str(row["qualifiers"]))
    field = "equal_strata_rate" if "equal" in wording else "rate" if "pooled" in wording else None
    if not field:
        raise ClaimDiagnostic("table_rate_scope", "Specify pooled or equal-stratum rates.", row["evidence"],
                              "Name the aggregation in the statement and qualifiers.", material=True)
    for pair in pairs:
        key = pair["group"]
        if key not in table["groups"]:
            raise ClaimDiagnostic("table_group_mismatch", f"Group {key!r} is absent from the selected table.", row["evidence"])
        cited = number(pair["amount"])
        places = Decimal(1).scaleb(cited.as_tuple().exponent)
        actual = (dec(table["groups"][key][field]) * 100).quantize(places)
        if actual != cited:
            raise ClaimDiagnostic("table_rate_mismatch", f"{key} {field} recomputes to {actual}%, draft says {cited}%.", row["evidence"])


def check_quantities(row, documents):
    if "table_selection" in row:
        check_frequencies(row)
        return []
    if "derivation" in row:
        return []
    desired = target_quantities(row)
    if not desired:
        return []
    if "measurement" in row:
        requested = Quantity(dec(row["measurement"]["value"]), row["measurement"]["unit"], "exact", None, "")
        if not any(equivalent(requested, q) for q in desired):
            raise ClaimDiagnostic("measurement_render_mismatch", "Structured and written quantities disagree.", row["evidence"])
    supports = [e for e in row["evidence"] if e["role"] == "support"]
    possible = scoped_values(row, supports, documents)
    if not possible and "measurement" in row:
        # An explicit scalar may use a same-column header or an otherwise unsupported unit.
        return []
    if not possible:
        if any("region" in e for e in supports):
            return []
        if any(COMPLEX.search(text(w)) for w in supports):
            message = "Complex reported interval needs exact operands and statistical context."
        else:
            message = "No comparable quantity found within the supporting anchors."
        raise ClaimDiagnostic("quantity_unresolved", message, supports,
                              "Narrow the exact quote or attach audited operands and the matching group, header and time.",
                              material=True)
    written = quantities(row["statement"])
    # Distinct conditions, sample sizes and other contextual quantities may appear in the statement.
    matches = []
    for target in desired:
        if not any(equivalent(q, target) for q in written):
            raise ClaimDiagnostic("statement_quantity_mismatch", "Object and statement express different quantities.", supports)
        dimension = (SCALE | MORE_SCALES).get(target.unit, (target.unit,))[0]
        comparable = [entry for entry in possible
                      if (SCALE | MORE_SCALES).get(entry[1].unit, (entry[1].unit,))[0] == dimension]
        relevant = comparable or possible
        target_written = [(ev, original, clause) for ev, original, clause in relevant if equivalent(original, target)]
        unique = {(ev["id"], original.original) for ev, original, _ in target_written}
        if not target_written:
            if len({(v.value, v.unit, v.operator, v.other) for _, v, _ in relevant}) == 1 or any(
                    same_amount(v, target) for _, v, _ in relevant):
                raise ClaimDiagnostic("quantity_mismatch", f"{target.original!r} disagrees with "
                                      + ", ".join(dict.fromkeys(v.original for _, v, _ in relevant)) + ".", supports,
                                      "Match the original sign, unit, magnitude and statistical expression.")
            raise ClaimDiagnostic("quantity_ambiguous", f"Cannot uniquely align {target.original!r} among the cited values.",
                                  supports, "Attach the original subgroup/column/time and the exact quantity or derivation.", material=True)
        if (len(unique) != 1 or
                len({(v.value, v.unit, v.operator, v.other) for _, v, _ in relevant}) > len(desired)) and "measurement" not in row:
            raise ClaimDiagnostic("quantity_ambiguous", "Several quantities or repeated values remain in scope.", supports,
                                  "Use an exact scalar quote tied to the correct group, endpoint and time, with a comparand if needed.",
                                  material=True)
        for ev, original, _ in target_written[:1]:
            original_record = original.as_dict()
            if original.original not in text(ev) and CELL.fullmatch(ev["locator"]):
                original_record["original"] = text(ev)
            record = {"source": original_record, "claim": target.as_dict(), "evidence_id": ev["id"],
                      "mode": "explicit" if "measurement" in row else "located_source_expression",
                      "converted": original.unit != target.unit}
            if CELL.fullmatch(ev["locator"]):
                header = "cell:R1C" + CELL.fullmatch(ev["locator"])[2]
                record["header"] = header
            matches.append(record)
    return matches
