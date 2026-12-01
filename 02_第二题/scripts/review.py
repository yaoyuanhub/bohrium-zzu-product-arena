"""Check independently recorded source and translation rows; write audit.json and bilingual.md."""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from term_review import term_review

NUMBER = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?"
NUMBERS = re.compile(NUMBER)
UNIT = r"(?:[kMGTmunpµμ]?Hz|[kMmunpµμ]?(?:V|A|W|J|Pa|m|s|g|L|F)|mol|dB|K|°C|%)"
QUANTITIES = re.compile(r"(" + NUMBER + r")\s*(" + UNIT + r")(?![A-Za-zµμ])")
CITATIONS = re.compile(r"\[\s*\d+(?:\s*[,，;；–−-]\s*\d+)*\s*\]")
FORMULAS = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]|\\\((.+?)\\\)|(?<!\\)\$([^\n$]+?)(?<!\\)\$", re.S)
REFERENCES = re.compile(r"(?:(?<![A-Za-z])(Fig(?:ure)?\.?|Tab(?:le)?\.?|Eq(?:uation)?\.?)|(图|表|式))\s*[(（]?\s*(\d+[a-z]?)", re.I)
ALIASES = str.maketrans({"−": "-", "–": "-", "μ": "µ", "％": "%", "，": ",", "；": ";", "［": "[", "］": "]", "．": "."})

# These are prompts to reread the whole clause, including its subject and scope.
SEMANTIC_CUES = (
    ("possibility_remains", r"\b(?:cannot|can not|could not|cannot be|does not|do not|did not) (?:be )?(?:rule[ds]? out|excluded?)\b",
     r"(?:不能|无法|不可|难以|不能够|未能|未|不|很难)(?:完全)?排除|仍(?:然)?(?:有|存在|可能)|可能性.{0,8}(?:存在|保留)"),
    ("negative_evidence", r"\b(?:no (?:significant |detectable )?(?:increase|difference|change|evidence)|(?:did|was|were) not (?:detect|observe|show|find|increase|differ)\w*)\b",
     r"未|无|不|没有|缺乏|难以"),
    ("necessary_condition", r"\bonly (?:if|when|for|under)\b", r"只(?:有|在|适用)|仅|才|限于|必须|前提|必要条件"),
    ("association", r"\b(?:associated with|correlat(?:es?|ed) with)\b", r"相关|关联|联系|相伴|伴随"),
)


def semantic_checks(source, target):
    if not re.search(r"[\u3400-\u9fff]", target):
        return []
    findings = []
    alignment_notes = []
    for name, original, translated in SEMANTIC_CUES:
        trigger = re.search(original, source, re.I)
        if trigger and not re.search(translated, target):
            findings.append({"check": "semantic_cue", "cue": name, "source_phrase": trigger.group()})
    return findings


def marks(text):
    text = text.translate(ALIASES)
    refs = []
    for english, cjk, number in REFERENCES.findall(text):
        group = (english or cjk).lower()
        kind = "fig" if group.startswith(("f", "图")) else "eq" if group.startswith(("e", "式")) else "tab"
        refs.append(kind + ":" + number)
    math = [re.sub(r"\s+", "", next(group for group in m.groups() if group)) for m in FORMULAS.finditer(text)]
    return {
        "number": Counter(NUMBERS.findall(text)),
        "quantity_unit": Counter(a + b for a, b in QUANTITIES.findall(text)),
        "citation": Counter(re.sub(r"\s+", "", s) for s in CITATIONS.findall(text)),
        "formula": Counter(math),
        "figure_table_equation": Counter(refs),
    }


def contains(text, term, case_sensitive):
    # Latin boundaries avoid matching "rate" inside "substrate"; CJK text uses no word spaces.
    left = r"(?<![A-Za-z0-9_])" if term[0].isascii() and term[0].isalnum() else ""
    right = r"(?![A-Za-z0-9_])" if term[-1].isascii() and term[-1].isalnum() else ""
    return bool(re.search(left + re.escape(term) + right, text, 0 if case_sensitive else re.I))


def group_quantities(text, groups, target_side):
    # Only attribute a quantity when its clause contains exactly one named group and one quantity.
    pairs = {}
    parts = re.split(r"(?<!\d),|,(?!\d)|[，;；。]|\band\b|\bwhereas\b|\bwhile\b|而", text, flags=re.I)
    for part in parts:
        values = QUANTITIES.findall(part.translate(ALIASES))
        if len(values) != 1:
            continue
        names = []
        for term in groups:
            variants = [term["target"]] + term.get("aliases", []) if target_side else [term["source"]]
            if any(contains(part, form, term.get("case_sensitive", False)) for form in variants):
                names.append(term["source"])
        if len(names) == 1:
            pairs.setdefault(names[0], []).append("".join(values[0]))
    return {name: values[0] for name, values in pairs.items() if len(values) == 1}


def text_value(value):
    return isinstance(value, str) and bool(value.strip())


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_terms(path):
    terms = [] if path is None else read(path)
    if not isinstance(terms, list):
        raise ValueError("Glossary must be an array")
    for term in terms:
        if not isinstance(term, dict) or not all(text_value(term.get(k)) for k in ("source", "target")):
            raise ValueError("Each glossary entry needs a non-empty source and target")
        for key in ("aliases", "ids"):
            items = term.get(key, [])
            if not isinstance(items, list) or not all(text_value(s) for s in items):
                raise ValueError(f"Glossary {key} must be an array of non-empty strings")
        for flag in ("case_sensitive", "bind_quantity"):
            if not isinstance(term.get(flag, False), bool):
                raise ValueError(f"{flag} must be boolean")
    return terms


