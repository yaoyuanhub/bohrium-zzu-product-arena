"""Project the verified argument records into a compact drafting brief."""

def source_excerpt(row, size):
    view = {"paper": row["paper"], "kind": row["kind"], "location": row["location"],
            "excerpt": row["quote"][:size], "excerpt_truncated": len(row["quote"]) > size,
            "conditions": row["conditions"], "scope": row["scope"]}
    if "metric" in row:
        view["metric"] = row["metric"]
    return view


def draft_brief(data, section):
    ledger = data["evidence_ledger"]
    locator = {row["id"]: row for row in ledger["evidence"]}
    by_paper = {row["id"]: row for row in ledger["papers"]}
    claim_evidence = {row["id"]: row["evidence"] for row in ledger["claims"]}
    argument = data["argument_map"]
    outline = [row for row in argument["outline"] if section is None or row["section"] == section]
    if not outline:
        raise ValueError("no argument blocks for the selected section")

    linked = {ref for row in outline for ref in row["links"]}
    qids = {row["question"] for row in outline}
    questions = [row for row in data["research_brief"]["questions"] if row["id"] in qids]
    evidence_ids = linked.intersection(locator)
    paper_ids = linked.intersection(by_paper)
    # Planned claims are optional. Preserve any existing bindings without requiring prose early.
    for row in outline:
        for cid in row["claims"]:
            evidence_ids.update(claim_evidence[cid])

    contributions = [row for row in argument["contributions"] if row["id"] in linked]
    gap_ids = linked.union(row["gap"] for row in contributions)
    gaps = []
    for gap in data.get("gap_analysis", {}).get("gaps", []):
        if gap["id"] not in gap_ids:
            continue
        gaps.append({key: gap[key] for key in (
            "id", "closest_prior", "established", "missing_comparison", "status",
            "safe_claim", "support", "counterevidence")})
        paper_ids.update(gap["closest_prior"])
        evidence_ids.update(gap["support"] + gap["counterevidence"])
    for contribution in contributions:
        evidence_ids.update(contribution["method"] + contribution["result"])

    matrix = data.get("comparison_matrix", {})
    axes = {row["id"]: row["label"] for row in matrix.get("axes", [])}
    comparisons = []
    for group in matrix.get("groups", []):
        if group["id"] not in linked:
            continue
        cells = [row for row in group["cells"] if row["axis"] == group["axis"]]
        comparisons.append({"id": group["id"], "axis": axes[group["axis"]],
                            "shared_question": group["shared_question"], "difference": group["differences"],
                            "limits": group["limits"], "cells": cells})
        for cell in cells:
            evidence_ids.update(cell["evidence"])
        paper_ids.update(group["papers"])

    # Target-study facts supply context for a new introduction even before claims have IDs.
    target_checks = {}
    if any(row["section"] in {"introduction", "position"} for row in outline):
        for statement in data["research_brief"]["statements"]:
            if statement["question"] in qids and statement["provenance"] == "target_original":
                evidence_ids.update(statement["evidence"])
                field = statement["field"]
                if field in {"data", "method", "result", "scope"}:
                    target_checks.setdefault(field, []).extend(statement["evidence"])

    evidence = {}
    for eid in sorted(evidence_ids):
        row = locator[eid]
        paper_ids.add(row["paper"])
        evidence[eid] = source_excerpt(row, 360)
    sources = {}
    for pid in sorted(paper_ids):
        paper = by_paper[pid]
        sources[pid] = {key: paper[key] for key in ("path", "title", "authors", "year", "version", "access")}

    return {"questions": questions, "target_readback": {
                field: list(dict.fromkeys(ids)) for field, ids in target_checks.items()},
            "outline": outline, "closest_work_and_gaps": gaps,
            "comparisons": comparisons, "contributions": contributions, "sources": sources,
            "evidence": evidence}


def first_draft_readback(data, manuscript, locations):
    """Return a short inspection queue alongside the regular draft check."""
    ledger = data["evidence_ledger"]
    evidence = {row["id"]: row for row in ledger["evidence"]}
    papers = {row["id"]: row for row in ledger["papers"]}
    checks = []
    for claim in ledger["claims"]:
        rows = [evidence[eid] for eid in claim["evidence"] if evidence[eid]["kind"] != "metadata"]
        targets = {row["id"] for row in rows if papers[row["paper"]]["origin"] == "target"}
        quantitative = any("metric" in row for row in rows) or bool(claim.get("values"))
        role = claim["role"]
        if targets and role in {"method", "result", "contribution"}:
            priority, concern = 0, "data collected, object analyzed, estimate and achieved scope"
        elif quantitative:
            priority, concern = 1, "quantity, denominator or independent unit, comparison and aggregation"
        elif role in {"comparison", "gap"}:
            priority, concern = 2, "comparison condition, strongest precedent and remaining scope"
        else:
            continue
        span = claim["span"]
        position = locations[claim["id"]]
        line = manuscript.count("\n", 0, position) + 1
        refs = sorted(rows, key=lambda row: (row["kind"] != "limitation", row["id"] not in targets))
        checks.append((priority, position, {"id": claim["id"], "line": line, "text": span[:520],
                                           "text_truncated": len(span) > 520, "check": concern,
                                           "evidence": [row["id"] for row in refs]}))
    ordered = [card for _, _, card in sorted(checks, key=lambda item: item[:2])]
    chosen = ordered[:6]
    selected = {eid for card in chosen for eid in card["evidence"][:3]}
    # Also start from the original: a missing limitation may have no manuscript marker.
    limits = [row for row in ledger["evidence"]
              if row["kind"] == "limitation" and papers[row["paper"]]["origin"] == "target"]
    limit_ids = [row["id"] for row in limits]
    shown_limits = set(limit_ids[:4])
    selected.update(shown_limits)
    excerpts = {}
    for eid in sorted(selected):
        row = evidence[eid]
        limit = 1000 if eid in shown_limits else 280
        excerpts[eid] = {**source_excerpt(row, limit), "path": papers[row["paper"]]["path"]}
    return {"target_limitations": limit_ids, "checks": chosen,
            "additional_claims": [card["id"] for card in ordered[6:]],
            "source_excerpts": excerpts}
