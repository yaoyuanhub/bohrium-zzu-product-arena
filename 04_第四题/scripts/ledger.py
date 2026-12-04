"""Compile batches into a versioned evidence ledger and actionable diagnostics."""
from pathlib import Path
import re

from common import digest, load, stable, under
from evidence import bind
from materials import METADATA
from numeric import agrees, dec, derivation, observed, rates
from quantities import check_quantities, containing_clause, table_context
from science import ClaimDiagnostic, normal, scientific_claim
from tables import match_tables, materialize, intersect
from verdicts import verify_entries

INTERPRETATION = {"reported", "derived", "hypothesis", "disputed"}
CONFIDENCE = {"high", "moderate", "low"}
CLAIM_TEXT = ("subject", "relation", "object", "statement", "basis")
MODAL = re.compile(r"\b(?:may|might|could|suggests?|potential(?:ly)?|hypothes\w+)\b|可能|推测", re.I)
NEGATIVE = re.compile(r"\b(?:not|no|neither|without|failed to)\b|未|没有|无显著", re.I)
CITATION = re.compile(r"\bet al\.\s*(?:\(|\[)|\bprevious (?:work|studies)\b|据此前", re.I)


def context(catalog):
    aliases = {item["id"]: item["file"] for item in catalog["files"]}
    spans = {item["id"]: item for item in catalog["spans"]}
    return aliases, spans


def resolve_files(session, index):
    root = Path(session["input"])
    if digest(under(root, "case.json")) != session["case_sha256"]:
        raise ValueError("case.json changed since load; rebuild the index in a new work directory")
    if session.get("task_sha256") and digest(under(root, "task.md")) != session["task_sha256"]:
        raise ValueError("task.md changed since load")
    for name, doc in index["documents"].items():
        if digest(under(root, name)) != doc["sha256"]:
            raise ValueError(f"{name} changed since load; previous delivery retained")


def sources(state, index, catalog, case, quality):
    from materials import declared
    aliases, spans = context(catalog)
    provided = state.get("sources", [])
    if isinstance(provided, dict):
        provided = [dict(value, file=key) for key, value in provided.items()]
    records = {}
    for row in provided:
        name = aliases.get(row["file"], row["file"])
        if name in records or name not in index["documents"]:
            quality["check"].append({"at": f"state.sources/{row['file']}", "error": "duplicate or unknown source"})
            continue
        records[name] = row
    output = []
    inventory = declared(case) or {}
    for file in catalog["files"]:
        name = file["file"]
        doc = index["documents"][name]
        selected = records.get(name, {})
        explicit = inventory.get(name, {})
        record = {"id": file["id"], "work": file["work"], "file": name, "sha256": doc["sha256"],
                  "view": doc["view"], "extractor_version": doc["extractor_version"], "anchors": {}}
        if doc.get("ocr_settings"):
            record["ocr_settings"] = doc["ocr_settings"]
        for key in METADATA:
            candidate = doc["metadata_candidates"].get(key, {})
            value = selected.get(key, explicit.get(key, candidate.get("value") if not candidate.get("requires_review") else None))
            if key == "authors" and value is not None and not (
                    isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)):
                quality["check"].append({"at": f"{name}/{key}", "error": "authors must be a string array or null"})
                value = None
            if value is not None and key != "authors" and (type(value) not in (str, int) or not str(value).strip()):
                quality["check"].append({"at": f"{name}/{key}", "error": "invalid metadata value"})
                value = None
            record[key] = value
            try:
                if key in selected.get("anchors", {}):
                    anchor = dict(selected["anchors"][key], file=name)
                    witness, fix = bind(anchor, index["documents"], spans, aliases)
                    parts = value if isinstance(value,list) else [value]
                    if value is not None and not all(normal(str(part)) in normal(witness.get("exact","")) for part in parts):
                        raise ValueError("metadata value is absent from its submitted source quote")
                    record["anchors"][key] = witness
                    if fix:
                        quality["fixed"].append(dict(fix, at=f"{name}/{key}"))
                elif value is not None and value == candidate.get("value") and candidate["locator"] in doc["blocks"]:
                    block = doc["blocks"][candidate["locator"]]
                    quote = block["text"] if block["kind"] == "metadata" else candidate.get("quote", str(value))
                    record["anchors"][key], _ = bind(
                        {"file": name, "locator": candidate["locator"], "quote": quote, "role": "context"},
                        index["documents"], spans, aliases
                    )
                elif key in explicit and value == explicit[key]:
                    record.setdefault("case_metadata_fields", []).append(key)
                elif value is not None:
                    quality["review"].append({"at": f"{name}/{key}", "issue": "verify metadata against the original version"})
            except (KeyError, ValueError, TypeError) as exc:
                record[key] = None
                quality["check"].append({"at": f"{name}/{key}", "error": str(exc)})
        record["missing_metadata_reason"] = selected.get(
            "missing_metadata_reason", "The value was not established from the indexed copy or supplied case metadata."
        ) if any(record[key] is None for key in METADATA) else None
        output.append(record)
    return output


