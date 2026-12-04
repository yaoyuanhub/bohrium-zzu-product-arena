"""Publish a reviewed reading ledger under the actual case contract (Python 3.8+)."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from note_audit import check_contract, check_ledger, make_views, render
from source_index import read_json, write_json


def digest(data):
    return hashlib.sha256(data).hexdigest()


def current(path):
    return digest(path.read_bytes()) if path.exists() else None


def as_json(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def atomic_text(path, value):
    atomic_bytes(path, value.encode("utf-8"))


def atomic_bytes(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(value)
        except OSError:
            stream.close()
            temp.unlink()
            raise
    try:
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


@contextmanager
def output_lock(path):
    # OS releases this advisory lock if a run is interrupted.
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def schema_contract(contract):
    markers = {"$schema", "$ref", "properties", "required", "items", "enum", "const",
               "allOf", "anyOf", "oneOf", "additionalProperties", "patternProperties"}
    return isinstance(contract, dict) and (
        contract.get("type") == "object" or bool(markers.intersection(contract)))


def contract_fields(contract):
    if isinstance(contract, list) and all(isinstance(k, str) for k in contract):
        return set(contract)
    if not isinstance(contract, dict):
        raise ValueError("output_contract must declare named result fields")
    if schema_contract(contract):
        def names(node, visited):
            if not isinstance(node, dict) or id(node) in visited:
                return set()
            visited.add(id(node))
            found = set(node.get("properties", {})) | set(node.get("required", []))
            for keyword in ("allOf", "anyOf", "oneOf"):
                for child in node.get(keyword, []):
                    found.update(names(child, visited))
            ref = node.get("$ref", "")
            if ref.startswith("#/"):
                target = contract
                for part in ref[2:].split("/"):
                    target = target.get(part.replace("~1", "/").replace("~0", "~"), {})
                found.update(names(target, visited))
            return found
        return names(contract, set())
    return set(contract)


def bound_views(idx, ledger, inline):
    views = make_views(idx, ledger)
    sources = {s["id"]: s for s in views["sources"]}
    by_claim = {entry["claim"]: entry for entries in views["paper_card"]["fields"].values()
                for entry in entries}
    for section in views["section_notes"]:
        for note in section["notes"]:
            if inline:
                note["sources"] = [sources[key] for key in note["sources"]]
                by_claim[note["id"]]["sources"] = note["sources"]
    if inline:
        for item in [*views["answers"], *views["knowledge_points"], *views["limitations"],
                     *views["paper_card"]["standard_fields"].values(),
                     *views["paper_card"]["canonical_fields"].values(),
                     *(claim for slot in views["paper_card"]["canonical_fields"].values() for claim in slot["statements"])]:
            if "sources" in item:
                item["sources"] = [sources[key] for key in item["sources"]]
    return views, by_claim


def expand(value, claims):
    if isinstance(value, list):
        return [expand(v, claims) for v in value]
    if not isinstance(value, dict):
        return value
    if "$claim" in value:
        if set(value) - {"$claim", "pick"}:
            raise ValueError("a $claim reference accepts only the optional pick key")
        entry = claims[value["$claim"]]
        return entry[value["pick"]] if "pick" in value else entry
    return {k: expand(v, claims) for k, v in value.items()}


def completion_limits(case_path, case, idx, ledger):
    issues = []
    if not ledger["claims"]:
        issues.append("no evidence-backed claims")
    for gap in ledger.get("gaps", []):
        if gap["state"] not in {"not_reported", "not_applicable"}:
            issues.append("%s: %s" % (gap["field"], gap["state"]))
    for doc in idx["documents"]:
        if not doc.get("blocks") or any(w["kind"] == "read_failed" for w in doc.get("warnings", [])):
            issues.append(doc["file"] + ": unreadable or empty document")
    # A simple relative filename manifest can be checked without guessing how
    # a case's custom resource objects or a page-mapped transcript are laid out.
    materials = case.get("materials")
    if isinstance(materials, list) and all(isinstance(v, str) for v in materials):
        docs = {d["file"]: d for d in idx["documents"]}
        for name in materials:
            path = case_path.parent / name
            doc = docs.get(path.name)
            if not doc or not path.is_file():
                issues.append(name + ": absent from case directory or index")
            elif current(path) != doc.get("sha256"):
                raise ValueError(name + ": changed since indexing; rebuild and recheck the ledger")
    return issues


def is_partial(status):
    if isinstance(status, dict):
        states = [status[k] for k in ("status", "state", "code") if k in status]
        return bool(states) and all(is_partial(v) for v in states)
    return isinstance(status, str) and status.casefold() in {
        "partial", "in_progress", "incomplete", "draft", "pending", "部分完成", "进行中", "未完成", "待处理"}


def contradicts_completion(status):
    if isinstance(status, dict):
        if any(status.get(k) is False for k in ("ok", "success", "completed")):
            return True
        return any(contradicts_completion(status[k]) for k in ("status", "state", "code") if k in status)
    if not isinstance(status, str):
        return status is False
    return is_partial(status) or bool(re.search(
        r"\b(partial|pending|incomplete|unknown|refused|failure|failed|error|aborted|blocked|"
        r"unsuccessful|not (?:done|complete|completed|successful))\b|失败|未完成|部分完成|无法判断|拒答|中断|进行中",
        status.casefold().replace("_", " ")))


def check_bindings(result, views, claims):
    """Verify recognized claim references and source records after manual projection."""
    catalog = {s["id"]: s for s in views["sources"]}
    published = {}
    for field in ("sources", "evidence"):
        source_field = result.get(field)
        if isinstance(source_field, dict):
            records = [dict(v, id=k) for k, v in source_field.items() if isinstance(v, dict)]
        else:
            records = source_field if isinstance(source_field, list) else []
        seen = set()
        for src in records:
            if isinstance(src, dict) and isinstance(src.get("id"), str):
                key = src["id"]
                if key in seen or (key in published and published[key] != src):
                    raise ValueError("duplicate or conflicting source " + key)
                if re.fullmatch(r"E\d+", key) and key not in catalog:
                    raise ValueError("source absent from ledger: " + key)
                published[key] = src
                seen.add(key)
    recognized = {"card": "paper_card", "sections": "section_notes", "concepts": "knowledge_points",
                  "evidence": "sources", **{field: field for field in ("section_notes", "paper_card", "sources", "uncertainty")}}
    for name, canonical in recognized.items():
        if name in result and views[canonical] and not result[name]:
            raise ValueError("empty " + name + " would discard ledger evidence or boundaries")
    for key, src in published.items():
        if key in catalog:
            for field in src.keys() & catalog[key].keys():
                if src[field] != catalog[key][field]:
                    raise ValueError("%s.%s disagrees with the indexed source" % (key, field))

    def visit(obj):
        if isinstance(obj, list):
            for item in obj:
                visit(item)
        if not isinstance(obj, dict):
            return
        cid = obj.get("claim") if not str(obj.get("id", "")).startswith("K-") else None
        if cid is None and "text" in obj and "section" in obj:
            cid = obj.get("id")
        if isinstance(cid, str) and ("sources" in obj or "text" in obj):
            if cid not in claims:
                raise ValueError("unknown claim " + cid)
            for field in ("text", "state", "conditions", "sources"):
                if field in obj and obj[field] != claims[cid].get(field):
                    raise ValueError("%s.%s disagrees with the ledger" % (cid, field))
        refs = obj.get("sources")
        if isinstance(refs, list):
            for key in refs:
                if isinstance(key, str) and key.startswith("E") and key[1:].isdigit():
                    if key not in catalog or key not in published:
                        raise ValueError("unresolved source " + key)
                    src = published[key]
                    if not ((src.get("locator") or src.get("block")) and
                            (src.get("quote") or src.get("observation"))):
                        raise ValueError(key + ": source reference needs location and excerpt or observation")
        for child in obj.values():
            visit(child)
    visit(result)


def publish(out, work, case_id, fields, notes, stage, claim_ids, artifacts=None, context=None):
    """Keep a write-ahead receipt. A retry may finish either side of a rename."""
    path = work / "published.json"
    old = read_json(path) if path.exists() else {}
    if old and old["case_id"] != case_id:
        raise ValueError("output belongs to another case; choose its own directory")
    files = dict(artifacts or {})
    if notes is not None:
        files["notes.md"] = notes.encode("utf-8")
    files["result.json"] = as_json(fields).encode("utf-8")
    after = {name: digest(value) for name, value in files.items()}
    if old.get("committed") is False and after != old["after"]:
        raise ValueError("interrupted publication requires retrying the same files before changing the ledger")
    if set(old.get("after", {})) - set(after):
        raise ValueError("earlier deliverables would be removed; keep their staged copies")
    before = {name: current(out / name) for name in files}
    for name, signature in before.items():
        if signature is not None and signature not in (old.get("after", {}).get(name), old.get("before", {}).get(name)):
            raise ValueError(name + " already exists or was edited; choose a new output directory")
    if old.get("stage") == "complete" and after != old["after"]:
        raise ValueError("a completed edition exists; choose a new output directory")
    if set(old.get("claims", [])) - set(claim_ids):
        raise ValueError("earlier claims would be removed; use a new output directory for this edition")
    receipt = {"case_id": case_id, "stage": stage, "before": before, "after": after,
               "claims": claim_ids, "context": context, "committed": False}
    write_json(path, receipt)
    out.mkdir(parents=True, exist_ok=True)
    for name, value in files.items():
        if before[name] != after[name]:
            atomic_bytes(out / name, value)
    write_json(path, dict(receipt, before=after, committed=True))


def import_fields(existing, cid, wanted, defaults, views):
    if existing.get("case_id") != cid:
        raise ValueError("existing result belongs to another case_id")
    def anchor(src):
        if "quote" in src:
            return (src.get("file"), src.get("block"), src["quote"])
        return (src.get("file"), src.get("locator"), src.get("observation"))
    old = {s["id"]: anchor(s) for s in existing.get("sources", [])
           if isinstance(s, dict) and "id" in s}
    new = {anchor(s): s for s in views["sources"]}
    def remap(item):
        if isinstance(item, list):
            return [remap(v) for v in item]
        if isinstance(item, dict):
            return {k: remap(v) for k, v in item.items()}
        if isinstance(item, str) and item.startswith("E") and item[1:].isdigit():
            target = new.get(old.get(item))
            if not target:
                raise ValueError("cannot verify historical source " + item)
            return target["id"] if "sources" in wanted else target
        return item
    return {k: remap(v) for k, v in existing.items()
            if k in wanted and (k not in defaults or k == "changes")}


def build(args, work):
    case = read_json(args.case)
    cid = case["case_id"]
    wanted = contract_fields(case["output_contract"]) | {"case_id"}
    idx, ledger = read_json(args.index), read_json(args.ledger)
    audit = check_ledger(idx, ledger)
    if audit["errors"]:
        raise ValueError("ledger: " + " | ".join(audit["errors"]))
    views, claims = bound_views(idx, ledger, inline="sources" not in wanted)
    stage = "complete" if args.complete else "partial"
    change = "由当前底稿的 %d 条主张生成 notes.md，并按本次案例契约组装结果。" % len(claims)
    fields = dict(views, case_id=cid, status="success" if args.complete else "partial", changes=[change])
    fields = {k: v for k, v in fields.items() if k in wanted}
    if args.existing:
        fields.update(import_fields(read_json(args.existing), cid, wanted, fields, views))
        if isinstance(fields.get("changes"), list) and change not in fields["changes"]:
            fields["changes"] = fields["changes"] + [change]
    notes = render(idx, ledger)
    limits = completion_limits(args.case, case, idx, ledger)
    scope = ", ".join(s["title"] for s in ledger["sections"])
    if not args.complete and "uncertainty" in fields:
        fields["uncertainty"] = list(fields["uncertainty"]) + [{
            "field": "task coverage", "state": "in_progress", "scope": scope,
            "reason": " | ".join(limits) or "任务覆盖与语义复核尚未确认。",
            "next": "按 task.md 核对已读章节、读者问题和每条结论的来源。"}]
    errors = []
    try:
        if args.overrides:
            extra = read_json(args.overrides)
            if not isinstance(extra, dict):
                raise ValueError("overrides must be an object of case fields")
            # A schema with open properties can admit custom keys. The contract
            # checker decides whether they are legal, preserving every input.
            contract = case["output_contract"]
            if not schema_contract(contract) and set(extra) - wanted:
                raise ValueError("undeclared overrides: " + ", ".join(sorted(set(extra) - wanted)))
            fields.update(expand(extra, claims))
        if fields.get("case_id") != cid:
            raise ValueError("case_id must match the case")
        if not args.complete and "status" in fields and not is_partial(fields["status"]):
            raise ValueError("checkpoint status must explicitly mean partial")
        if args.complete and contradicts_completion(fields.get("status")):
            raise ValueError("incomplete or unsuccessful status conflicts with --complete")
        check_bindings(fields, views, claims)
        report = check_contract(case, fields)
        errors.extend(report["errors"])
        if any("status" in e for e in report["errors"]):
            errors.append("use --overrides for the status value and shape required by this case")
        if args.complete:
            errors.extend(limits)
    except (KeyError, TypeError, ValueError) as exc:
        errors.append(str(exc))
    if errors:
        # Keep useful, audited facts even when a required custom answer or a
        # schema-correct status is still missing. Never publish a failing draft.
        draft = work / "partial.json"
        write_json(draft, {"case_id": cid, "stage": "partial", "errors": errors,
                           "verified_views": views, "review": audit["review"]})
        raise ValueError(" | ".join(errors) + "; saved verified draft at " + str(draft))
    summary = "\n\n**运行状态**　%s · %d claims · %s\n" % (stage, len(claims), scope)
    if not args.complete:
        summary += "\n" + "\n".join("- " + v for v in (limits or ["任务覆盖与语义复核尚未确认。"])) + "\n"
    publish(args.out, work, cid, fields, notes + summary, stage, list(claims))
    return {"stage": stage, "result": str(args.out / "result.json"), "claims": len(claims),
            "review": audit["review"] + report["review"], "limits": limits}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("case", "index", "ledger", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--overrides", type=Path, help="custom case fields; use {$claim: ID, pick: text|sources|...}")
    parser.add_argument("--existing", type=Path, help="reuse custom fields and changes from an earlier same-case result")
    parser.add_argument("--complete", action="store_true", help="attest that task coverage, claims and manual review items were checked")
    args = parser.parse_args()
    try:
        if args.out.resolve() in {p.resolve() for p in (args.case, args.index, args.ledger)}:
            raise ValueError("choose an output directory distinct from the inputs")
        targets = {(args.out / name).resolve() for name in ("result.json", "notes.md")}
        if targets.intersection(p.resolve() for p in (args.case, args.index, args.ledger, args.overrides, args.existing) if p):
            raise ValueError("input and output files overlap; choose another output directory")
        key = digest(os.path.normcase(str(args.out.resolve())).encode("utf-8"))[:24]
        work = args.index.parent / (".case-output-" + key)
        work.mkdir(parents=True, exist_ok=True)
        with output_lock(Path(tempfile.gettempdir()) / ("paper-trail-" + key + ".lock")):
            report = build(args, work)
        print(json.dumps(report, ensure_ascii=False))
        return 0
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
