"""Read-only audit and explicit, bounded repair of the working ledger."""
from copy import deepcopy

from note_audit import check_ledger
from reading_index import sha256
from review_evidence import prepare
from source_index import read_json, write_json


CLAIM_STATES = {"已报告": "reported", "author_reported": "reported",
                "读者推断": "inference", "推断": "inference", "原件冲突": "conflict"}
ANSWER_STATES = {"已回答": "answered", "待回答": "pending", "部分回答": "partial"}


def canonicalize(index, ledger):
    next_ledger = deepcopy(ledger)
    changes = []
    positions = {s["id"]: i for i, s in enumerate(index["sections"])}
    actual = {s["id"]: s for s in index["sections"]}
    sections = next_ledger.get("sections", [])
    if all(s.get("id") in actual and s.get("title") == actual[s["id"]]["title"] for s in sections):
        before = [s["id"] for s in sections]
        sections.sort(key=lambda s: positions[s["id"]])
        after = [s["id"] for s in sections]
        if before != after:
            changes.append({"field": "sections.order", "before": before, "after": after})
        for entry in sections:
            parent = actual[entry["id"]]["parent"]
            while parent and parent not in before:
                parent = actual[parent]["parent"]
            if parent != entry.get("parent"):
                changes.append({"field": entry["id"] + ".parent", "before": entry.get("parent"), "after": parent})
                entry["parent"] = parent
    rows = [(claim, "state", CLAIM_STATES) for claim in next_ledger.get("claims", [])]
    rows.extend((a, "status", ANSWER_STATES) for root in next_ledger.get("answers", []) for a in [root, *root.get("parts", [])])
    for entry, field, values in rows:
        state = entry.get(field)
        if state in values:
            changes.append({"field": entry.get("id", "?") + "." + field, "before": state, "after": values[state]})
            entry[field] = values[state]
    return next_ledger, changes


def run_ledger_check(work, index, section_checks, repair=False, apply=False):
    path = work / "ledger.json"
    before = sha256(path)
    raw = read_json(path)
    if raw.get("index_signature") != index["signature"]:
        raise ValueError("ledger belongs to an older index; re-index and rebind its anchors")
    ordered, changes = canonicalize(index, raw) if repair else (raw, [])
    candidates = []
    candidate, fixes, problems, review = prepare(index, ordered, candidates, enrich=repair)
    issues = check_ledger(index, candidate)
    errors = problems + section_checks(index, candidate) + issues["errors"]
    report = {"operation": "repair" if repair else "audit", "applied": False,
              "ledger_sha256_before": before, "index_signature": index["signature"],
              "errors": errors, "review": list(dict.fromkeys([*review, *issues["review"]])),
              "repairs": [*changes, *fixes], "review_candidates": candidates, "counts": issues["counts"]}
    if apply and not errors:
        if sha256(path) != before:
            raise ValueError("ledger changed during review; rerun the repair")
        write_json(path, candidate)
        report.update(applied=True, ledger_sha256_after=sha256(path))
    write_json(work / ("repair-plan.json" if repair else "standalone-audit.json"), report)
    return report