def review_claim(row, at, quality):
    support = " ".join(item.get("exact", item.get("observed", "")) for item in row["evidence"]
                       if item["role"] == "support")
    statement = row["statement"]
    notes = []
    if MODAL.search(support) and not MODAL.search(statement) and row["interpretation"] == "reported":
        notes.append("Check whether the statement strengthens a tentative claim.")
    if bool(NEGATIVE.search(support)) != bool(NEGATIVE.search(statement)):
        notes.append("Verify polarity and the exact scope of negation.")
    if CITATION.search(support) and not row["qualifiers"].get("attribution"):
        notes.append("Check whether the passage reports another study.")
    if row["relation"] == "causes":
        notes.append("Check intervention, comparator, confounding and causal scope.")
    if re.search(r"\b(?:and|whereas|but)\s+\w+\s+(?:was|were|is|are|did|increased|decreased)\b|；", statement, re.I):
        notes.append("Check for independent propositions that need separate claims.")
    if any(item.get("region") is not None or item.get("flags") for item in row["evidence"]):
        notes.append("Confirm the marked page, visual witness, or text extraction against the source.")
    if not row["qualifiers"] and re.search(r"\b(?:only|among|under|in this)\b|仅", support, re.I):
        notes.append("Check population, setting and conditional limits.")
    quality["review"].extend({"at": at, "claim_id": row["id"], "issue": note} for note in notes)


