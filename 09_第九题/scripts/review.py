"""Review the coverage matrix, evidence, and eight delivery checks."""
import argparse
from collections import defaultdict
from pathlib import Path

from common import COVERAGE, cli, load, read_text
from contract import check
from evidence import audit

READBACK = {
    "task_products": "task actions and required deliverables",
    "prose_scope": "read prose, compare edit boundaries and protect references",
    "coverage": "check six element rows against the original task",
    "values_sources": "check values, anchors, units and semantic support",
    "attribution": "verify the formal registry and original measurements",
    "comparisons_reproduction": "recheck analysis sets, budgets and reproduction",
    "changes_queries": "follow a correction and inspect the author queries",
    "native_contract": "open editable files and actual previews; check original contract",
}
MARKS = {"verified", "defect", "dependency_missing", "not_tested"}


def claim_reuse(rows):
    locations, sources = defaultdict(list), defaultdict(set)
    for key, row in rows.items():
        for claim in row.get("locations", []):
            if claim["at"]:
                locations[claim["artifact"], claim["offset"]].append(key)
            for source in claim["sources"]:
                sources[source["file"], source["at"]].add((key, claim["id"]))
    repeated = {key for keys in locations.values() if len(set(keys)) > 1 for key in keys}
    shared = [{"file": file, "at": at, "claims": sorted(users)}
              for (file, at), users in sources.items() if len(users) > 1]
    return repeated, shared


def coverage(ledger, audited, draft_label):
    registered = ledger.get("coverage", {})
    if not isinstance(registered, dict):
        raise ValueError("coverage must be an object")
    claims = {item["id"]: item for item in audited}
    result = {}
    for key in COVERAGE:
        if key not in registered:
            result[key] = {"status": "missing", "reason": "coverage element not registered",
                           "task_requirement": None, "locations": []}
            continue
        entry = registered[key]
        status = entry.get("status")
        ids = entry.get("claims", [])
        row = {**entry, "task_requirement": entry.get("task_requirement"), "locations": []}
        result[key] = row
        if not isinstance(ids, list) or any(not isinstance(cid, str) or cid not in claims for cid in ids):
            row.update(status="errors", reason="coverage references unknown or malformed claims")
            continue
        for cid in dict.fromkeys(ids):
            claim = claims[cid]
            row["locations"].append({"id": cid, "artifact": claim["artifact"] or draft_label,
                                     "at": claim["at"], "offset": claim["offset"], "sources": claim["sources"]})
        if status == "addressed":
            if not ids:
                row.update(status="needs_review", reason="no located draft claims")
            elif len(set(ids)) != len(ids):
                row.update(status="needs_review", reason="repeated claim in this element")
            elif any(claims[cid]["status"] == "errors" for cid in ids):
                row.update(status="errors", reason="claim audit found errors")
            elif any(not claims[cid]["evidence_count"] or claims[cid]["status"] != "mechanical_ok" for cid in ids):
                row.update(status="needs_review", reason="claim evidence needs review")
        elif status in ("limited", "not_applicable"):
            if not isinstance(entry.get("reason"), str) or not entry["reason"].strip():
                row.update(status="needs_review", reason="a specific reason is required")
        else:
            row.update(status="errors", reason="unknown coverage status")
    repeated, shared = claim_reuse(result)
    for key in repeated:
        row = result[key]
        if row["status"] == "addressed" and not row.get("shared_evidence_reason"):
            row.update(status="needs_review", reason="same draft position covers multiple elements; verify semantic support")
    return result, shared


def readback(ledger_notes, evidence, matrix, delivery, shared):
    if not isinstance(ledger_notes, dict) or set(ledger_notes) - READBACK.keys():
        raise ValueError("readback requires an object with the eight named checks")
    mechanical = {
        "task_products": {"contract_paths": delivery.get("verified_paths", [])},
        "coverage": {k: v["status"] for k, v in matrix.items()},
        "values_sources": {"claim_status": evidence["status"], "shared_sources_to_recheck": shared},
        "attribution": {"unregistered": evidence["unregistered_attributions"],
                        "claims_with_diagnostics": [row["id"] for row in evidence["claims"]
                                                   if row["manual"] or row["errors"]]},
        "native_contract": delivery,
    }
    rows = {}
    for key, action in READBACK.items():
        entry = ledger_notes.get(key, {"status": "not_tested", "basis": "open original and final materials"})
        if (not isinstance(entry, dict) or entry.get("status") not in MARKS or
                not isinstance(entry.get("basis"), str) or not entry["basis"].strip()):
            raise ValueError("invalid readback status or basis for " + key)
        rows[key] = {"action": action, "human": entry, "mechanical": mechanical.get(key)}
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("ledger")
    parser.add_argument("draft", type=Path)
    parser.add_argument("--case", required=True)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--artifact", action="append", default=[])
    parser.add_argument("--source", action="append", default=[])
    args = parser.parse_args()
    ledger = load(args.ledger)
    out = args.output_root or args.result.parent
    evidence = audit(args.root, ledger, read_text(args.draft), out)
    matrix, shared = coverage(ledger, evidence["claims"], args.draft.name)
    delivery = check(load(args.case), load(args.result), out, args.artifact, args.root, args.source)
    checks = readback(ledger.get("readback", {}), evidence, matrix, delivery, shared)
    statuses = {value["status"] for value in matrix.values()} | {delivery["status"], evidence["status"]}
    human_statuses = {value["status"] for value in ledger.get("readback", {}).values()}
    status = ("errors" if "errors" in statuses or "defect" in human_statuses
              else "needs_review" if statuses & {"needs_review", "limited", "missing"} or shared or
              human_statuses & {"dependency_missing", "not_tested"} else "mechanical_ok")
    report = dict(evidence, coverage=matrix, shared_sources=shared, contract=delivery, checks=checks, status=status,
                  review_after_tools=["read scientific scope, prose and original task",
                                      "open deliverables and check required native previews"])
    return report, {"mechanical_ok": 0, "errors": 1, "needs_review": 3}[status]


if __name__ == "__main__":
    raise SystemExit(cli(main))
