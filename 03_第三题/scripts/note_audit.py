"""Check a reading ledger, produce Markdown with reverse links, and check case contracts."""
import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys
from source_index import norm, read_json, write_json
from study_views import canonical_fields, knowledge_lines, knowledge_views, references, standard_fields
from pdf_tables import cell_match


NUMBER = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
NUMBER_RE = re.compile(NUMBER)
UNIT_ALIASES = {
    "%": ("%", "percent", "per cent"), "pp": ("percentage points", "percentage point", "个百分点"),
    "kg": ("kg", "千克", "公斤"), "g": ("g", "克"), "mg": ("mg", "毫克"),
    "μg": ("μg", "ug", "微克"), "ng": ("ng", "纳克"),
    "L": ("L", "l", "升"), "mL": ("mL", "ml", "毫升"), "μL": ("μL", "μl", "uL", "微升"),
    "m": ("m", "米"), "cm": ("cm", "厘米"), "mm": ("mm", "毫米"),
    "μm": ("μm", "um", "微米"), "nm": ("nm", "纳米"), "km": ("km", "千米"),
    "s": ("s", "sec", "seconds", "second", "秒"), "ms": ("ms", "毫秒"),
    "min": ("min", "minutes", "minute", "分钟"), "h": ("h", "hours", "hour", "小时"),
    "Hz": ("Hz", "赫兹"), "kHz": ("kHz", "千赫"), "lx": ("lx", "勒克斯"),
    "°C": ("°C", "摄氏度"), "K": ("K",), "pH": ("pH",),
    "mol": ("mol",), "mmol": ("mmol",), "M": ("M",), "mM": ("mM",),
    "Pa": ("Pa",), "kPa": ("kPa",), "V": ("V",), "mV": ("mV",),
}
CANONICAL_UNIT = {alias: unit for unit, aliases in UNIT_ALIASES.items() for alias in aliases}
UNIT = "(?:" + "|".join(re.escape(a) for a in sorted(CANONICAL_UNIT, key=len, reverse=True)) + ")"
UNIT_SUFFIX = re.compile(r"\s*(" + UNIT + r")(\^?[23])?(?:\s*/\s*(" + UNIT
                         + r")(\^?[23])?)?(?![a-zA-Zμ0-9])")


def numeric_text(text):
    text = norm(text).replace("−", "-")
    return re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)


def numeric_tokens(text):
    return re.findall(NUMBER + "%?", numeric_text(text))


def quantities(text):
    """Read each magnitude and its adjacent, recognized unit from this excerpt."""
    text = numeric_text(text)
    pos = 0
    while True:
        match = NUMBER_RE.search(text, pos)
        if not match:
            return
        start = match.start()
        pos = match.end()
        suffix = UNIT_SUFFIX.match(text, pos)
        unit = None
        if suffix:
            first, power, divisor, divisor_power = suffix.groups()
            pos = suffix.end()
            # A longer compound (e.g. mg/kg/day) needs a human unit check.
            if not re.match(r"\s*[/·^]", text[pos:]):
                unit = CANONICAL_UNIT[first] + (power or "").lstrip("^")
                if divisor:
                    unit += "/" + CANONICAL_UNIT[divisor] + (divisor_power or "").lstrip("^")
        elif re.search(r"(?<![a-zA-Z])pH\s*(?:=|of|为)?\s*$", text[max(0, start - 24):start]):
            unit = "pH"
        yield Decimal(match.group()), unit


def check_unit(cid, magnitude, unit, known, errors, review, manual=False):
    options = {u for n, u in known if n == magnitude}
    if unit is None or not options:
        return
    if unit in options and len(options) == 1:
        return
    if unit not in options and None not in options and not manual:
        issues = errors
        message = f"{cid}: unit mismatch for {magnitude} {unit}; cited units: {', '.join(sorted(options))}"
    else:
        issues = review
        message = f"{cid}: confirm unit and referent for {magnitude} {unit} in its cited context"
    if message not in issues:
        issues.append(message)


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
    if block.get("pdf_label"):
        parts.append("PDF label " + block["pdf_label"])
    if block.get("printed_page"):
        parts.append("printed p." + block["printed_page"])
    if block.get("native_id"):
        parts.append("#" + block["native_id"])
    if "text_segment" in block:
        parts.append("text segment %s" % block["text_segment"])
    if "lines" in block:
        parts.append("L%d–%d" % tuple(block["lines"]))
    if "paragraph" in block:
        parts.append("block %s" % block["paragraph"])
    if "position" in block:
        parts.append("document element %s" % block["position"])
    return " · ".join(parts)