def compile_claim(raw, at, case_id, index, aliases, spans, vocabulary, works):
    if not isinstance(raw, dict):
        raise ValueError("Claim must be an object")
    row = {key: raw[key] for key in CLAIM_TEXT}
    if any(not isinstance(v, str) or not v.strip() for v in row.values()):
        raise ValueError("subject, relation, object, statement and basis must be nonempty strings")
    relation = raw["relation"]
    row["relation"] = vocabulary["aliases"].get(relation, relation)
    if row["relation"] not in vocabulary["relations"]:
        raise ValueError(f"Unknown relation {relation}; use 'other' with original_relation where needed")
    row["qualifiers"] = raw.get("qualifiers", {})
    if not isinstance(row["qualifiers"], dict):
        raise ValueError("qualifiers must be an object")
    row["interpretation"], row["confidence"] = raw["interpretation"], raw["confidence"]
    if row["interpretation"] not in INTERPRETATION or row["confidence"] not in CONFIDENCE:
        raise ValueError("Invalid interpretation or confidence")
    if "original_relation" in raw or relation != row["relation"]:
        row["original_relation"] = raw.get("original_relation", relation)
    if "split_group" in raw:
        row["split_group"] = str(raw["split_group"])
    row["evidence"], fixed = [], []
    for ordinal, item in enumerate(raw.get("evidence", []), 1):
        try:
            witness, fix = bind(item, index["documents"], spans, aliases, claim={**raw, **row})
        except ClaimDiagnostic as exc:
            exc.details["evidence_ordinal"] = ordinal
            raise
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError(f"evidence[{ordinal}] {exc}") from exc
        row["evidence"].append(witness)
        if fix:
            fixed.append(dict(fix, at=f"{at}.evidence[{ordinal}]"))
    roles = {item["role"] for item in row["evidence"]}
    if "support" not in roles:
        raise ValueError("Claim requires support evidence")
    if "counter" in roles and row["interpretation"] != "disputed":
        raise ValueError("Counterevidence must be reconciled in a separate statement or marked disputed")
    if row["interpretation"] == "disputed":
        if "counter" not in roles or row["confidence"] == "high":
            raise ValueError("Disputed claims require counterevidence and moderate or low confidence")
        if not ({e["id"] for e in row["evidence"] if e["role"] == "support"} -
                {e["id"] for e in row["evidence"] if e["role"] == "counter"}):
            raise ValueError("Disputed claim has no distinct supporting anchor")
    documents = index["documents"]
    for witness in list(row["evidence"]):
        if witness["role"] != "support":
            continue
        blocks = documents[witness["file"]]["blocks"]
        for location in table_context(blocks, witness["locator"]):
            if not any(e["file"] == witness["file"] and e["locator"] == location for e in row["evidence"]):
                header, _ = bind({"file": witness["file"], "locator": location, "quote": blocks[location]["text"],
                                  "role": "context", "purpose": "Matching table column header, row label or note."},
                                 documents, spans, aliases)
                row["evidence"].append(header)
    if "measurement" in raw:
        try:
            row["measurement"] = observed(raw["measurement"], row["evidence"])
        except (ValueError, ArithmeticError) as exc:
            raise ClaimDiagnostic("measurement_mismatch", str(exc), row["evidence"]) from exc
    if "derivation" in raw:
        if row["interpretation"] != "derived":
            raise ValueError("A new calculation requires interpretation=derived")
        row["derivation"] = derivation(raw["derivation"], row["evidence"])
    for key in ("measurement", "derivation"):
        if key in row:
            check = row[key]
            for field in ("object", "statement"):
                if not agrees(row[field], dec(check["value"]), check["unit"]):
                    raise ValueError(f"{field} disagrees with {key} {check['value']} {check['unit']}")
    if "table_selection" in raw:
        table = raw["table_selection"]
        name = aliases.get(table["file"], table["file"])
        row["table_selection"] = rates(index["documents"][name], table["selector"])
    corrections, reviews = scientific_claim(row, works, lambda witness: containing_clause(witness, documents))
    visual = [w for w in row["evidence"] if w.get("region")]
    for witness in (w for w in row["evidence"] if w.get("ocr")):
        checked = next((v for v in visual if v["file"] == witness["file"] and
                        v["locator"] == f'pdf-page:{witness["physical_page"]}' and
                        intersect(v["region"],witness["bbox"])),None)
        correction = raw.get("ocr_correction")
        if correction and checked and correction.get("locator") == witness["locator"] and (
                str(correction.get("observed","")).strip() == checked["observed"] and correction.get("reason")):
            corrections.append({"risk":"ocr_visual_correction","old":witness["exact"],
                                "new":checked["observed"],"reason":correction["reason"],
                                "evidence":[witness["id"],checked["id"]]})
        risky = re.search(r"[-−±.\d]", witness.get("exact","")) or "verify_ocr_symbols" in witness.get("flags",[])
        if risky and not checked:
            reviews.append(ClaimDiagnostic("ocr_visual_check","Verify the OCR quantity and signs against the original.",
                                           [witness],"Add a same-page overlapping visual witness with the observed value.",
                                           material=True))
    row["confidence_evidence"] = [
        {"evidence_id":w["id"],"role":w["role"],"type":w.get("evidence_type") or
         ("ocr_transcription" if w.get("ocr") else "visual_observation" if w.get("region") else
          "context" if w["role"]=="context" else row["interpretation"]),"view":w["view"]}
        for w in row["evidence"]]
    fixed.extend(dict(correction, at=at) for correction in corrections)
    try:
        checked = check_quantities(row, documents)
        if checked:
            row["quantity_checks"] = checked
    except ClaimDiagnostic as exc:
        if not exc.material:
            raise
        reviews.append(exc)
    resolved = []
    for review in reviews:
        ids = {item["id"] for item in review.details["locations"] if "id" in item}
        entries = raw.get("review_confirmations", [])
        confirmation = next((item for item in entries if isinstance(item, dict)
                             and item.get("risk") == review.details["risk"]
                             and isinstance(item.get("evidence_ids"), list)
                             and ids and set(item["evidence_ids"]) == ids
                             and isinstance(item.get("note"), str) and item["note"].strip()), None)
        if confirmation:
            fixed.append({"at": at, "risk": review.details["risk"], "old": "requires_review",
                          "new": "confirmed_in_original", "reason": confirmation["note"],
                          "evidence": sorted(ids)})
        else:
            resolved.append({"at": at, "issue": str(review), **review.details, "material": review.material})
    semantic = {k: row[k] for k in ("subject", "relation", "object", "qualifiers", "interpretation")}
    if "derivation" in row:
        semantic["derivation"] = row["derivation"]
    if "table_selection" in row:
        semantic["table_selection"] = row["table_selection"]["id"]
    versions = sorted({(item["file"], item["source_sha256"]) for item in row["evidence"]})
    normalized = dict(semantic, **{key: normal(semantic[key]) for key in ("subject", "object")})
    row["id"] = stable("C-", [case_id, normalized, versions])
    return row, fixed, resolved


