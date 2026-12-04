"""Parse measurements and compare them within their source conditions."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata

from common import Problem, exact, norm, stable_id

UNIT_NAMES = {
    "percentage-points": r"percentage\s+points?|百分点|pp(?![A-Za-z])",
    "percent": r"(?:\\)?%|percent(?:age)?(?![A-Za-z])",
    "people": r"participants?|persons?|people|patients?|individuals?|subjects?|名|人(?:数)?",
    "decibel": r"dB(?:A)?(?![A-Za-z])|分贝",
    "mmhg": r"mm\s*Hg(?![A-Za-z])|毫米汞柱",
    "bleu": r"BLEU(?:\s+points?)?(?![A-Za-z])",
    "realizations": r"reali[sz]ations?(?![A-Za-z])|次实现",
}
UNITS = r"(?:" + "|".join(UNIT_NAMES.values()) + ")"
NUMBER = r"[+\-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
SUFFIX = re.compile(rf"\s*({UNITS})", re.I)
PREFIX = re.compile(r"(?i)(百分之|BLEU(?:\s+(?:of|score))?\s*[:=]?\s*)$")
VALUES = re.compile(rf"(?<![A-Za-z0-9_./]){NUMBER}(?!\d|\.\d|\s*,\s*\d{{3}}(?:,\d))")
IDENTIFIERS = re.compile(
    r"10\.\d{4,9}/[^\s>\]\}]+|"
    r"\b(?:sample|subject|patient|participant|figure|fig\.?|table|equation|ID|week|day|year|arm|group)"
    r"\s*(?:ID\s*)?[#:]?\s*\d+\b|第\s*\d+\s*(?:周|天|年|组)|\[\s*\d+(?:[\d\s,\-–]*)\]",
    re.I,
)
BREAK = re.compile(r"[;；。！？!?]+|\.(?=\s|$)|\b(?:whereas|while|but)\b|\band(?=\s+(?:group|arm|cohort)\b)|但是|然而|但|而(?=[A-Za-z\u3400-\u9fff])", re.I)
METRIC_NAMES = {
    "recovery": r"\brecover(?:y|ed|ies|ing)?\b|恢复(?:率)?",
    "enrollment": r"\benroll(?:ed|ment|ing)?\b|招募|入组",
    "mortality": r"\bmortality\b|\bdeaths?\b|死亡(?:率)?",
    "accuracy": r"\baccuracy\b|准确率|精度",
    "response": r"\bresponse(?: rate)?\b|应答率",
    "bloodpressure": r"\bblood pressure\b|血压",
    "noise": r"\b(?:noise|sound pressure)\b|噪声|声压",
    "bleu": r"\bBLEU\b",
}
KEYS = {"group": "arm", "arm": "arm", "cohort": "arm", "protocol": "protocol", "treatment": "protocol",
        "time": "visit", "week": "visit", "visit": "visit", "site": "site", "metric": "metric",
        "endpoint": "metric", "outcome": "metric", "denominator": "denominator",
        "statistic": "statistic", "summary": "statistic", "analysis": "statistic"}
ARM_NAMES = {"治疗": "treatment", "对照": "control", "干预": "intervention", "安慰剂": "placebo",
             "试验": "experimental", "treated": "treatment", "untreated": "control"}
ARM = (r"\b(?:group|arm|cohort)\s+([A-Z]\b|\d+\b)|([A-Z])\s*组|"
       r"\b(treatment|treated|control|intervention|placebo|experimental|untreated)"
       r"(?=[ -]+groups?\b|[ -]+arms?\b|\s+(?:and|versus|vs\.?)\s+(?:the\s+)?"
       r"(?:treatment|treated|control|intervention|placebo|experimental|untreated)\s+(?:groups?|arms?)\b)"
       r"|((?:治疗|对照|干预|安慰剂|试验))\s*组")
CONDITION_RULES = {
    "arm": ARM,
    "visit": r"\b(?:week|day|month|year)\s*\d+|\b\d+\s+(?:weeks|days|months|years)\b|第\s*\d+\s*(?:周|天|月|年)|\bbaseline\b|基线",
    "protocol": r"\b(?:uncovered|covered)\b|未覆盖组?|覆盖组?",
    "denominator": r"\b(?:n|denominator)\s*=\s*[1-9][\d,]*|分母\s*[为=:：]\s*[1-9][\d,]*",
    "statistic": r"\b(?:median|mean|intention.to.treat|per.protocol|adjusted|unadjusted)\b|中位数|均值|意向治疗|调整后|未调整",
}
PARALLEL = re.compile(r"\brespectively\b|分别", re.I)


def mapped(text):
    chars, indices = [], []
    for i, char in enumerate(text):
        replacement = unicodedata.normalize("NFKC", char).replace("−", "-")
        chars.append(replacement)
        indices.extend([i] * len(replacement))
    return "".join(chars), indices


def unit_name(text):
    normalized, _ = mapped(str(text))
    normalized = normalized.strip()
    if normalized == "百分之":
        return "percent"
    for name, pattern in UNIT_NAMES.items():
        if re.fullmatch(pattern, normalized, re.I):
            return name
    return None


def header_units(text):
    normalized, _ = mapped(str(text or ""))
    return {name for name, pattern in UNIT_NAMES.items() if re.search(pattern, normalized, re.I)}


def clauses(text):
    start = 0
    for match in BREAK.finditer(text):
        before = text[max(0, match.start()-15):match.end()]
        if re.search(r"(?:\bet al|\be\.g|\bi\.e|\bFig|\bDr)\.$", before, re.I):
            continue
        yield start, text[start:match.start()]
        start = match.end()
    yield start, text[start:]


def measurements(text, fallback=None, allow_bare=False):
    original = str(text)
    normalized, offsets = mapped(original)
    identifiers = [m.span() for m in IDENTIFIERS.finditer(normalized)]
    results = []
    for match in VALUES.finditer(normalized):
        left, right = match.span()
        if any(left < b and right > a for a, b in identifiers):
            continue
        if re.search(r"\d[.,]$", normalized[:left]) or re.match(r"[.,]\d", normalized[right:]):
            continue
        suffix = SUFFIX.match(normalized, right)
        prior = PREFIX.search(normalized[max(0, left-35):left])
        unit = unit_name(suffix[1]) if suffix else unit_name("BLEU" if prior and "bleu" in prior[1].lower() else "百分之") if prior else None
        if not unit and right < len(normalized) and normalized[right].isascii() and normalized[right].isalnum():
            continue
        if not unit and not fallback and not allow_bare:
            continue
        raw_start = offsets[left-len(prior[1])] if prior else offsets[left]
        raw_end = offsets[(suffix.end() if suffix else right)-1] + 1
        stripped = match.group().lstrip("+-").replace(",", "")
        if re.fullmatch(r"0\d+", stripped):
            continue
        before = normalized[max(0,left-40):left]
        after = normalized[suffix.end() if suffix else right:]
        range_role = "estimate"
        if re.match(r"\s*(?:CI\b|confidence interval|置信区间)",after,re.I):
            range_role = "confidence-level"
        elif re.search(r"(?:\bCI\b|confidence interval|置信区间)[^);。]{0,35}$",before,re.I):
            range_role = "interval-bound"
        results.append({"raw": original[raw_start:raw_end], "span": [raw_start, raw_end], "statistical_role": range_role,
                        "value": str(Decimal(match.group().replace(",", ""))),
                        "unit": unit or (fallback["unit"] if fallback else None),
                        "unit_source": {"origin": "value", "span": [raw_start, raw_end]} if unit else fallback})
    return results


def canonical_condition(key, value):
    value = str(value)
    folded, _ = mapped(value)
    if key == "visit":
        reverse = re.search(r"(?i)\b(\d+)\s+(week|day|month|year)s?\b", folded)
        if reverse:
            return reverse[2].casefold()+reverse[1]
        if folded == "基线":
            return "baseline"
        match = re.search(r"(?i)\b(week|day|month|year)\s*(\d+)|第?\s*(\d+)\s*(周|天|月|年)", folded)
        if match:
            english, n1, n2, chinese = match.groups()
            return (english.lower() if english else {"周": "week", "天": "day", "月": "month", "年": "year"}[chinese]) + (n1 or n2)
    if key == "arm":
        folded = re.sub(r"(?i)\b(?:group|arm|cohort)\s+|\s+(?:group|arm|cohort)$|组$", "", folded).strip().casefold()
        folded = ARM_NAMES.get(folded, folded)
    if key == "denominator":
        digits = re.search(r"[\d,]+", folded)
        return digits[0].replace(",", "") if digits else norm(folded)
    if key == "statistic":
        folded = {"中位数": "median", "均值": "mean", "意向治疗": "intention-to-treat",
                  "调整后": "adjusted", "未调整": "unadjusted"}.get(folded, folded)
    if key == "protocol":
        folded = {"覆盖组": "covered", "未覆盖组": "uncovered", "覆盖": "covered", "未覆盖": "uncovered"}.get(folded, folded)
    if key == "metric":
        for metric, rule in METRIC_NAMES.items():
            if re.search(rule, folded, re.I):
                return metric
    return norm(folded)


def condition_hits(text, aliases=None):
    observed = {}
    folded, offsets = mapped(text)

    def add(key, match, value, method="literal"):
        start, end = offsets[match.start()], offsets[match.end()-1]+1
        item = {"value": value, "raw": text[start:end], "span": [start,end], "rule": method}
        if item not in observed.setdefault(key, []):
            observed[key].append(item)

    for key, pattern in CONDITION_RULES.items():
        for match in re.finditer(pattern, folded, re.I):
            raw = next((piece for piece in match.groups() if piece), match[0])
            if key == "arm" and raw.casefold() in {"a", "b"} and match[0].strip().casefold() == "group a" and raw == "a":
                continue
            add(key, match, canonical_condition(key, raw))
    for metric, pattern in METRIC_NAMES.items():
        for match in re.finditer(pattern, folded, re.I):
            add("metric", match, metric)
    for key, terms in (aliases or {}).items():
        role = KEYS.get(key, key)
        for literal, value in terms.items():
            label, _ = mapped(literal)
            if not label.strip():
                continue
            pattern = re.escape(label)
            if label[0].isascii() and label[0].isalnum():
                pattern = r"(?<![\w-])" + pattern
            if label[-1].isascii() and label[-1].isalnum():
                pattern += r"(?![\w-])"
            for match in re.finditer(pattern, folded, re.I):
                add(role, match, canonical_condition(role, value), "case-confirmed-alias")
    for key, entries in observed.items():
        aliases_at = [entry for entry in entries if entry["rule"] == "case-confirmed-alias"]
        observed[key] = sorted([entry for entry in entries if entry in aliases_at or not any(
            entry["span"][0] < alias["span"][1] and entry["span"][1] > alias["span"][0] for alias in aliases_at)],
            key=lambda entry: entry["span"])
    return observed


def values_of(anchors):
    return {key: sorted({row["value"] for row in rows}) for key, rows in sorted(anchors.items()) if rows}


def qualifiers(text, aliases=None):
    return {key: set(values) for key, values in values_of(condition_hits(text, aliases)).items()}


def observed_text(text, aliases=None):
    """Bind each value to the conditions governing its parallel or local phrase."""
    found = measurements(text)
    anchors = condition_hits(text, aliases)
    count = len(found)
    if not count:
        return []
    groups = [{} for _ in found]
    parallel = bool(PARALLEL.search(text))
    uncertain = parallel and not any(len({m["value"] for m in rows}) > 1 for key, rows in anchors.items()
                                     if key in {"arm","visit","protocol","site","metric"})
    for key, rows in anchors.items():
        distinct = {row["value"] for row in rows}
        if len(distinct) == 1:
            # A single local time after the last of several results does not
            # establish the time of the earlier results.
            if key in {"visit","arm","protocol","site"} and count > 1 and not parallel and rows[0]["span"][0] > found[0]["span"][1]:
                local = next((i for i in range(count-1, -1, -1) if found[i]["span"][1] <= rows[0]["span"][0]), None)
                if local is not None:
                    groups[local][key] = rows
            else:
                for conditions in groups:
                    conditions[key] = rows
            continue
        if parallel and len(rows) == count and (rows[-1]["span"][1] <= found[0]["span"][0] or
                                                  rows[0]["span"][0] >= found[-1]["span"][1]):
            chosen = [[row] for row in rows]
        else:
            candidates = []
            for forward in (True,False):
                candidate = []
                for i, measurement in enumerate(found):
                    j = i-1 if forward else i+1
                    if forward:
                        left = found[j]["span"][1] if j >= 0 else 0
                        right = measurement["span"][0]
                    else:
                        left = measurement["span"][1]
                        right = found[j]["span"][0] if j < count else len(text)
                    candidate.append([row for row in rows if left <= row["span"][0] and row["span"][1] <= right])
                if len(rows) == count and all(len(items) == 1 for items in candidate) and candidate not in candidates:
                    candidates.append(candidate)
            if len(candidates) != 1 or parallel:
                uncertain = True
                continue
            chosen = candidates[0]
        for conditions, selected in zip(groups,chosen):
            conditions[key] = selected
    return [{**measurement, "condition_anchors": conditions, "conditions": values_of(conditions),
             "binding_rule": "ambiguous" if uncertain else "parallel-order" if parallel else "clause-anchors"}
            for measurement, conditions in zip(found,groups)]


def structured_conditions(proof):
    result = {}
    for key, value in proof.get("record_fields", proof.get("where", {})).items():
        kind = KEYS.get(key.casefold(), key.casefold())
        if kind == "visit" and key.casefold() == "week" and str(value).isdecimal():
            value = "week " + str(value)
        if value is not None and key != proof.get("field"):
            result.setdefault(kind, set()).add(canonical_condition(kind, value))
    field = proof.get("field")
    if field:
        metric = qualifiers(field.replace("_", " ")).get("metric")
        if metric:
            result.setdefault("metric", set()).update(metric)
        elif "metric" not in result:
            result["metric"] = {canonical_condition("metric", field)}
    return result


def record_anchors(proof):
    anchors = {}
    for key, raw in proof.get("record_fields", proof.get("where", {})).items():
        if raw is None or key == proof["field"] or key.casefold() in {"unit","units"} or key.endswith("_unit"):
            continue
        role = KEYS.get(key.casefold(), key.casefold())
        value = "week " + str(raw) if key.casefold() == "week" and str(raw).isdecimal() else raw
        anchors.setdefault(role, []).append({"value": canonical_condition(role,value), "raw": raw,
                                              "locator": proof.get("record_locators", {}).get(key)})
    if "metric" not in anchors:
        field = proof["field"].replace("_", " ")
        anchors["metric"] = [{"value": canonical_condition("metric",field), "raw": proof["field"],
                              "locator": proof["locator"], "rule": "field-header"}]
    return anchors


def seal_observation(proof, row, locator):
    anchors = row.get("condition_anchors", {})
    return {**row, "source_id": proof["source_id"], "locator": locator,
            "obs_id": stable_id("obs", proof["source_id"], locator, row["raw"], row["unit"]),
            "condition_anchors": anchors, "conditions": values_of(anchors)}


def anchored_text(proof, row, start):
    location = {"page": proof["page"], "box": proof.get("box"), "card": proof["card"], **proof["locator"]}
    context = proof["context"]

    def position(span):
        left, right = (start + offset for offset in span)
        located = {**location, "span": [proof["card_start"] + left, proof["card_start"] + right]}
        if "line" in location:
            located["line"] += context.count("\n", 0, left)
        return located

    for anchors in row["condition_anchors"].values():
        for anchor in anchors:
            anchor["locator"] = position(anchor["span"])
    return position(row["span"])


def anchor_select(proof, row):
    for key, selector in proof.get("condition_selectors", {}).items():
        role = KEYS.get(key.casefold(), key.casefold())
        if isinstance(selector,str):
            selector = {"quote":selector}
        raw = selector.get("quote", selector.get("exact"))
        start, end = exact(proof["context"], raw, selector)
        absolute = [proof["card_start"]+start, proof["card_start"]+end]
        found = [a for a in row["condition_anchors"].get(role, [])
                 if absolute[0] <= a["locator"]["span"][0] and a["locator"]["span"][1] <= absolute[1]]
        if len({a["value"] for a in found}) != 1 or "value" in selector and found[0]["value"] != canonical_condition(role,selector["value"]):
            return False
        row["condition_anchors"][role] = found
    return True


def proof_measurements(proof, aliases=None):
    source = proof.get("value", proof.get("quote", ""))
    terms = proof.get("same_clause", [])
    if "field" in proof:
        names = proof["field"].replace("_", " ")
        explicit = proof.get("record_fields", {})
        anchors = record_anchors(proof)
        unit_field = next((key for key in ("unit", "units", f"{proof['field']}_unit") if key in explicit), None)
        label = explicit[unit_field] if unit_field else names
        evidence = {"origin": "record-unit" if unit_field else "field-name", "raw": label,
                    "locator": proof.get("record_locators", {}).get(unit_field) or proof.get("locator")}
        values = bound_values(source, values_of(anchors), label, evidence, terms)
        return [seal_observation(proof, {**v, "condition_anchors": anchors, "binding_rule": "same-record"},
                                 {"field":proof["field"],"position":proof["locator"],"span":v["span"]})
                for v in values]
    if "cell" in proof:
        header = proof["column_label"] or ""
        row = proof["row_label"] or ""
        caption = proof.get("caption", "")
        anchors = {}
        inputs = [(row, proof.get("row_header") or {})]
        inputs += [(str(head["raw"] or ""), head) for head in proof.get("column_headers",[])]
        for fragment, position in inputs:
            for key, hits in condition_hits(fragment,aliases).items():
                anchors.setdefault(key, []).extend({**hit,"locator":position} for hit in hits)
        for key, hits in condition_hits(caption,aliases).items():
            if len({m["value"] for m in hits}) == 1 and proof.get("caption_box"):
                anchors.setdefault(key,[{**hit,"locator":{"box":proof["caption_box"],"role":"caption"}} for hit in hits])
        col_number = proof["cell"]["column"]
        notes = proof.get("table_note", "")
        # General unit notes apply only when phrased as covering every value. Use an
        # explicit column/header mention for column-specific notes.
        titled_note = [line for line in notes.splitlines()
                       if re.search(rf"\bcol(?:umn)?\.?\s+{col_number}(?!\d)", line, re.I)
                       or header and len(norm(header)) >= 5 and norm(header) in norm(line)
                       or re.search(r"(?i)\ball (?:values|entries) (?:are |in )|所有(?:数值|值)", line)]
        labels = " ".join((header, *titled_note))
        evidence = {"origin": "table-header-or-note", "raw": labels, "column": col_number,
                    "headers": proof.get("column_headers", []), "note_box": proof.get("note_box")}
        values = bound_values(source, values_of(anchors), labels, evidence, terms)
        return [seal_observation(proof, {**v,"condition_anchors":anchors,"binding_rule":"same-cell"},
                                 {"page":proof["page"],"cell":proof["cell"],"box":proof.get("box"),"span":v["span"]})
                for v in values]
    output = []
    window = proof.get("quote_offset", 0)
    end = window + len(str(source))
    for start, text in clauses(proof.get("context", str(source))):
        if not all(norm(term) in norm(text) for term in terms):
            continue
        for measurement in observed_text(text, aliases):
            observed_start, observed_end = (start + n for n in measurement["span"])
            if window <= observed_start < observed_end <= end:
                position = anchored_text(proof, measurement, start)
                if not anchor_select(proof, measurement):
                    continue
                output.append(seal_observation(proof, {**measurement,"span":[observed_start-window,observed_end-window],
                    "clause":text,"clause_span":[start,start+len(text)]},position))
    return output


def sorted_conditions(scope):
    return {key: sorted(values) for key, values in sorted(scope.items())}


def bound_values(source, scope, labels, evidence, terms):
    observed = header_units(labels)
    if len(observed) > 1:
        raise Problem("Conflicting measurement units in the selected field or cell header")
    inherited = {**evidence, "unit": next(iter(observed))} if observed else None
    values = measurements(source, inherited, allow_bare=False)
    if inherited and any(value["unit"] != inherited["unit"] for value in values):
        raise Problem("Measurement unit conflicts with its selected field or cell header")
    if terms and not all(norm(term) in norm(" ".join((str(source), str(labels), str(scope)))) for term in terms):
        raise Problem("Selected conditions do not occur with the structured measurement")
    return [{**value, "clause": str(source), "clause_span": [0, len(str(source))],
             "conditions": sorted_conditions(scope)} for value in values]


def expected_conditions(claim_text, spec, aliases=None):
    expected = qualifiers(claim_text,aliases)
    for key, value in {**spec.get("requires",{}), **spec.get("conditions", {})}.items():
        if key in {"value","unit","statistical_role"}:
            continue
        kind = KEYS.get(key.casefold(), key.casefold())
        normalized = canonical_condition(kind, value)
        if expected.get(kind) and expected[kind] != {normalized}:
            raise Problem(f"Declared {key} conflicts with the wording of the claim")
        expected[kind] = {normalized}
    return sorted_conditions(expected)


def matching_conditions(expected, found, text=""):
    for key, values in expected.items():
        actual = found.get(key)
        if actual:
            if actual != values:
                return False
        elif key not in {"arm", "protocol", "visit", "metric", "denominator"} and all(v and v in norm(text) for v in values):
            continue
        else:
            return False
    return True


def check_direct(claim, spec, proofs, calculations, context_proofs=(), aliases=None):
    claims = []
    for start, text in clauses(claim):
        for row in observed_text(text,aliases):
            claims.append({**row,"span":[start+i for i in row["span"]]})
    required = spec.get("requires",{})
    if "value" in required or "unit" in required:
        try:
            agrees = len(claims) == 1 and ("value" not in required or Decimal(str(required["value"])) == Decimal(claims[0]["value"])) and (
                "unit" not in required or required["unit"] == claims[0]["unit"] or unit_name(required["unit"]) == claims[0]["unit"])
        except InvalidOperation as exc:
            raise Problem("Declared claim value is not a decimal") from exc
        if not agrees:
            raise Problem("Declared claim value or unit disagrees with its actual wording")
    expected = expected_conditions(claim,spec,aliases) if len(claims) <= 1 else {}
    checked = []
    if not claims:
        if (spec.get("conditions") or spec.get("requires")) and not any(matching_conditions(expected, sorted_conditions(structured_conditions(proof) if "field" in proof
                else qualifiers(proof.get("quote", ""))), proof.get("quote", "")) for proof in proofs):
            raise Problem("Selected evidence does not contain the stated conditions")
        return checked
    for claim_value in claims:
        if claim_value["binding_rule"] == "ambiguous":
            raise Problem("Claim contains measurements without a unique condition binding")
        if not expected:
            requirements = {**spec.get("requires",{}), **spec.get("conditions",{})}
            claim_expected = dict(claim_value["conditions"])
            for key, value in requirements.items():
                if key in {"value","unit","statistical_role"}:
                    continue
                role = KEYS.get(key.casefold(),key.casefold())
                truth = [canonical_condition(role,value)]
                if role in claim_expected and claim_expected[role] != truth:
                    raise Problem("Declared condition conflicts with the selected claim observation")
                claim_expected[role] = truth
        else:
            claim_expected = expected
        if any(claim_value["span"][0] >= calculated["claim_span"][0] and claim_value["span"][1] <= calculated["claim_span"][1]
               for calculated in calculations):
            continue
        matches, wrong_conditions = [], False
        for index, proof in enumerate(proofs):
            for measurement in proof["measurements"]:
                if (Decimal(measurement["value"]) != Decimal(claim_value["value"]) or measurement["unit"] != claim_value["unit"]
                        or measurement["statistical_role"] != claim_value["statistical_role"]):
                    continue
                observed = dict(measurement["conditions"])
                if measurement["binding_rule"] != "ambiguous" and matching_conditions(claim_expected, observed):
                    matches.append({"proof": index, "measurement": measurement, "conditions": observed})
                else:
                    wrong_conditions = True
        if not matches:
            if wrong_conditions:
                raise Problem(f"Selected value {claim_value['raw']} does not match the claim's group, time or metric conditions")
            raise Problem(f"Selected evidence does not contain {claim_value['raw']} with the same unit and value")
        checked.append({"claim": claim_value, "conditions": claim_expected, "witnesses": matches})
    return checked


def calculate(rule, proofs, final, conditions=None):
    if len(rule["operands"]) != 2:
        raise Problem("Calculation requires exactly a baseline and a follow-up")
    operands = []
    for role, operand in zip(("baseline", "followup"), rule["operands"]):
        index = operand["proof"]
        if type(index) is not int or not 0 <= index < len(proofs):
            raise Problem("Calculation operand has an invalid proof index")
        proof = proofs[index]
        values = proof["measurements"]
        selected = operand.get("measurement")
        if selected is not None:
            if type(selected) is not int or not 0 <= selected < len(values):
                raise Problem("Calculation operand has an invalid measurement index")
            values = [values[selected]]
        try:
            requested = Decimal(str(operand["value"]))
        except InvalidOperation as exc:
            raise Problem("Calculation operand is not a finite decimal") from exc
        if (not requested.is_finite() or len(values) != 1 or values[0]["unit"] != "percent"
                or values[0]["statistical_role"] != "estimate" or values[0]["binding_rule"] == "ambiguous"
                or Decimal(values[0]["value"]) != requested):
            raise Problem("Calculation operand must match a single selected percentage value")
        row = values[0]
        expected = conditions or {}
        comparable = {key: value for key, value in row["conditions"].items() if key != "visit"}
        scope = {key: value for key, value in expected.items() if key != "visit"}
        if not matching_conditions(scope, comparable, row["clause"]):
            raise Problem("Calculation operand has incompatible claim conditions")
        if "denominator" in operand and not matching_conditions(
                {"denominator": [canonical_condition("denominator", operand["denominator"])]}, comparable):
            raise Problem("Calculation denominator is not supported by the selected record")
        operands.append({"role": role, "proof": index, "value": row["value"], "unit": row["unit"],
                         "measurement": row, "conditions": row["conditions"],
                         "source": {key: proof[key] for key in ("file", "sha256", "locator", "page") if key in proof},
                         "population_denominator": comparable.get("denominator")})
    first, second = (o["conditions"] for o in operands)
    if any(first.get(key) != second.get(key) for key in (set(first)|set(second)) - {"visit"}):
        raise Problem("Calculation operands use different objects, metrics or denominators")
    if first.get("visit") and first.get("visit") == second.get("visit"):
        raise Problem("Baseline and follow-up select the same visit")
    if first.get("visit") and first["visit"] != ["baseline"] and second.get("visit") == ["baseline"]:
        raise Problem("The stated follow-up is the baseline record")
    if conditions and conditions.get("visit") and second.get("visit") != conditions["visit"]:
        raise Problem("Calculation follow-up disagrees with the claim time")
    baseline, followup = (Decimal(o["value"]) for o in operands)
    delta = followup - baseline
    kind = rule["kind"]
    if kind == "relative-percent":
        if baseline == 0:
            raise Problem("Relative percentage has a zero baseline denominator")
        delta = delta / baseline * 100
        formula, denominator, expected_unit = "(followup - baseline) / baseline * 100", str(baseline), "percent"
    elif kind == "percentage-points":
        formula, denominator, expected_unit = "followup - baseline", None, "percentage-points"
    else:
        raise Problem("Unknown calculation formula")
    places = rule.get("places", 1)
    if type(places) is not int or not 0 <= places <= 8:
        raise Problem("Invalid decimal precision")
    rounded = delta.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    phrase = rule["claim_text"]
    span = exact(final, phrase, rule.get("location"))
    values = measurements(phrase)
    if len(values) != 1 or values[0]["unit"] != expected_unit:
        raise Problem("Calculation phrase has an incompatible unit")
    decrease = bool(re.search(r"decreas|reduc|declin|下降|减少|降低", phrase, re.I))
    increase = bool(re.search(r"increas|r(o|i)se|增加|增长|升高", phrase, re.I))
    if (decrease and rounded >= 0 or increase and rounded <= 0 or
            (abs(rounded) if decrease else rounded) != Decimal(values[0]["value"])):
        raise Problem("Claim phrase disagrees with computed value or direction")
    if kind == "relative-percent" and not re.search(r"relative|相对", phrase, re.I):
        raise Problem("The calculated percentage change must be identified as relative")
    return dict(rule, operands=operands, formula=formula, denominator=denominator, unit=expected_unit,
                result=str(delta), rounded=str(rounded), rounding="half-up", claim_span=list(span))