def compare(source, target, block_id, terms, links):
    issues = semantic_checks(source, target)
    original, translation = marks(source), marks(target)
    for kind, expected in original.items():
        observed = translation[kind]
        if expected != observed:
            issues.append({"check": kind, "missing": dict(expected - observed), "added": dict(observed - expected)})
    scoped = [t for t in terms if not t.get("ids") or block_id in t["ids"]]
    term_issues, accepted = term_review(source, target, scoped, links)
    issues.extend(term_issues)
    groups = [t for t in scoped if t.get("bind_quantity")]
    if len(groups) >= 2:
        expected = group_quantities(source, groups, False)
        observed = group_quantities(target, groups, True)
        shared = sorted(expected.keys() & observed.keys())
        if len(shared) >= 2:
            for name in shared:
                if expected[name] != observed[name]:
                    issues.append({"check": "group_quantity", "source_term": name, "expected": expected[name], "observed": observed[name]})
    return issues, accepted


def inspect(inventory, rows, terms):
    if not isinstance(inventory, dict) or not isinstance(inventory.get("blocks"), list) or not isinstance(rows, list):
        raise ValueError("Expected inventory.blocks and a translation-row array")
    warnings = inventory.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings):
        raise ValueError("Inventory warnings must be an array of strings")
    source_rows = {}
    for b in inventory["blocks"]:
        if not isinstance(b, dict) or not all(text_value(b.get(k)) for k in ("id", "source", "anchor")):
            raise ValueError("Each source block requires id, source and anchor")
        if b["id"] in source_rows:
            raise ValueError("Repeated source ID: " + b["id"])
        source_rows[b["id"]] = b
    counts = Counter()
    translated = {}
    findings = []
    alignment_notes = []
    for row in rows:
        if not isinstance(row, dict) or not text_value(row.get("id")):
            raise ValueError("Each translation row requires an ID")
        key = row["id"]
        counts[key] += 1
        translated.setdefault(key, row)
    def flag(key, kind, **details):
        findings.append({"id": key, "check": kind, **details})
    for key, count in counts.items():
        if key not in source_rows:
            flag(key, "unknown_id")
        if count > 1:
            flag(key, "duplicate_translation", count=count)
    for term in terms:
        for key in term.get("ids", []):
            if key not in source_rows:
                flag(key, "unknown_glossary_scope", source_term=term["source"])
    totals = Counter({"source_blocks": len(source_rows), "translated": 0, "partial": 0, "unreadable": 0, "missing": 0, "invalid": 0})
    lines = ["# 双语对照", ""]
    if warnings:
        lines += ["## 原文读取提示", ""] + ["- " + w for w in warnings] + [""]
    if not source_rows:
        flag("", "empty_inventory")
    for key, source in source_rows.items():
        row = translated.get(key)
        status, target, note = "missing", "", ""
        if row is None:
            flag(key, "missing_translation")
        else:
            target = row.get("text", "")
            note = row.get("note", "")
            status = row.get("status", "translated")
            if (status not in ("translated", "partial", "unreadable") or
                    not isinstance(target, str) or not isinstance(note, str) or
                    (status in ("translated", "partial") and not target.strip()) or
                    (status == "unreadable" and target.strip()) or
                    (status in ("partial", "unreadable") and not note.strip()) or counts[key] > 1):
                flag(key, "invalid_row")
                status, target, note = "invalid", "", "译段字段或标识存在冲突，见核验记录。"
            elif target:
                issues, accepted = compare(source["source"], target, key, terms, row.get("term_links", []))
                alignment_notes.extend({"id":key, **item} for item in accepted)
                for finding in issues:
                    findings.append({"id": key, **finding})
        totals[status] += 1
        lines += [f"## {key}", "", f"定位：{source['anchor']}", "", "**原文**", "", source["source"],
                  "", "**译文**", "", target or "〔待核对〕", "", f"状态：{status}", ""]
        if note:
            lines += ["译注：" + note, ""]
    requires_review = bool(findings or warnings or totals["partial"] or totals["unreadable"])
    return {"totals": dict(totals), "source_warnings": warnings, "term_alignment_notes": alignment_notes, "findings": findings, "requires_review": requires_review}, "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path)
    p.add_argument("translations", type=Path)
    p.add_argument("--glossary", type=Path)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    inputs = {path.resolve() for path in (args.inventory, args.translations, args.glossary) if path}
    audit_file, bilingual_file = args.out / "audit.json", args.out / "bilingual.md"
    if inputs.intersection({audit_file.resolve(), bilingual_file.resolve()}):
        raise ValueError("Outputs would overwrite an input file")
    audit, bilingual = inspect(read(args.inventory), read(args.translations), read_terms(args.glossary))
    args.out.mkdir(parents=True, exist_ok=True)
    bilingual_file.write_text(bilingual.rstrip() + "\n", encoding="utf-8")
    audit_file.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"requires_review": audit["requires_review"], **audit["totals"]}))
    return 1 if audit["requires_review"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        print("Input or output error: " + str(exc), file=sys.stderr)
        sys.exit(2)