def coverage(state, catalog, findings, quality):
    aliases, spans = context(catalog)
    covered = set()
    by_location = {}
    for span in spans.values():
        by_location.setdefault((span["file"], span["locator"]), []).append(span)
    for claim in findings:
        for ev in claim["evidence"]:
            if "start" not in ev:
                continue
            for span in by_location.get((ev["file"], ev["locator"]), []):
                if ev["start"] < span["end"] and span["start"] < ev["end"]:
                    covered.add(span["id"])
    skips = state.get("skips", {})
    required = {}
    for i, scope in enumerate(state.get("scope", [])):
        name = aliases.get(scope.get("file"), scope.get("file"))
        matched = [s for s in spans.values() if s["file"] == name and
                   ("section" not in scope or s["section"].casefold() == scope["section"].casefold()) and
                   ("locator" not in scope or s["locator"] == scope["locator"]) and
                   ("paragraph" not in scope or s.get("paragraph_id")==scope["paragraph"]
                    and s["kind"] not in {"heading","metadata"}) and
                   ("span" not in scope or s["id"]==scope["span"])]
        if "locator" not in scope and "span" not in scope and any(s["locator"].startswith("pdf-block:") for s in matched):
            matched = [s for s in matched if s["locator"].startswith("pdf-block:") and s["kind"]!="margin"]
        if not matched:
            quality["uncovered"].append({"at": f"scope[{i}]", "reason": "no indexed units matched"})
        required.update({s["id"]: s for s in matched})
    for identifier, span in required.items():
        status = ("covered" if identifier in covered else "skipped"
                  if isinstance(skips.get(identifier), str) and skips[identifier].strip() else "missing")
        quality.setdefault("coverage",[]).append({"at":identifier,"file":span["file"],"locator":span["locator"],
                                                  "status":status,"reason":skips.get(identifier)})
        if status=="missing":
            quality["uncovered"].append({"at": identifier, "locator": span["locator"], "reason": "no claim or justified skip"})
    if state.get("review_candidates"):
        candidates = [s for s in spans.values() if s["id"] not in covered and s["id"] not in skips and s["candidate_rank"]]
        quality["candidate_gaps"] = sorted(candidates, key=lambda s: -s["candidate_rank"])[:12]


