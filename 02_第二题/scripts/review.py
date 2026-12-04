"""Audit structural alignment and evidence-sensitive features of a translation."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from common import nonempty, read_json, require, validate_glossary, validate_inventory, write_json, write_text
from links import compare, literals
from term_review import audit_terms, matches, quote_span, sentences


STATUSES = {"translated", "partial", "unreadable", "retained"}
MANUAL = {"semantic_signal", "quantity_alignment"}
FORMULA = re.compile(r"(?<!\\)(?:\$\$.+?\$\$|\$(?!\$)[^\n$]+?\$|\\\(.+?\\\)|\\\[.+?\\\]|\\begin\{(?:equation|align)\*?\}.+?\\end\{(?:equation|align)\*?\})", re.S)
CITATION = re.compile(r"(?<!\!)\[\s*\d+[a-z]?(?:\s*[,;，、–—-]\s*\d+[a-z]?)*\s*\](?!\()")
LABEL = re.compile(r"(?:(?P<en>fig(?:ure)?|table|eq(?:uation)?)\.?\s*|(?P<cn>公式|方程|图|表)\s*)[(（]?(?P<n>[A-Z]?\d+(?:[.-]\d+)*[a-z]?)[)）]?", re.I)
LABEL_TYPES = {"fig": "figure", "figure": "figure", "图": "figure",
               "table": "table", "表": "table", "eq": "equation",
               "equation": "equation", "公式": "equation", "方程": "equation"}
SCALAR = r"[+\-−±]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+|\.[0-9]+)(?:\.[0-9]+)?(?:[eE][+\-−]?[0-9]+)?(?:\s*[×x]\s*10\s*\^\s*[+\-−]?[0-9]+)?"
UNIT = r"(?:%|％|°[CF]|℃|℉|(?:µ|μ|u|n|m|c|k|M|G)?(?:Hz|Pa|mol|eV|W|V|A|s|m|g|L|J|F|Ω)|K|rpm|h|min|dB|days?|hours?|minutes?|seconds?|ms|kg|毫秒|秒|摄氏度|千赫|兆赫|毫米|微米|纳米)"
UNIT_EXP = r"(?:\^?[+\-−]?[0-9]+|[²³])?"
QUANTITY = re.compile(r"(?<![A-Za-z0-9_])(" + SCALAR + r"(?:\s*(?:–|—|~|～|±|-(?=[0-9])|to\b|至)\s*" +
                      SCALAR + r")?)(?:[ \t\u00a0\u202f]*(" + UNIT + UNIT_EXP +
                      r"(?:[·/]" + UNIT + UNIT_EXP + r")?)(?![A-Za-z0-9_]))?(?![A-Za-z0-9_]|[.,][0-9])")
SIGNALS = {
    "negation": (r"\b(?:no|not|never|neither|without|cannot)\b|n[’']t\b", r"未|无|不|并非|没有|不能|从未"),
    "uncertainty": (r"\b(?:may|might|could|possibly|suggests?|likely|probably|appears?)\b", r"可能|或许|提示|似乎|有望|推测"),
    "restriction": (r"\b(?:only|unless|at most|at least|provided that|limited to)\b", r"仅|只|除非|至多|至少|不超过|不少于|限于"),
}
UNIT_FORMS = {"％": "%", "℃": "°C", "℉": "°F", "毫秒": "ms", "秒": "s",
              "摄氏度": "°C", "千赫": "kHz", "兆赫": "MHz",
              "毫米": "mm", "微米": "μm", "纳米": "nm",
              "second": "s", "seconds": "s", "min": "min", "minute": "min", "minutes": "min",
              "hour": "h", "hours": "h", "day": "day", "days": "day"}


def validate_record(record, block=None):
    require(isinstance(record, dict) and nonempty(record.get("id")), "Translation needs an id")
    key = record["id"]
    status = record.get("status", "translated")
    text = record.get("text")
    note = record.get("note", "")
    require(isinstance(status, str) and status in STATUSES and isinstance(text, str) and isinstance(note, str),
            f"{key}: invalid status, text or note")
    require((not text.strip() if status == "unreadable" else bool(text.strip())) and
            (status == "translated" or nonempty(note)), f"{key}: text or reason does not fit {status}")
    require(status != "retained" or block is None or text == block["source"],
            f"{key}: retained text must exactly match the original")
    if block is not None:
        for field, original in (("source", block["source"]), ("original", block["source"]),
                                ("anchor", block["anchor"]), ("locator", block["anchor"]),
                                ("pages", block.get("pages"))):
            require(field not in record or record[field] == original, f"{key}: {field} drift")
        require(block["source"].strip() or status == "unreadable",
                f"{key}: confirm text in the inventory before translating a blank original")
    term_links, checks = record.get("term_links", []), record.get("review_notes", [])
    require(isinstance(term_links, list) and isinstance(checks, list), f"{key}: invalid evidence arrays")
    for item in term_links:
        require(isinstance(item, dict) and item.get("kind") in ("merge", "ellipsis", "reorder") and
                all(nonempty(item.get(field)) for field in ("term", "quote", "reason")) and
                all(type(item.get(field)) is int and item[field] > 0
                    for field in ("source_sentence", "occurrence", "target_sentence")), f"{key}: invalid term link")
    for item in checks:
        require(isinstance(item, dict) and item.get("code") in tuple(MANUAL) and
                all(nonempty(item.get(field)) for field in ("source_quote", "target_quote", "reason")),
                f"{key}: invalid review note")
    return {"id": key, "text": text, "status": status, "note": note,
            "term_links": term_links, "review_notes": checks}


def mask(text, spans):
    result = list(text)
    for start, stop in spans:
        result[start:stop] = " " * (stop - start)
    return "".join(result)


def quantities(text):
    for match in QUANTITY.finditer(text):
        number, unit = match.groups()
        number = re.sub(r"\s+", "", number).replace("−", "-")
        number = re.sub(r"[–—~～至]|to", "-", number)
        unit = (unit or "").replace("µ", "μ")
        yield number + (" " + UNIT_FORMS.get(unit, unit) if unit else "")


def tokens(text, protected):
    remaining = mask(text, [(start, end) for _, _, start, end in literals(text, protected)])
    groups = {}
    for key, pattern in (("formula", FORMULA), ("citation", CITATION), ("label", LABEL)):
        hits = list(pattern.finditer(remaining))
        if key == "label":
            groups[key] = [LABEL_TYPES[(m["en"] or m["cn"]).lower()] + " " + m["n"] for m in hits]
        elif key == "citation":
            punctuation = str.maketrans("，、–—", ",,--")
            groups[key] = [re.sub(r"\s+", "", m.group()).translate(punctuation) for m in hits]
        else:
            groups[key] = [m.group() for m in hits]
        remaining = mask(remaining, [m.span() for m in hits])
    groups["quantity"] = list(quantities(remaining))
    return groups, remaining


def clause_bindings(text, labels, protected):
    _, remaining = tokens(text, protected)
    bindings = Counter()
    ambiguous = []
    for sentence in sentences(remaining):
        for clause in re.split(r"[,，;；:：](?![0-9])|\b(?:whereas|while|versus)\b|而(?=[\u3400-\u9fff])", sentence):
            groups = {key for key, words, sensitive in labels if matches(clause, words, sensitive)}
            values = list(quantities(clause))
            if len(groups) == len(values) == 1:
                bindings[next(iter(groups)), values[0]] += 1
            elif groups and values:
                ambiguous.append({"clause": clause.strip(), "groups": sorted(groups), "quantities": values})
    return bindings, ambiguous


def deltas(code, source, target):
    left, right = Counter(source), Counter(target)
    return [{"code": code, "value": token, "source_count": left[token], "target_count": right[token]}
            for token in sorted(left.keys() | right.keys()) if left[token] != right[token]]


def assess(block, record, glossary):
    source, target = block["source"], record["text"]
    protected = set(block.get("protected", []))
    findings, term_rows = [], []
    for token in sorted(protected):
        left, right = source.count(token), target.count(token)
        if not left or (record["status"] != "unreadable" and left != right):
            findings.append({"code": "protected_absent" if not left else "protected_mismatch",
                             "value": token, "source_count": left, "target_count": right})
    if record["status"] in {"unreadable", "retained"}:
        return findings, term_rows
    findings.extend({"code": "link_mismatch", **item} for item in compare(source, target, protected))
    extracted_source, source_content = tokens(source, protected)
    extracted_target, target_content = tokens(target, protected)
    for kind in extracted_source:
        findings.extend(deltas(kind + "_mismatch", extracted_source[kind], extracted_target[kind]))
    term_rows, term_issues = audit_terms(block, target, glossary, record["term_links"])
    findings.extend(term_issues)
    comparisons = [item for item in glossary if item.get("bind_quantity") and
                   (not item.get("ids") or block["id"] in item["ids"])]
    if comparisons:
        left, left_ambiguous = clause_bindings(source, [
            (item["source"], [item["source"]], item.get("case_sensitive", False)) for item in comparisons], protected)
        right, right_ambiguous = clause_bindings(target, [
            (item["source"], [item["target"], *item.get("aliases", [])], item.get("case_sensitive", False))
            for item in comparisons], protected)
        if left_ambiguous or right_ambiguous or (left.keys() != right.keys() and
                {group for group, _ in left} != {group for group, _ in right}):
            findings.append({"code": "quantity_alignment", "source_clauses": left_ambiguous,
                             "target_clauses": right_ambiguous,
                             "source_pairs": list(left.elements()), "target_pairs": list(right.elements())})
        if not left_ambiguous and not right_ambiguous and {group for group, _ in left} == {group for group, _ in right}:
            findings.extend({"code": "quantity_binding", "group": group, "value": value,
                             "source_count": left[group, value], "target_count": right[group, value]}
                            for group, value in sorted(left.keys() | right.keys())
                            if left[group, value] != right[group, value])
    differences = []
    for label, (latin, chinese) in SIGNALS.items():
        expression = latin + "|" + chinese
        src = [m.group() for m in re.finditer(expression, source_content, re.I)]
        dst = [m.group() for m in re.finditer(expression, target_content, re.I)]
        if len(src) != len(dst):
            differences.append({"signal": label, "source": src, "target": dst})
    if differences:
        findings.append({"code": "semantic_signal", "signals": differences})
    for evidence in record["review_notes"]:
        matching = [item for item in findings if item["code"] == evidence["code"] and "resolution" not in item]
        if matching and quote_span(source, evidence["source_quote"]) and quote_span(target, evidence["target_quote"]):
            matching[0]["resolution"] = evidence
        else:
            findings.append({"code": "review_note_invalid", "note": evidence})
    return findings, term_rows


def audit(inventory, translations, glossary):
    validate_inventory(inventory)
    blocks = {item["id"]: item for item in inventory["blocks"]}
    validate_glossary(glossary, set(blocks))
    require(isinstance(translations, list), "Translations must be an array")
    order = {key: position for position, key in enumerate(blocks)}
    records, issues, rows, alignment = {}, [], [], []
    last = -1
    for item in translations:
        try:
            record = validate_record(item)
            key = record["id"]
            if key in records:
                issues.append({"id": key, "code": "duplicate_id"})
            elif key not in blocks:
                issues.append({"id": key, "code": "unknown_id"})
            else:
                record = validate_record(item, blocks[key])
                if order[key] < last:
                    issues.append({"id": key, "code": "out_of_order"})
                last = max(last, order[key])
                records[key] = record
        except ValueError as exc:
            key = item.get("id") if isinstance(item, dict) else None
            issues.append({"id": key if isinstance(key, str) else None, "code": "invalid_record", "detail": str(exc)})
    for key, block in blocks.items():
        record = records.get(key, {})
        status = record.get("status", "pending")
        alignment.append({**block, "translation": record.get("text", ""), "status": status,
                          "note": record.get("note", ""), "term_links": record.get("term_links", []),
                          "review_notes": record.get("review_notes", [])})
        if status in ("pending", "partial", "unreadable"):
            issues.append({"id": key, "code": "missing_translation" if status == "pending" else status})
        if block.get("source_issue"):
            issues.append({"id": key, "code": "source_issue", "detail": block["source_issue"]})
        if record:
            findings, term_rows = assess(block, record, glossary)
            issues.extend({"id": key, **item} for item in findings)
            rows.extend(term_rows)
    unresolved = [item for item in issues if "resolution" not in item]
    complete = sum(row["status"] in {"translated", "retained"} for row in alignment)
    result = {"blocks": len(blocks), "complete_blocks": complete, "structural_coverage": complete / len(blocks) if blocks else 0,
              "status_counts": dict(Counter(row["status"] for row in alignment)),
              "inventory_warnings": inventory.get("warnings", []),
              "issues": issues, "unresolved_count": len(unresolved), "term_occurrences": rows}
    return result, alignment


def write_review(out, report, alignment):
    write_json(out / "audit.json", report)
    write_text(out / "alignment.jsonl", "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in alignment))
    sections = ["# Bilingual review\n"]
    for row in alignment:
        sections.extend([f"## {row['id']} · {row['anchor']}\n", "### Original\n", row["source"] + "\n",
                         "### Translation\n", (row["translation"] or f"[{row['status']}]") + "\n"])
        for label, field in (("Note", "note"), ("Source issue", "source_issue")):
            if row.get(field):
                sections.append(f"{label} — {row[field]}\n")
    write_text(out / "bilingual.md", "\n".join(sections))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("translations", type=Path)
    parser.add_argument("--glossary", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        report, alignment = audit(read_json(args.inventory), read_json(args.translations),
                                  read_json(args.glossary) if args.glossary else [])
        write_review(args.out, report, alignment)
    except (ValueError, OSError) as exc:
        print(f"review: {exc}", file=sys.stderr)
        return 2
    print(f"{report['complete_blocks']}/{report['blocks']} covered, {report['unresolved_count']} unresolved")
    return 1 if report["unresolved_count"] or report["inventory_warnings"] or not alignment else 0


if __name__ == "__main__":
    sys.exit(main())
