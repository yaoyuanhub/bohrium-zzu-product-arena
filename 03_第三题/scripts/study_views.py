"""Normalize paper-card slots and export one evidence-linked knowledge catalog."""
import csv
from io import StringIO

from question_inventory import digest_object, normalized


SLOT_NAMES = {
    "research_question": ("研究问题", "研究动机", "research question", "question", "motivation"),
    "data_sample": ("数据", "样本", "材料", "数据与样本", "数据和样本", "data", "sample", "materials"),
    "methods_conditions": ("方法", "方法与条件", "试验条件", "条件", "methods", "method", "study design"),
    "findings": ("主要发现", "结果", "结论", "findings", "result", "results", "conclusion"),
    "premises": ("成立前提", "假设", "前提", "assumptions", "premises"),
    "limitations": ("局限", "限制", "适用边界", "limitations", "limits"),
}
CONTEXT = ("object", "group", "conditions", "indicator", "metric", "denominator", "unit", "scope", "interpretation")
CANONICAL_SLOTS = {
    "research_question": "research_question",
    "data_and_materials": "data_sample",
    "methodology_and_conditions": "methods_conditions",
    "key_findings": "findings",
    "premises_and_assumptions": "premises",
    "limitations_and_scope": "limitations",
}


def references(ids, notes):
    return list(dict.fromkeys(e for cid in ids if cid in notes for e in notes[cid]["sources"]))


def standard_fields(ledger, notes, sources):
    explicit = dict(ledger.get("card_slots", {}))
    for name, key in CANONICAL_SLOTS.items():
        if name in explicit and key not in explicit:
            explicit[key] = explicit[name]
    full = ledger.get("reading_scope") == "full"
    labels = {normalized(label): key for key, names in SLOT_NAMES.items() for label in (key, *names)}
    labels.update({normalized(name): key for name, key in CANONICAL_SLOTS.items()})
    inferred = {}
    for item in notes.values():
        key = labels.get(normalized(item["field"]))
        if key:
            inferred.setdefault(key, []).append(item["id"])
    catalog = {s["id"]: s for s in sources}
    slots = {}
    for key in SLOT_NAMES:
        claim_ids = inferred.get(key, [])
        slot = explicit.get(key, {})
        if not full and not claim_ids and not slot:
            continue
        ids = slot.get("claims", claim_ids)
        refs = references(ids, notes)
        locators = [catalog[e]["locator"] for e in refs]
        scope = slot.get("scope") or ", ".join(dict.fromkeys(notes[c]["section"] for c in ids if c in notes))
        slots[key] = {
            "status": slot.get("status", "recorded" if ids else "pending"),
            "scope": scope, "claims": ids, "sources": refs,
            "locators": list(dict.fromkeys([*locators, *slot.get("locators", [])])),
        }
        if slot.get("reason"):
            slots[key]["reason"] = slot["reason"]
    return slots


def canonical_fields(standard, notes, reviewed):
    result = {}
    for name, key in CANONICAL_SLOTS.items():
        slot = standard.get(key, {"status": "pending", "scope": "", "claims": [], "sources": [], "locators": []})
        statements = []
        for cid in slot["claims"]:
            if cid in notes:
                note = notes[cid]
                item = {"claim": cid, "text": note["text"], "state": note.get("state", "reported"),
                        "sources": list(note["sources"])}
                if "conditions" in note:
                    item["conditions"] = note["conditions"]
                statements.append(item)
        verification = ("reviewed" if reviewed else "indexed") if slot["sources"] else "pending"
        if slot["status"] in {"not_reported", "not_applicable", "outside_scope"}:
            verification = "reviewed" if reviewed else "pending"
        result[name] = dict(slot, statements=statements, verification=verification)
    return result


def card_issues(ledger, views, index):
    errors = []
    full = ledger.get("reading_scope") == "full"
    claims = {claim["id"] for claim in ledger["claims"]}
    anchors = {b["id"] for b in index["blocks"]}
    slots = views["paper_card"].get("standard_fields", {})
    for key, item in slots.items():
        status = item["status"]
        valid = not (set(item["claims"]) - claims)
        if status == "recorded":
            valid = valid and bool(item["sources"] and item["scope"] and item["locators"])
        elif status in {"not_reported", "not_applicable"}:
            declared = item["locators"]
            valid = valid and bool(item["scope"] and item.get("reason") and declared and set(declared) <= anchors)
        elif status == "outside_scope":
            valid = not full and bool(item["scope"] and item.get("reason"))
        else:
            valid = False
        if not valid:
            errors.append("paper card slot " + key + ": missing evidence, scope or disposition")
    return errors


def knowledge_views(notes):
    by_meaning = {}
    for note in notes.values():
        for item in note.get("knowledge", []):
            term = item["term"].strip()
            context = {k: item.get(k, note.get(k)) for k in CONTEXT if item.get(k, note.get(k))}
            identity = {"term": normalized(item.get("canonical", term)),
                        "type": normalized(item.get("type", "")),
                        "meaning": " ".join(item.get("definition", "").split()), "context": {
                            key: " ".join(value.split()) if isinstance(value, str) else value
                            for key, value in context.items()}}
            key = "K-" + digest_object(identity)[:16]
            entry = by_meaning.setdefault(key, dict(item, **{
                "id": key, "term": item.get("canonical", term), "context": context, "claim": note["id"],
                "claims": [], "sources": [], "original_forms": [], "aliases": [],
            }))
            for field, values in (
                ("claims", [note["id"]]), ("sources", note["sources"]),
                ("original_forms", [term, *item.get("original_forms", [])]),
                ("aliases", item.get("aliases", [])),
            ):
                entry[field] = list(dict.fromkeys([*entry[field], *values]))
            entry["verification"] = "source_review" if note.get("state") == "conflict" else entry.get("verification", "indexed")
    return list(by_meaning.values())


def alias_warnings(knowledge):
    aliases = {}
    for entry in knowledge:
        for alias in entry["aliases"]:
            key = normalized(alias)
            if key:
                aliases.setdefault(key, set()).add(entry["id"])
    return ["alias %s resolves to multiple contextual knowledge points: %s" % (name, ", ".join(sorted(ids)))
            for name, ids in aliases.items() if len(ids) > 1]


def knowledge_tsv(knowledge, complete=False):
    stream = StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    writer.writerow(["id", "term", "original_forms", "conditions", "claim_ids", "evidence_ids", "verification"])
    for entry in knowledge:
        context = entry["context"]
        writer.writerow([entry["id"], entry["term"], "\n".join(entry["original_forms"]),
                         "\n".join(key + "=" + str(value) for key, value in context.items()),
                         " ".join(entry["claims"]), " ".join(entry["sources"]),
                         "reviewed" if complete and entry["verification"] == "indexed" else entry["verification"]])
    return stream.getvalue()


def knowledge_lines(points):
    lines = []
    for item in points:
        terms = item.get("aliases", [])
        meaning = ("，" + item["definition"]) if item.get("definition") else ""
        qualifier = ("（" + "，".join(" ".join(str(value).split()) for value in item["context"].values()) + "）") if item["context"] else ""
        lines.append("- **%s** %s%s%s %s" % (
            item["id"], item["term"], (" / " + " / ".join(terms)) if terms else "",
            meaning + qualifier, " ".join("[%s](#src-%s)" % (ref, ref) for ref in item["sources"])))
    return lines
