"""Review coverage, evidence, and the actual case output contract."""
import argparse
from pathlib import Path

from common import COVERAGE, cli, load, read_text
from contract import check
from evidence import audit


def coverage(ledger, audited):
    registered = ledger.get("coverage", {})
    if not isinstance(registered, dict):
        raise ValueError("coverage must be an object")
    claims = {item["id"]: item for item in audited}
    result = {}
    for key in COVERAGE:
        if key not in registered:
            result[key] = {"status": "missing", "reason": "coverage element not registered"}
            continue
        entry = registered[key]
        status = entry.get("status")
        ids = entry.get("claims", [])
        if not isinstance(ids, list) or any(not isinstance(cid, str) or cid not in claims for cid in ids):
            result[key] = {"status": "errors", "reason": "coverage references unknown or malformed claims"}
        elif status == "addressed":
            if not ids:
                result[key] = {"status": "needs_review", "reason": "no located draft claims"}
            elif any(claims[cid]["status"] == "errors" for cid in ids):
                result[key] = {"status": "errors", "claims": ids, "reason": "claim audit found errors"}
            elif any(not claims[cid]["evidence_count"] or claims[cid]["status"] != "mechanical_ok" for cid in ids):
                result[key] = {"status": "needs_review", "claims": ids, "reason": "claim evidence needs review"}
            else:
                result[key] = {"status": "addressed", "claims": ids}
        elif status in ("limited", "not_applicable"):
            reason = entry.get("reason")
            result[key] = dict(entry) if isinstance(reason, str) and reason.strip() else {
                "status": "needs_review", "reason": "a specific reason is required"}
        else:
            result[key] = {"status": "errors", "reason": "unknown coverage status"}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("ledger")
    parser.add_argument("draft")
    parser.add_argument("--case", required=True)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--output-root", type=Path)
    parser.add_argument("--artifact", action="append", default=[])
    args = parser.parse_args()
    ledger = load(args.ledger)
    evidence = audit(args.root, ledger, read_text(args.draft))
    impact = coverage(ledger, evidence["claims"])
    delivery = check(load(args.case), load(args.result), args.output_root or args.result.parent, args.artifact)
    statuses = {value["status"] for value in impact.values()} | {delivery["status"], evidence["status"]}
    status = "errors" if "errors" in statuses else "needs_review" if statuses & {
        "needs_review", "limited", "missing"} else "mechanical_ok"
    report = dict(evidence, coverage=impact, contract=delivery, status=status,
                  review_after_tools=["read scientific scope, prose and original task",
                                      "open deliverables and check required native previews"])
    return report, {"mechanical_ok": 0, "errors": 1, "needs_review": 3}[status]


if __name__ == "__main__":
    raise SystemExit(cli(main))