def check_cell(block, cell):
    """Accept an unambiguous pipe-delimited row/column intersection."""
    matched = cell_match(block, cell)
    if matched is not None:
        return bool(matched)
    if block.get("cells_review"):
        return False
    rows = block.get("rows")
    if rows is None:
        rows = [line.strip().strip("|").split("|")
                for line in block["text"].splitlines() if "|" in line]
    rows = [[norm(v) for v in row] for row in rows]
    if any(k in cell and cell[k] not in ("", None) for k in ("group", "sample_n", "footnote")):
        return False
    if any(k in cell and str(cell[k]) != str(block.get(k, "")) for k in ("label", "pdf_page")):
        return False
    column, row_key, value = (norm(str(cell[k])) for k in ("column", "row", "value"))
    headers = [(i, row) for i, row in enumerate(rows) if column in row]
    if len(headers) != 1:
        return False
    i, header = headers[0]
    matches = [row for row in rows[i+1:] if row[0] == row_key and len(row) == len(header)]
    unit = norm(cell.get("unit", ""))
    unit_matches = not unit or bool(re.search(r"(?<!\w)" + re.escape(unit) + r"(?!\w)", column + " " + value))
    return (unit_matches and header.count(column) == 1 and len(matches) == 1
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
        cited_quantities = []
        for ev in evidence:
            if "visual" in ev:
                if ev.get("doc") not in docs or not ev.get("visual") or not ev.get("observation"):
                    errors.append(cid + ": visual evidence needs document, locator and observation")
                else:
                    stats["visual_manual"] += 1
                    review.append(cid + ": inspect original " + str(ev["visual"]))
                    grid = ev.get("grid")
                    if grid is not None:
                        pg = grid.get("pdf_page")
                        if (type(pg) is not int or not 0 < pg <= len(docs[ev["doc"]].get("pages", []))
                                or not all(str(grid.get(k, "")).strip() for k in
                                           ("label", "group", "row", "column", "value", "unit", "footnote"))
                                or norm(str(grid.get("value", ""))) not in norm(ev["observation"])):
                            errors.append(cid + ": visual grid is missing page, group, cell, unit, note or recorded value")
                        else:
                            stats["visual_grid_manual"] += 1
                continue
            block = blocks.get(ev.get("block"))
            quote = norm(ev.get("quote", ""))
            if not block or not quote or (ev["quote"] not in block["text"] and norm(block["text"]).count(quote) != 1):
                errors.append(cid + ": absent or ambiguous excerpt at " + str(ev.get("block")))
                continue
            observed = list(quantities(quote))
            cited_quantities.extend(observed)
            stats["verified_excerpts"] += 1
            for cell in ev.get("cells", []):
                if check_cell(block, cell):
                    stats["verified_cells"] += 1
                    if cell_match(block, cell):
                        stats["coordinate_cells"] += 1
                else:
                    errors.append(cid + ": table header/row/value mismatch at " + ev["block"])
            for value in ev.get("values", []):
                declared = list(quantities(str(value)))
                if len(declared) != 1 or declared[0][0] not in {n for n, _ in observed}:
                    errors.append(cid + ": stated value " + str(value) + " absent from this excerpt")
                else:
                    magnitude, unit = declared[0]
                    check_unit(cid, magnitude, unit, observed, errors, review)
                    if unit is None and not re.fullmatch(NUMBER, numeric_text(str(value))):
                        review.append(cid + ": inspect notation or unit in explicit value " + str(value))
        expected = dict.fromkeys([*quantities(claim["text"]), *quantities(claim.get("conditions", ""))])
        manual = state != "reported" or "derivation" in claim or any("visual" in ev for ev in evidence)
        for magnitude, unit in expected:
            check_unit(cid, magnitude, unit, cited_quantities, errors, review, manual)
        backed_magnitudes = {n for n, _ in cited_quantities}
        unbound = {str(n) for n, _ in expected if n not in backed_magnitudes}
        if unbound:
            review.append(cid + ": numbers requiring contextual or derived-value review " + ", ".join(sorted(unbound)))
        for target in claim.get("table_bindings", []):
            key = target.get("evidence")
            if type(key) is not int or not 0 <= key < len(evidence):
                errors.append(cid + ": table binding has an invalid evidence index")
                continue
            required = {k: norm(str(target[k])) for k in
                        ("row", "column", "value", "unit", "group", "label", "footnote", "pdf_page", "sample_n") if k in target}
            ev = evidence[key]
            candidates = ev["cells"] if "cells" in ev else [ev["grid"]] if "grid" in ev else []
            if not {"row", "column", "value"} <= required.keys() or not any(
                    all(norm(str(cell.get(k, ""))) == v for k, v in required.items())
                    for cell in candidates):
                errors.append(cid + ": table evidence does not match the claim's specified group, indicator or value")
    for answer in ledger.get("answers", []):
        refs = answer.get("claims", [])
        state = answer.get("status", "answered")
        if (not answer.get("question") or any(ref not in claims for ref in refs)
                or state not in {"answered", "partial", "insufficient", "pending"}
                or (state == "answered" and not refs) or (state != "answered" and not answer.get("gap"))):
            errors.append("reader question needs valid claim references or a scoped gap")
    for cid, claim in claims.items():
        if "derivation" in claim:
            check_difference(cid, claim, errors, review)
    for gap in ledger.get("gaps", []):
        if not all(gap.get(k) for k in ["field", "state", "scope", "reason", "next"]):
            errors.append("gap needs field, state, scope, reason and next")
    return {"errors": errors, "review": review, "counts": dict(stats),
            "sections": len(sections), "claims": len(claims)}


def check_difference(cid, claim, errors, review):
    """Check signed subtraction and bind each operand to its cited observation."""
    spec = claim["derivation"]
    try:
        if spec["operation"] != "difference" or len(spec["operands"]) != 2 or not spec["unit"]:
            raise ValueError("expected two labelled operands, a difference and unit")
        values = []
        for item in spec["operands"]:
            n = Decimal(str(item["value"]))
            pos = item["evidence"]
            if not item["label"] or type(pos) is not int or not 0 <= pos < len(claim["evidence"]) or not n.is_finite():
                raise ValueError("invalid operand or evidence index")
            ev = claim["evidence"][pos]
            if "visual" in ev:
                review.append(cid + ": review operand at " + ev["visual"])
                snippet = ev["observation"]
            else:
                snippet = ev["quote"]
            if n not in [Decimal(t.rstrip("%")) for t in numeric_tokens(snippet)]:
                raise ValueError("operand absent from its evidence")
            values.append(n)
        if values[0] - values[1] != Decimal(str(spec["value"])):
            raise ValueError("signed difference does not match operands")
    except (KeyError, ValueError, IndexError, TypeError, InvalidOperation) as exc:
        errors.append(cid + ": derivation: " + str(exc))


def question_notes(idx, ledger):
    """Reader-facing synthesis with each source location printed once."""
    views = make_views(idx, ledger)
    claims = {note["id"]: note for sec in views["section_notes"] for note in sec["notes"]}
    lines = ["# " + ledger["title"], "", "## 读者问题", ""]
    used = set()
    for answer in ledger["answers"]:
        prefixed = answer.get("id", "") + " · " if answer.get("id") else ""
        lines.extend(["### " + prefixed + answer["question"], ""])
        if answer.get("response"):
            lines.extend([answer["response"], ""])
        if answer.get("gap"):
            lines.extend(["[" + answer["status"] + "] " + answer["gap"], ""])
        if answer.get("searched"):
            lines.extend(["查找范围 " + answer.get("scope", "") + " · " + "、".join(answer["searched"]), ""])
        for part in answer.get("parts", []):
            lines.extend(["- **" + part["id"] + "** " + part.get("response", part.get("gap", "")) + " "
                          + " ".join("[" + cid + "](#claim-" + cid + ")" for cid in part.get("claims", []))])
        if answer.get("parts"):
            lines.append("")
        for cid in answer["claims"]:
            c = claims[cid]
            if cid in used:
                lines.extend(["见 [" + cid + "](#claim-" + cid + ")。", ""])
                continue
            used.add(cid)
            lines.extend(['<a id="claim-' + cid + '"></a>', "", "**" + cid + "**　" + c["text"]])
            if c.get("conditions"):
                lines.append("条件　" + c["conditions"])
            if "derivation" in c:
                calc = c["derivation"]
                a, b = calc["operands"]
                lines.append("复算　{} ({}) − {} ({}) = {} {}".format(
                    a["label"], a["value"], b["label"], b["value"], calc["value"], calc["unit"]))
            lines.extend([" ".join("[" + eid + "](#src-" + eid + ")" for eid in dict.fromkeys(c["sources"])), ""])
    lines.extend(["## 原文阅读顺序", ""])
    levels = {s["id"]: s["level"] for s in idx.get("sections", [])}
    for sec in views["section_notes"]:
        depth = levels.get(sec["id"], 1)
        lines.append("  " * max(0, depth - 1) + "- **" + sec["title"] + "**　" + sec["role"])
        for c in sec["notes"]:
            if c["id"] not in used:
                used.add(c["id"])
                lines.append("  " * max(1, depth) + f'- <a id="claim-{c["id"]}"></a> **{c["id"]}**　' + c["text"] + " " + " ".join("[" + e + "](#src-" + e + ")" for e in c["sources"]))
    lines.extend(["", "## 论文卡", ""])
    for field, entries in views["paper_card"]["fields"].items():
        lines.append("- " + field + "　" + "、".join("[" + c["claim"] + "](#claim-" + c["claim"] + ")" for c in entries))
    for slot, record in views["paper_card"]["standard_fields"].items():
        lines.append("- " + slot + " [" + record["status"] + "] " + record["scope"] + " "
                     + " ".join("[" + ref + "](#src-" + ref + ")" for ref in record["sources"])
                     + (" " + record["reason"] if record.get("reason") else ""))
    lines.extend(["", "## 知识点索引", ""])
    for term, refs in sorted(views["paper_card"]["term_index"].items()):
        lines.append("- " + term + "　" + "、".join("[" + cid + "](#claim-" + cid + ")" for cid in refs))
    lines.extend(knowledge_lines(views["knowledge_points"]))
    if ledger.get("gaps"):
        lines.extend(["", "## 证据边界", ""])
        lines.extend("- " + g["field"] + " [" + g["state"] + "]　" + g["reason"] + "（核查范围为 " + g["scope"] + "。接管位置为 " + g["next"] + "）" for g in ledger["gaps"])
    lines.extend(["", "## 来源", ""])
    for src in views["sources"]:
        excerpt = src.get("quote", src.get("observation", ""))
        locator = src["locator"]
        if "observation" in src:
            locator = src["file"] + " · " + locator
        lines.append('<a id="src-' + src["id"] + '"></a> ' + src["id"] + "　" + locator + "　“" + excerpt + "”")
        lines.append("")
    return "\n".join(lines)


def render(idx, ledger):
    if ledger.get("answers"):
        return question_notes(idx, ledger)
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
                if "grid" in ev:
                    rec["grid"] = ev["grid"]
                    rec["pdf_page"] = ev["grid"]["pdf_page"]
            else:
                b = blocks[ev["block"]]
                rec = {"file": docs[b["doc"]]["file"], "block": b["id"],
                       "locator": location(b, docs), "quote": ev["quote"]}
                for field in ("pdf_page", "pdf_label", "printed_page", "native_id", "bbox", "label",
                              "continuation_page", "continuation", "source_layer", "ocr_backend", "ocr_language"):
                    if field in b:
                        rec[field] = b[field]
                for field in ("cells", "panel"):
                    if field in ev:
                        rec[field] = ev[field]
                cell_proof = [cell_match(b, cell) for cell in ev.get("cells", [])]
                if any(cell_proof):
                    rec["cell_readback"] = [cell for cell in cell_proof if cell]
                    if b.get("caption"):
                        rec["table_caption"] = b["caption"]
            doc = docs[ev["doc"] if "visual" in ev else b["doc"]]
            rec["file"] = doc.get("original_file", doc["file"])
            rec["document_id"] = doc["id"]
            if doc.get("sha256"):
                rec["sha256"] = doc.get("original_sha256", doc["sha256"])
            key = json.dumps(rec, ensure_ascii=False, sort_keys=True)
            if key not in sources:
                sources[key] = dict(rec, id="E%03d" % (len(sources) + 1))
            note["sources"].append(sources[key]["id"])
        sections[claim["section"]]["notes"].append(note)
        item = {"claim": claim["id"], "text": claim["text"], "sources": list(note["sources"]),
                "state": claim.get("state", "reported")}
        if "conditions" in claim:
            item["conditions"] = claim["conditions"]
        fields.setdefault(claim["field"], []).append(item)
        concepts = [t for item in claim.get("knowledge", []) for t in
                    [item["term"], *item.get("aliases", []), *item.get("original_forms", [])]]
        for term in dict.fromkeys(norm(t).casefold() for t in [*claim.get("terms", []), *concepts]):
            if term:
                terms.setdefault(term, []).append(claim["id"])
    by_id = {note["id"]: note for section in sections.values() for note in section["notes"]}
    answers = [dict(answer, sources=references(answer.get("claims", []), by_id))
               for answer in ledger.get("answers", [])]
    knowledge = knowledge_views(by_id)
    if ledger.get("_reviewed"):
        for item in knowledge:
            if item["verification"] == "indexed":
                item["verification"] = "reviewed"
    standard = standard_fields(ledger, by_id, sources.values())
    canonical = canonical_fields(standard, by_id, ledger.get("_reviewed"))
    for section in sections.values():
        section.setdefault("reading_status", "recorded" if section["notes"] else "unreviewed")
    identity = ledger.get("identity", {})
    limitations = [dict(item) for field, items in fields.items()
                   if field.casefold() in {"局限", "限制", "适用边界", "limitations", "limits"}
                   for item in items]
    return {"paper_card": {"title": ledger["title"], "identity": identity,
                           "fields": fields, "term_index": terms, "questions": answers, "standard_fields": standard,
                           "canonical_fields": canonical},
            "answers": answers, "knowledge_points": knowledge,
            "citation_metadata": dict(identity, title=identity.get("title", ledger["title"])),
            "limitations": [*limitations, *ledger.get("gaps", [])],
            "section_notes": list(sections.values()), "sources": list(sources.values()),
            "uncertainty": ledger.get("gaps", [])}


TYPES = {"array": list, "object": dict, "string": str, "integer": int, "boolean": bool,
         "number": (int, float), "null": type(None)}


def check_contract(case, result):
    """Validate field descriptors and JSON Schema. Report unverified structural rules."""
    errors, review = [], []
    if not isinstance(result, dict):
        return {"errors": ["result: expected object"], "review": []}
    if not case.get("case_id") or result.get("case_id") != case["case_id"]:
        errors.append("case_id mismatch or missing")

    def is_type(value, kind):
        return isinstance(value, TYPES[kind]) and not (kind in {"integer", "number"} and type(value) is bool)

    def simple_schema(rule, value, path):
        supported = {"type", "required", "properties", "items", "enum", "additionalProperties",
                     "const", "minLength", "maxLength", "pattern", "minItems", "maxItems", "uniqueItems",
                     "minProperties", "maxProperties", "minimum", "maximum", "exclusiveMinimum",
                     "exclusiveMaximum", "title", "description", "examples", "default", "$schema", "$comment"}
        extra = set(rule) - supported
        if extra:
            errors.append(path + ": validation needs jsonschema for " + ", ".join(sorted(extra)))
            return
        kind = rule.get("type")
        kinds = [kind] if isinstance(kind, str) else kind
        if kinds and (not all(k in TYPES for k in kinds) or not any(is_type(value, k) for k in kinds)):
            errors.append(path + ": expected " + str(kind))
            return
        def canonical(item):
            return json.dumps(item, sort_keys=True, ensure_ascii=False)
        if "enum" in rule and not any(canonical(value) == canonical(item) for item in rule["enum"]):
            errors.append(path + ": value outside enum")
        if "const" in rule and canonical(value) != canonical(rule["const"]):
            errors.append(path + ": value disagrees with const")
        size_rules = {"str": ("minLength", "maxLength"), "list": ("minItems", "maxItems"),
                      "dict": ("minProperties", "maxProperties")}
        if type(value).__name__ in size_rules:
            low, high = size_rules[type(value).__name__]
            if low in rule and len(value) < rule[low]:
                errors.append(path + ": below " + low)
            if high in rule and len(value) > rule[high]:
                errors.append(path + ": above " + high)
        if isinstance(value, str) and "pattern" in rule and not re.search(rule["pattern"], value):
            errors.append(path + ": pattern mismatch")
        if isinstance(value, list) and rule.get("uniqueItems") and len(set(map(canonical, value))) != len(value):
            errors.append(path + ": expected unique items")
        if type(value) in (int, float):
            bounds = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum")
            for name, fails in zip(bounds, (lambda a, b: a < b, lambda a, b: a > b,
                                            lambda a, b: a <= b, lambda a, b: a >= b)):
                if name in rule and fails(value, rule[name]):
                    errors.append(path + ": violates " + name)
        if isinstance(value, dict):
            props = rule.get("properties", {})
            for key in rule.get("required", []):
                if key not in value:
                    errors.append(path + "." + key + ": missing")
            for key, item in value.items():
                if key in props:
                    visit(props[key], item, path + "." + key)
                elif rule.get("additionalProperties") is False:
                    errors.append(path + "." + key + ": unexpected")
                elif isinstance(rule.get("additionalProperties"), dict):
                    visit(rule["additionalProperties"], item, path + "." + key)
        if isinstance(value, list) and "items" in rule:
            for i, item in enumerate(value):
                visit(rule["items"], item, "%s[%d]" % (path, i))

    def check_schema(rule, value, path):
        # Only local references are part of the case. No schema network resolution.
        def foreign_ref(node):
            if isinstance(node, dict):
                return any((k in {"$ref", "$dynamicRef", "$recursiveRef"} and not str(v).startswith("#"))
                           or foreign_ref(v) for k, v in node.items())
            return isinstance(node, list) and any(foreign_ref(child) for child in node)
        if foreign_ref(rule):
            errors.append(path + ": external schema reference requires local resolution")
            return
        try:
            from jsonschema.validators import validator_for
            from jsonschema import exceptions
        except ImportError:
            simple_schema(rule, value, path)
            return
        validator = validator_for(rule, default=None) if "$schema" in rule else validator_for(rule)
        if validator is None:
            errors.append(path + ": unsupported JSON Schema dialect")
            return
        try:
            validator.check_schema(rule)
            for problem in validator(rule).iter_errors(value):
                where = "".join("[%d]" % k if isinstance(k, int) else "." + k for k in problem.absolute_path)
                errors.append(path + where + ": " + problem.message)
        except (exceptions.SchemaError, ValueError, LookupError, RuntimeError) as exc:
            errors.append(path + ": cannot validate schema: " + str(exc))

    def visit(rule, value, path):
        if isinstance(rule, str):
            if rule in TYPES:
                if not is_type(value, rule):
                    errors.append(path + ": expected " + rule)
            else:
                review.append(path + ": inspect case description")
        elif isinstance(rule, list) and all(isinstance(k, str) for k in rule):
            if not isinstance(value, dict):
                errors.append(path + ": expected object for required field names")
            else:
                errors.extend(path + "." + k + ": missing" for k in rule if k not in value)
        elif isinstance(rule, dict):
            markers = {"$schema", "$ref", "properties", "required", "items", "enum", "const",
                       "allOf", "anyOf", "oneOf", "additionalProperties", "patternProperties"}
            if rule.get("type") in tuple(TYPES) or isinstance(rule.get("type"), list) or markers.intersection(rule):
                check_schema(rule, value, path)
            elif isinstance(value, dict):
                for key, child in rule.items():
                    if key not in value:
                        errors.append(path + "." + key + ": missing")
                    else:
                        visit(child, value[key], path + "." + key)
            else:
                errors.append(path + ": expected nested object")
        elif rule is False:
            errors.append(path + ": forbidden by schema")
        elif rule is not True:
            errors.append(path + ": unsupported contract descriptor")

    visit(case.get("output_contract", {}), result, "result")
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