def compile_batches(index, catalog, case, state, batches):
    case_id = case["case_id"]
    if type(state.get("case_id")) is not type(case_id) or state["case_id"] != case_id:
        raise ValueError("state.case_id differs from source case_id")
    vocabulary = load(Path(__file__).resolve().parents[1] / "relations.json")
    quality = {key: [] for key in ("check", "review", "fixed", "uncovered", "mapped",
                                  "candidate_gaps", "contract_errors")}
    aliases, spans = context(catalog)
    works = {item["file"]: item["work"] for item in catalog["files"]}
    source_records = sources(state, index, catalog, case, quality)
    findings, accepted, locals_seen, used, candidates = {}, {}, set(), {}, []
    for name, rows in batches:
        if not isinstance(rows, list):
            quality["check"].append({"at": name, "error": "Batch must contain an array"})
            continue
        for ordinal, raw in enumerate(rows, 1):
            where = f"{name}:{ordinal}"
            key = raw.get("local_id") if isinstance(raw, dict) else None
            if isinstance(key, str):
                if key in locals_seen:
                    used[key] = None
                locals_seen.add(key)
                used.setdefault(key, where)
            candidates.append((where, raw, key))
    for where, raw, key in candidates:
        try:
            if key is not None and (not isinstance(key, str) or not key.strip() or key.startswith("@") or used[key] is None):
                raise ValueError(f"Invalid or duplicate local_id {key!r}")
            claim, fixed, reviews = compile_claim(raw, where, case_id, index, aliases, spans, vocabulary, works)
            identifier = claim["id"]
            prior = findings.get(identifier)
            if prior is None:
                findings[identifier] = claim
                review_claim(claim, where, quality)
            elif normal(prior["statement"]) != normal(claim["statement"]):
                raise ValueError(f"Review near-duplicate {identifier}: statement, basis or confidence differs")
            else:
                for ev in claim["evidence"]:
                    if ev not in prior["evidence"]:
                        prior["evidence"].append(ev)
                quality["fixed"].append({"at": where, "reason": "merged equivalent claim", "claim_id": identifier})
            if key is not None:
                accepted[key] = identifier
            quality["review"].extend(dict(review, claim_id=identifier, local_id=key) for review in reviews)
            quality["mapped"].append({"at": where, "claim_id": identifier})
            quality["fixed"].extend(fixed)
        except ClaimDiagnostic as exc:
            issue = {"at": where, "local_id": key, **exc.details}
            if exc.material:
                quality["review"].append(dict(issue, issue=str(exc), material=True))
            else:
                quality["check"].append(dict(issue, error=str(exc)))
        except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
            quality["check"].append({"at": where, "error": str(exc)})
    findings = list(findings.values())
    coverage(state, catalog, findings, quality)
    verdicts, verdict_errors = verify_entries(state.get("verdicts",[]),accepted,findings,index,aliases)
    quality["check"].extend(verdict_errors)
    status = state.get("status", "partial")
    if status not in {"success", "partial", "undetermined", "failed", "refused"}:
        raise ValueError("state.status must use the documented status vocabulary")
    uncertainty = list(state.get("uncertainty", []))
    for warning in index["warnings"]:
        if "error" in warning:
            uncertainty.append({"type": "unreadable_source", "at": warning["file"], "detail": warning["error"]})
    for key, kind in (("check", "rejected_or_invalid"), ("uncovered", "uncovered_scope")):
        for issue in quality[key]:
            uncertainty.append({"type": kind, **issue})
    uncertainty.extend({"type": "unresolved_scientific_review", **issue}
                       for issue in quality["review"] if issue.get("material"))
    if status == "success" and (not findings or uncertainty):
        quality["check"].append({"at": "state.status", "error": "success declared with unresolved work"})
        status = "partial" if findings else "undetermined"
    pending = {issue["claim_id"] for issue in quality["review"] if issue.get("material") and "claim_id" in issue}
    for claim in findings:
        if claim["id"] in pending:
            claim["validation_status"] = "requires_review"
    if not [claim for claim in findings if claim["id"] not in pending] and status == "partial":
        status = "undetermined"
    if not findings and not uncertainty:
        uncertainty.append({"type": "no_verified_findings", "detail": "No grounded claims have been accepted."})
    evidence = {}
    for claim in findings:
        for item in claim["evidence"]:
            evidence.setdefault(item["id"], {k: v for k, v in item.items()
                                            if k not in {"role", "purpose", "evidence_type", "span_id", "section"}})
    ledger = {"case_id": case_id, "status": status, "uncertainty": uncertainty,
              "changes": list(state.get("changes", [])) + quality["fixed"],
              "sources": source_records, "findings": findings, "evidence": list(evidence.values()),
              "local_ids": accepted, "pending_claim_ids": sorted(pending)}
    if verdicts or "verdicts" in state:
        ledger["verdicts"] = verdicts
    ledger["tables"] = [materialize(doc,table) for doc in index["documents"].values()
                        for table in match_tables(doc,"all")]
    return ledger, quality
