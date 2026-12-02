"""Check a reading ledger, produce Markdown with reverse links, and check case contracts."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
from source_index import norm, read_json, write_json


def numeric_tokens(text):
    text = norm(text).replace("−", "-")
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    return re.findall(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?%?", text)


def indexed(items, kind, issues):
    result = {}
    for obj in items:
        key = obj.get("id")
        if not isinstance(key, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9._-]*", key) or key in result:
            issues.append("invalid or duplicate %s id %r" % (kind, key))
        else:
            result[key] = obj
    return result


def location(block, docs):
    doc = docs[block["doc"]]
    parts = [doc["file"], *block["section"]]
    if "pdf_page" in block:
        parts.append("PDF p.%s" % block["pdf_page"])
    if "text_segment" in block:
        parts.append("text segment %s" % block["text_segment"])
    line_kind = "L" if doc["mode"] == "source-lines" else "extraction L"
    parts.append("%s%d–%d" % (line_kind, *block["lines"]))
    return " · ".join(parts)


def check_cell(block, cell):
    """Accept an unambiguous pipe-delimited row/column intersection."""
    rows = [[norm(v) for v in line.strip().strip("|").split("|")]
            for line in block["text"].splitlines() if "|" in line]
    column, row_key, value = (norm(str(cell[k])) for k in ("column", "row", "value"))
    headers = [(i, row) for i, row in enumerate(rows) if column in row]
    if len(headers) != 1:
        return False
    i, header = headers[0]
    matches = [row for row in rows[i+1:] if row[0] == row_key and len(row) == len(header)]
    return (header.count(column) == 1 and len(matches) == 1
            and matches[0][header.index(column)] == value)


def check_ledger(idx, ledger):
    errors, review = [], []
    docs = indexed(idx["documents"], "document", errors)
    blocks = indexed(idx["blocks"], "block", errors)
    sections = indexed(ledger["sections"], "section", errors)
    claims = indexed(ledger["claims"], "claim", errors)
    seen = set()
    for sid, section in sections.items():
        if section.get("parent") and section["parent"] not in seen:
            errors.append(sid + ": parent must precede child")
        if not section.get("title") or not section.get("role"):
            errors.append(sid + ": missing original title or argumentative role")
        seen.add(sid)
    stats = Counter()
    if not claims and not ledger.get("gaps"):
        errors.append("empty ledger without a scoped gap")
    for cid, claim in claims.items():
        if claim.get("section") not in sections or not claim.get("text") or not claim.get("field"):
            errors.append(cid + ": section, text and field required")
        state = claim.get("state", "reported")
        if state not in {"reported", "inference", "conflict"}:
            errors.append(cid + ": unknown state")
        evidence = claim.get("evidence", [])
        if not evidence or (state == "conflict" and len(evidence) < 2):
            errors.append(cid + ": missing evidence")
        quotes = []
        for ev in evidence:
            if "visual" in ev:
                if ev.get("doc") not in docs or not ev.get("visual") or not ev.get("observation"):
                    errors.append(cid + ": visual evidence needs document, locator and observation")
                else:
                    stats["visual_manual"] += 1
                    review.append(cid + ": inspect original " + str(ev["visual"]))
                continue
            block = blocks.get(ev.get("block"))
            quote = norm(ev.get("quote", ""))
            if not block or not quote or norm(block["text"]).count(quote) != 1:
                errors.append(cid + ": absent or ambiguous excerpt at " + str(ev.get("block")))
                continue
            quotes.append(quote)
            stats["verified_excerpts"] += 1
            for cell in ev.get("cells", []):
                if check_cell(block, cell):
                    stats["verified_cells"] += 1
                else:
                    errors.append(cid + ": table header/row/value mismatch at " + ev["block"])
            for value in ev.get("values", []):
                tokens = numeric_tokens(str(value))
                if len(tokens) != 1 or tokens[0] not in numeric_tokens(quote):
                    errors.append(cid + ": stated value " + str(value) + " absent from this excerpt")
        expected = set(numeric_tokens(claim["text"] + " " + claim.get("conditions", "")))
        unbound = expected.difference(numeric_tokens(" ".join(quotes)))
        if unbound:
            review.append(cid + ": numbers requiring contextual or derived-value review " + ", ".join(sorted(unbound)))
    for gap in ledger.get("gaps", []):
        if not all(gap.get(k) for k in ["field", "state", "scope", "reason", "next"]):
            errors.append("gap needs field, state, scope, reason and next")
    return {"errors": errors, "review": review, "counts": dict(stats),
            "sections": len(sections), "claims": len(claims)}


def render(idx, ledger):
    docs = {d["id"]: d for d in idx["documents"]}
    blocks = {b["id"]: b for b in idx["blocks"]}
    claims = ledger["claims"]
    lines = ["# " + ledger["title"], "", "## 论文卡", ""]
    def link(c):
        return "[" + c["id"] + "](#claim-" + c["id"] + ")"
    for field in dict.fromkeys(c["field"] for c in claims):
        lines.extend(["- **" + field + "**　" + "；".join(c["text"] + " " + link(c)
                     for c in claims if c["field"] == field)])
    lines.extend(["", "## 章节笔记", ""])
    depths = {}
    for sec in ledger["sections"]:
        depth = min(6, depths.get(sec.get("parent"), 2) + 1)
        depths[sec["id"]] = depth
        lines.extend(["#" * depth + " " + sec["title"], "", sec["role"], ""])
        for c in claims:
            if c["section"] != sec["id"]:
                continue
            lines.append('<a id="claim-' + c["id"] + '"></a>')
            lines.extend(["", "- **" + c["id"] + "**　" + c["text"] + " [" + c.get("state", "reported") + "]"])
            if c.get("conditions"):
                lines.append("  - 适用条件　" + c["conditions"])
            for ev in c["evidence"]:
                if "visual" in ev:
                    lines.append("  - " + docs[ev["doc"]]["file"] + " · " + ev["visual"] + "　" + ev["observation"])
                else:
                    b = blocks[ev["block"]]
                    lines.append("  - " + location(b, docs) + " · " + b["id"] + "　“" + ev["quote"] + "”")
            lines.append("")
    lines.extend(["## 知识点索引", ""])
    terms = {}
    for c in claims:
        for term in c.get("terms", []):
            term = norm(term).casefold()
            if term:
                terms.setdefault(term, {})[c["id"]] = c
    for term, group in sorted(terms.items()):
        lines.append("- " + term + "　" + "、".join(link(c) for c in group.values()))
    if ledger.get("gaps"):
        lines.extend(["", "## 待核与缺失", ""])
        for g in ledger["gaps"]:
            lines.append("- **{field}** [{state}]　{scope}。{reason}。后续核验：{next}".format(**g))
    return "\n".join(lines) + "\n"


def make_views(idx, ledger):
    """Assemble reusable contract fields without another model transcription."""
    docs = {d["id"]: d for d in idx["documents"]}
    blocks = {b["id"]: b for b in idx["blocks"]}
    sections = {s["id"]: dict(s, notes=[]) for s in ledger["sections"]}
    fields, terms, sources = {}, {}, {}
    for claim in ledger["claims"]:
        note = {k: v for k, v in claim.items() if k != "evidence"}
        note["sources"] = []
        for ev in claim["evidence"]:
            if "visual" in ev:
                rec = {"file": docs[ev["doc"]]["file"], "locator": ev["visual"],
                       "observation": ev["observation"], "verification": "manual"}
            else:
                b = blocks[ev["block"]]
                rec = {"file": docs[b["doc"]]["file"], "block": b["id"],
                       "locator": location(b, docs), "quote": ev["quote"]}
            key = json.dumps(rec, ensure_ascii=False, sort_keys=True)
            if key not in sources:
                sources[key] = dict(rec, id="E%03d" % (len(sources) + 1))
            note["sources"].append(sources[key]["id"])
        sections[claim["section"]]["notes"].append(note)
        fields.setdefault(claim["field"], []).append({"claim": claim["id"], "text": claim["text"]})
        for term in dict.fromkeys(norm(t).casefold() for t in claim.get("terms", [])):
            if term:
                terms.setdefault(term, []).append(claim["id"])
    return {"paper_card": {"title": ledger["title"], "fields": fields, "term_index": terms},
            "section_notes": list(sections.values()), "sources": list(sources.values()),
            "uncertainty": ledger.get("gaps", [])}


TYPES = {"array": list, "object": dict, "string": str, "integer": int, "boolean": bool,
         "number": (int, float), "null": type(None)}


def check_contract(case, result):
    errors, review = [], []
    if result.get("case_id") != case["case_id"]:
        errors.append("case_id mismatch or missing")
    contract = case.get("output_contract", {})
    def visit(rule, data, path):
        if isinstance(rule, str):
            kind = rule if rule in TYPES else None
            if kind is None:
                review.append(path + ": inspect case description")
        elif isinstance(rule, dict):
            kind = rule.get("type")
        else:
            review.append(path + ": inspect non-schema descriptor")
            return
        if isinstance(kind, str) and kind in TYPES:
            if not isinstance(data, TYPES[kind]) or (kind in {"number", "integer"} and type(data) is bool):
                errors.append(path + ": expected " + kind)
                return
        if not isinstance(rule, dict):
            return
        if "enum" in rule and data not in rule["enum"]:
            errors.append(path + ": value outside enum")
        if isinstance(data, dict):
            props = rule.get("properties", {})
            for k in rule.get("required", []):
                if k not in data:
                    errors.append(path + "." + k + ": missing")
            for k in props.keys() & data.keys():
                visit(props[k], data[k], path + "." + k)
        if isinstance(data, list) and "items" in rule:
            for i, item in enumerate(data):
                visit(rule["items"], item, "%s[%d]" % (path, i))
    if isinstance(contract, dict) and ("properties" in contract or contract.get("type") == "object" or isinstance(contract.get("required"), list)):
        visit(contract, result, "result")
    elif isinstance(contract, dict):
        for k, rule in contract.items():
            if k not in result:
                errors.append("missing " + k)
            else:
                visit(rule, result[k], k)
    else:
        review.append("interpret output_contract directly from the case")
    return {"errors": errors, "review": review}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    ledger_cmd = sub.add_parser("ledger")
    for name in ["index", "ledger", "report"]:
        ledger_cmd.add_argument(name, type=Path)
    ledger_cmd.add_argument("--markdown", type=Path)
    ledger_cmd.add_argument("--views", type=Path, help="save indexed card, notes and unique sources")
    case_cmd = sub.add_parser("contract")
    for name in ["case", "result", "report"]:
        case_cmd.add_argument(name, type=Path)
    a = p.parse_args()
    try:
        if a.cmd == "contract":
            report = check_contract(read_json(a.case), read_json(a.result))
        else:
            idx, ledger = read_json(a.index), read_json(a.ledger)
            report = check_ledger(idx, ledger)
            if not report["errors"] and a.markdown:
                a.markdown.parent.mkdir(parents=True, exist_ok=True)
                a.markdown.write_text(render(idx, ledger), encoding="utf-8")
            if not report["errors"] and a.views:
                write_json(a.views, make_views(idx, ledger))
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        report = {"errors": [str(exc)], "review": []}
    write_json(a.report, report)
    print(json.dumps(report, ensure_ascii=False))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
