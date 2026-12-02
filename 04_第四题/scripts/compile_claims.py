"""Resolve references and compile only locally valid scoped claim records."""
import json
from pathlib import Path
from materials import anchor, digest, read_json

RELATIONS = read_json(Path(__file__).resolve().parents[1] / "relations.json")
MODES = {"reported", "derived", "hypothesis", "disputed"}
ROLES = {"support", "context", "counter"}


def need_string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing text for " + label)
    return value.strip()


def stable_id(prefix, value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return prefix + digest(data.encode())[:32]


def checked_claim(row, sources, documents):
    item = {k: need_string(row.get(k), k) for k in
            ("subject", "relation", "object", "statement", "interpretation", "basis")}
    if item["relation"] not in RELATIONS or item["interpretation"] not in MODES:
        raise ValueError("unknown relation or interpretation")
    qualifiers = row.get("qualifiers")
    if not isinstance(qualifiers, dict):
        raise ValueError("qualifiers needs an object")
    if item["relation"] == "other":
        need_string(qualifiers.get("relation_text"), "qualifiers.relation_text")
    item["qualifiers"] = qualifiers
    item["confidence"] = row.get("confidence")
    if item["confidence"] not in ("high", "moderate", "low"):
        raise ValueError("confidence must be high/moderate/low")
    if item["interpretation"] == "disputed" and item["confidence"] == "high":
        raise ValueError("review confidence for disputed claim")
    if not isinstance(row.get("evidence"), list):
        raise ValueError("expected a list of evidence references")
    evidence = {}
    for spec in row["evidence"]:
        role = spec["role"]
        if role not in ROLES or spec["file"] not in sources:
            raise ValueError("invalid evidence role or undeclared source")
        citation = anchor(spec, documents)
        eid = stable_id("e-", citation)
        evidence[(eid, role)] = dict(citation, evidence_id=eid, role=role)
    roles = {e["role"] for e in evidence.values()}
    if "support" not in roles or (item["interpretation"] == "disputed" and "counter" not in roles):
        raise ValueError("claim lacks support or disputed claim lacks counterevidence")
    if "counter" in roles and item["interpretation"] != "disputed":
        raise ValueError("counterevidence needs an explicit dispute decision")
    item["evidence"] = [evidence[key] for key in sorted(evidence)]
    return item


def compile_draft(draft, index):
    case_id = draft["case_id"]
    if case_id is None or isinstance(case_id, (dict, list, bool)) or case_id == "":
        raise ValueError("invalid case_id")
    docs = index["documents"]
    sources = {}
    issues = []
    for src in draft["sources"]:
        file = src["file"]
        if file in sources or file not in docs:
            raise ValueError("duplicate/unindexed source " + str(file))
        fields = ("title", "authors", "year", "version", "identifier")
        if any(k not in src for k in fields):
            raise ValueError("supply metadata (null if unknown) for " + file)
        if src["authors"] is not None and not isinstance(src["authors"], list):
            raise ValueError("authors should be an array or null")
        sources[file] = dict(src, sha256=docs[file]["sha256"], view=docs[file].get("view", {}))
    rows = {}
    duplicate_count = 0
    for i, raw in enumerate(draft["claims"], 1):
        try:
            c = checked_claim(raw, sources, docs)
            key = [case_id, *(c[k] for k in ("subject", "relation", "object", "qualifiers", "interpretation")),
                   sorted({(e["file"], e["source_sha256"]) for e in c["evidence"]})]
            cid = stable_id("a-", key)
            if cid in rows:
                old = rows[cid]
                if any(old[k] != c[k] for k in ("statement", "basis", "confidence")):
                    raise ValueError("same scoped assertion with divergent wording or assessment; reconcile explicitly")
                merged = {(e["evidence_id"], e["role"]): e for e in old["evidence"] + c["evidence"]}
                old["evidence"] = [merged[k] for k in sorted(merged)]
                duplicate_count += 1
            else:
                rows[cid] = dict(claim_id=cid, **c)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            issues.append({"candidate": i, "reason": str(exc)})
    uncertainties = draft["uncertainty"]
    if not isinstance(uncertainties, list) or not isinstance(draft["changes"], list):
        raise ValueError("uncertainty and changes require arrays")
    status = draft["status"]
    if status not in {"success", "partial", "undetermined", "refused", "failed"}:
        raise ValueError("unknown status")
    if status == "success" and not rows:
        raise ValueError("empty success; explain unresolved input")
    if status in {"refused", "failed", "undetermined"} and rows:
        raise ValueError("usable findings require success or partial")
    if status != "success" and not uncertainties:
        raise ValueError("explain the partial or unsuccessful outcome")
    if issues:
        status = "partial" if rows else "undetermined"
    return {"case_id": case_id, "status": status, "sources": list(sources.values()), "claims": list(rows.values()),
            "uncertainty": uncertainties + [{"type":"validation_error", **e} for e in issues],
            "changes": draft["changes"], "audit": {"candidates":len(draft["claims"]), "accepted":len(rows),
                "merged":duplicate_count, "rejected":issues, "index_warnings":index["warnings"]}}

