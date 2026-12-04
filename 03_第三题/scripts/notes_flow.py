"""Run a case from its first checkpoint through source reading and final audit."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from case_input import identity, load_case, within
from case_output import (atomic_text, bound_views, check_bindings, contract_fields,
                         contradicts_completion, current, digest, expand, is_partial,
                         output_lock, publish, schema_contract)
from note_audit import check_contract, check_ledger, render
from pdf_source import run_tool
from reading_index import INDEX_VERSION, locate, make_index, reading_view, sha256, window
from review_evidence import prepare
from source_index import read_json, write_json


GAPS_BLOCKING = {"missing", "unreadable", "conflict", "pending", "in_progress", "failed", "insufficient"}
CASE_COMMANDS = {"init", "index", "write", "check"}


def load_optional(path, default):
    return read_json(path) if path.is_file() else default


def case_paths(args):
    saved = load_optional(args.work / "case-state.json", {})
    extras = getattr(args, "material", None) or saved.get("explicit_materials", [])
    case, task, materials = load_case(args.case, extras)
    info = dict(identity(args.case, task), case_id=case["case_id"], explicit_materials=extras)
    if saved and any(saved.get(k) != value for k, value in info.items() if k != "explicit_materials"):
        raise ValueError("case or task changed since init; use a fresh work/output pair")
    return case, task, materials, info


def local_files(output, work, case):
    """Resolve case-declared deliverables and explicitly mapped task attachments."""
    declaration = case.get("output_files", case.get("deliverables"))
    manifest = load_optional(work / "attachments.json", {})
    if not isinstance(manifest, dict):
        raise ValueError("attachments.json must map output filenames to staged filenames")
    if declaration is None:
        wanted = {"result.json", "notes.md", *manifest}
    else:
        if isinstance(declaration, dict):
            declaration = list(declaration) if "files" not in declaration else declaration["files"]
        if not isinstance(declaration, list):
            raise ValueError("output_files/deliverables must list filenames")
        wanted = {"result.json"}
        for record in declaration:
            name = record if isinstance(record, str) else record.get("name", record.get("path", record.get("filename")))
            if not isinstance(name, str):
                raise ValueError("deliverable filename missing from case")
            wanted.add(name)
        if set(manifest) - wanted:
            raise ValueError("undeclared attachments: " + ", ".join(sorted(set(manifest) - wanted)))
    artifacts, missing = {}, []
    for name in sorted(wanted - {"result.json", "notes.md"}):
        if not re.fullmatch(r"[^/\\:<>|?*\x00-\x1f]+\.[A-Za-z0-9]+", name) or name.startswith("."):
            raise ValueError("artifact must be a safe output-root filename: " + name)
        stage = within(work, manifest.get(name, "attachments/" + name))
        if stage.is_file() and output not in stage.parents:
            data = stage.read_bytes()
            if not data:
                raise ValueError("empty artifact: " + name)
            artifacts[name] = data
        else:
            missing.append(name)
    return "notes.md" in wanted, artifacts, missing


def section_checks(index, ledger):
    available = {s["id"]: (i, s) for i, s in enumerate(index["sections"])}
    previous = -1
    issues = []
    present = {s["id"] for s in ledger["sections"]}
    for sec in ledger["sections"]:
        sid = sec["id"]
        if sid not in available:
            issues.append("section not present in outline: " + sid)
            continue
        i, original = available[sid]
        if i <= previous or sec["title"] != original["title"]:
            issues.append("section order or original title changed: " + sid)
        expected = original["parent"]
        while expected and expected not in present:
            expected = available[expected][1]["parent"]
        if sec.get("parent") != expected:
            issues.append("section parent disagrees with outline: " + sid)
        previous = i
    return issues


def verify_fresh(index, paths):
    files = [(str(p), sha256(p)) for p in paths]
    recorded = [(d["path"], d.get("sha256")) for d in index["documents"]]
    if index["version"] != INDEX_VERSION or files != recorded:
        raise ValueError("materials or index format changed; rerun index and recheck affected evidence")


def resolve_inputs(args, paths):
    index = read_json(args.work / "index.json")
    verify_fresh(index, paths)
    ledger = read_json(args.work / "ledger.json")
    binding = ledger.get("index_signature")
    if binding != index["signature"]:
        raise ValueError("ledger.index_signature must match the current index after rechecking anchors")
    ledger, fixes, errors, review = prepare(index, ledger)
    errors.extend(section_checks(index, ledger))
    audit = check_ledger(index, ledger)
    audit["repairs"] = fixes
    audit["errors"] = errors + audit["errors"]
    audit["review"].extend(review)
    return index, ledger, audit


def all_material_limits(index):
    for doc in index["documents"]:
        key = doc["id"]
        for warning in doc["warnings"]:
            kind = warning["kind"]
            if kind in {"missing", "read_failed", "empty", "unreadable_page", "sparse_text", "mixed_page_review"}:
                pos = key + (":p" + str(warning["pdf_page"]) if "pdf_page" in warning else "")
                yield pos, "%s %s (%s)" % (doc["file"], kind, pos)


def review_issues(review, info, index, ledger, ledger_hash, skipped):
    issues = []
    if any(review.get(k) != value for k, value in {
            "task_sha256": info["task_sha256"], "index_signature": index["signature"],
            "ledger_sha256": ledger_hash}.items()):
        issues.append("review.json must bind the actual task, index and ledger SHA-256")
    if not info["task_sha256"]:
        issues.append("reader task is missing")
    answers = {a.get("id"): a for a in ledger.get("answers", [])}
    decisions = review.get("questions", {})
    if (not decisions or None in answers or len(answers) != len(ledger.get("answers", []))
            or set(decisions) != set(answers)):
        issues.append("review must enumerate every actual task question and its ledger answer ID")
    for key, answer in answers.items():
        decision = decisions.get(key, {})
        if (answer.get("status", "answered") != "answered" or not decision.get("location")
                or not decision.get("reason") or decision.get("decision") != "verified"):
            issues.append("reader question incomplete or not reread: " + str(key))
    checked = review.get("claims", {})
    for claim in ledger["claims"]:
        decision = checked.get(claim["id"], {})
        if decision.get("decision") != "verified" or not decision.get("reason"):
            issues.append("claim not semantically verified: " + claim["id"])
    if not ledger["claims"]:
        issues.append("no evidence-backed claims")
    for gap in ledger.get("gaps", []):
        if gap["state"] in GAPS_BLOCKING:
            issues.append(gap["field"] + ": " + gap["state"])
    for key, reason in skipped:
        entry = review.get("materials", {}).get(key, {})
        if entry.get("decision") not in {"outside_task", "inspected"} or not entry.get("reason"):
            issues.append(reason + "; record inspected region or relevance in review.materials")
    return issues


def empty_core(fields, contract, wanted, allowed):
    non_core = {"status", "case_id", "changes", "sources", "uncertainty", "gaps", "warnings",
                "knowledge_points", "term_index", "errors", "conflicts", "limitations"}
    def meaningful(value):
        if isinstance(value, str):
            return bool(value.strip())
        if isinstance(value, dict):
            return any(meaningful(v) for v in value.values())
        if isinstance(value, list):
            return any(meaningful(v) for v in value)
        return value is not None
    def walk(rule, value, path):
        name = path.rsplit(".", 1)[-1]
        if name in non_core:
            return
        if not meaningful(value):
            reason = allowed.get(path, allowed.get(name, ""))
            if not isinstance(reason, str) or not reason.strip():
                yield "core answer is empty: result." + path
            return
        if not isinstance(rule, dict):
            return
        if isinstance(value, dict):
            schema = schema_contract(rule)
            children = rule.get("properties", {}) if schema else rule
            required = rule.get("required", []) if schema else children
            for key in sorted(set(required) & value.keys()):
                yield from walk(children.get(key), value[key], path + "." + key)
        elif isinstance(value, list) and isinstance(rule.get("items"), dict):
            for i, item in enumerate(value):
                yield from walk(rule["items"], item, path + "[%d]" % i)

    root = contract.get("properties", {}) if schema_contract(contract) else contract
    for key in sorted((wanted & fields.keys()) - non_core):
        yield from walk(root.get(key) if isinstance(root, dict) else None, fields[key], key)


def project(args, case, info, index=None, ledger=None, audit=None, stage="partial"):
    out, work = args.out, args.work
    checkpoint = index is None
    complete = stage == "complete"
    contract = case["output_contract"]
    wanted = contract_fields(contract) | {"case_id"}
    cid = case["case_id"]
    views, claims = ({}, {}) if checkpoint else bound_views(index, ledger, inline="sources" not in wanted)
    limits = [] if checkpoint else list(all_material_limits(index))
    message = "尚未读取材料。" if checkpoint else ("已登记并投影 %d 条主张。" % len(claims))
    if not checkpoint and audit["repairs"]:
        message += " 已复位 %d 处短引或锚点，详见 audit.json。" % len(audit["repairs"])
    change = [message]
    if not checkpoint:
        change = [*ledger.get("changes", []), message]
    uncertainty = list(views.get("uncertainty", []))
    if not complete:
        uncertainty.append({"state": "in_progress", "reason": message if checkpoint else "待完成读者问题或复核",
                            "next": "先运行 index 并读取 task.md" if checkpoint else "查看 audit.json 和 reading.txt",
                            "scope": "case"})
        uncertainty.extend({"state": "source_review", "reason": reason, "next": key, "scope": key}
                           for key, reason in limits)
    defaults = dict(views, case_id=cid, changes=change, uncertainty=uncertainty,
                    status="success" if complete else "partial")
    # Earlier checkpoints can use genuinely unknown placeholders only.
    if checkpoint:
        defaults.update(paper_card={}, section_notes=[], sources=[], answers=[], knowledge_points=[])
    fields = {key: defaults[key] for key in sorted(wanted) if key in defaults}
    extra = load_optional(work / ("checkpoint-fields.json" if checkpoint else "fields.json"), {})
    if not isinstance(extra, dict):
        raise ValueError("field mapping must be a JSON object")
    if not schema_contract(contract) and set(extra) - wanted:
        raise ValueError("field mapping adds undeclared output fields")
    fields.update(expand(extra, claims))
    checks = check_contract(case, fields)
    errors = checks["errors"]
    if not complete and "status" in fields and not is_partial(fields["status"]):
        errors.append("stage status must describe partial work")
    if complete and contradicts_completion(fields.get("status")):
        errors.append("final status conflicts with completion")
    if not checkpoint and not audit["errors"]:
        check_bindings(fields, views, claims)
    if audit:
        errors.extend(audit["errors"])
    include_notes, attachments, missing = local_files(out, work, case)
    ledger_hash = sha256(work / "ledger.json") if not checkpoint else None
    if complete:
        acceptance = load_optional(work / "review.json", {})
        errors.extend(review_issues(acceptance, info, index, ledger, ledger_hash, limits))
        errors.extend(empty_core(fields, contract, wanted, acceptance.get("accepted_empty", {})))
        errors.extend("required attachment missing: " + name for name in missing)
    notes = render(index, ledger) if not checkpoint and not (audit and audit["errors"]) else "# 阅读检查点\n\n" + message + "\n"
    notes = notes.rstrip() + "\n\n**运行状态** " + stage + "\n"
    if not complete and not checkpoint:
        notes += "\n" + "\n".join("- " + reason for _, reason in limits) + "\n"
    metadata = {"case_sha256": info["case_sha256"], "task_sha256": info["task_sha256"],
                "index_signature": index["signature"] if index else None, "ledger_sha256": ledger_hash,
                "mapping_sha256": sha256(work / ("checkpoint-fields.json" if checkpoint else "fields.json")),
                "review_sha256": sha256(work / "review.json") if complete else None}
    return fields, notes if include_notes else None, attachments, errors, checks["review"], metadata


def write_result(args, case, info, transaction, index=None, ledger=None, audit=None):
    stage = "complete" if getattr(args, "complete", False) else "partial"
    fields, notes, artifacts, errors, review, meta = project(args, case, info, index, ledger, audit, stage)
    if errors:
        draft = {"case_id": case["case_id"], "stage": "partial", "published": False, "errors": errors,
                 "candidate": fields, "resume": "Resolve field mapping or audit, then rerun write"}
        write_json(args.work / "partial.json", draft)
        if index:
            raise ValueError("candidate held in work/partial.json: " + " | ".join(errors))
        return draft
    claims = [c["id"] for c in ledger["claims"]] if ledger else []
    publish(args.out, transaction, case["case_id"], fields, notes, stage, claims, artifacts, meta)
    return {"stage": stage, "claims": len(claims), "published": True,
            "result": str(args.out / "result.json"), "review": (audit or {}).get("review", []) + review}


def check_result(args, case, info, transaction, paths):
    receipt = read_json(transaction / "published.json")
    if not receipt.get("committed"):
        raise ValueError("publication interrupted; retry the same write before checking")
    if receipt["case_id"] != case["case_id"] or receipt["context"]["case_sha256"] != info["case_sha256"]:
        raise ValueError("output belongs to another case revision")
    for name, expected in receipt["after"].items():
        if current(args.out / name) != expected:
            raise ValueError("published file missing or changed: " + name)
    result = read_json(args.out / "result.json")
    report = check_contract(case, result)
    if report["errors"]:
        raise ValueError(" | ".join(report["errors"]))
    if receipt["context"]["index_signature"]:
        index, ledger, audit = resolve_inputs(args, paths)
        fields, notes, artifacts, errors, _, meta = project(args, case, info, index, ledger, audit, receipt["stage"])
        if errors or fields != result or meta != receipt["context"]:
            raise ValueError("output differs from the current validated projection: " + " | ".join(errors))
        if notes is not None and digest(notes.encode("utf-8")) != receipt["after"].get("notes.md"):
            raise ValueError("notes.md differs from the current ledger")
        if any(digest(data) != receipt["after"].get(name) for name, data in artifacts.items()):
            raise ValueError("staged attachments differ from the published files")
    return {"stage": receipt["stage"], "case_id": case["case_id"], "files": receipt["after"]}


def run(args):
    work = args.work.resolve()
    args.work = work
    if args.command not in CASE_COMMANDS:
        index = read_json(work / "index.json")
        if args.command == "outline":
            return {"signature": index["signature"], "documents": index["documents"], "sections": index["sections"]}
        if args.command == "read":
            return window(index, args.section, args.cursor, args.max_chars)
        if args.command == "locate":
            return locate(index, args.query, args.limit, args.section)
        document = next((d for d in index["documents"] if d["id"] == args.document), None)
        if not document or not 1 <= args.page <= len(document.get("pages", [])):
            raise ValueError("select an indexed physical PDF page")
        path = Path(document["path"])
        if sha256(path) != document["sha256"]:
            raise ValueError("source changed since indexing")
        return visual_page(document, path, args)
    work.mkdir(parents=True, exist_ok=True)
    case, task, paths, info = case_paths(args)
    if args.command == "index":
        if not (work / "case-state.json").exists():
            raise ValueError("run init before indexing")
        if not paths:
            raise ValueError("no mapped files; pass --material CASE_RELATIVE_FILE for each original")
        with output_lock(work / "index.lock"):
            expected = [(p, sha256(p)) for p in paths]
            index = make_index(paths)
            if expected != [(p, sha256(p)) for p in paths]:
                raise ValueError("materials changed while indexing; retry")
            write_json(work / "index.json", index)
            atomic_text(work / "reading.txt", reading_view(index))
            write_json(work / "case-state.json", info)
        return {"signature": index["signature"], "documents": index["documents"], "task": str(task)}
    args.out = args.out.resolve()
    if args.out == work or args.out in work.parents or work in args.out.parents:
        raise ValueError("use separate work and output directory trees")
    if args.out == args.case.resolve().parent or any(args.out in p.parents for p in [args.case.resolve(), task, *paths]):
        raise ValueError("output directory would contain case inputs")
    key = digest(os.path.normcase(str(args.out)).encode("utf-8"))[:24]
    transaction = work / ("output-" + key)
    transaction.mkdir(exist_ok=True)
    with output_lock(Path(tempfile.gettempdir()) / ("paper-trail-" + key + ".lock")):
        if args.command == "init":
            write_json(work / "case-state.json", info)
            if (transaction / "published.json").exists():
                receipt = read_json(transaction / "published.json")
                if receipt.get("committed") or receipt.get("context", {}).get("index_signature"):
                    return check_result(args, case, info, transaction, paths)
            return write_result(args, case, info, transaction)
        with output_lock(work / "index.lock"):
            if args.command == "check":
                return check_result(args, case, info, transaction, paths)
            index, ledger, audit = resolve_inputs(args, paths)
            write_json(work / "audit.json", audit)
            return write_result(args, case, info, transaction, index, ledger, audit)


def visual_page(document, path, args):
    target = args.work / ("%s-p%04d.png" % (args.document, args.page))
    try:
        import fitz
    except ImportError:
        run_tool(["pdftoppm", "-f", str(args.page), "-l", str(args.page), "-r", "180", "-singlefile",
                  "-png", str(path), str(target.with_suffix(""))], timeout=45)
        backend = "pdftoppm"
    else:
        with fitz.open(path) as pdf:
            if pdf.needs_pass or not pdf.permissions & fitz.PDF_PERM_COPY:
                raise PermissionError("PDF requires an authorized readable copy")
            pdf[args.page - 1].get_pixmap(dpi=180).save(target)
        backend = "PyMuPDF"
    report = {"file": document["file"], "physical_page": args.page, "image": str(target),
              "render_backend": backend, "verification": "manual"}
    write_json(target.with_suffix(".json"), report)
    if args.ocr:
        text = run_tool(["tesseract", str(target), "stdout", "-l", args.ocr], timeout=60).decode("utf-8")
        atomic_text(target.with_suffix(".txt"), text)
        report["ocr"] = {"backend": "tesseract", "language": args.ocr, "text": str(target.with_suffix(".txt"))}
        write_json(target.with_suffix(".json"), report)
    return report


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return n


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "index", "outline", "read", "locate", "visual", "write", "check"):
        command = commands.add_parser(name)
        command.add_argument("--work", required=True, type=Path)
        if name in CASE_COMMANDS:
            command.add_argument("--case", required=True, type=Path)
        if name in {"init", "write", "check"}:
            command.add_argument("--out", required=True, type=Path)
        if name == "index":
            command.add_argument("--material", action="append")
        if name == "write":
            command.add_argument("--complete", action="store_true")
        if name == "read":
            command.add_argument("--section", required=True)
            command.add_argument("--cursor", default="0:0")
            command.add_argument("--max-chars", type=positive, default=10000)
        if name == "locate":
            command.add_argument("--query", required=True)
            command.add_argument("--limit", type=positive, default=8)
            command.add_argument("--section")
        if name == "visual":
            command.add_argument("--document", required=True)
            command.add_argument("--page", required=True, type=positive)
            command.add_argument("--ocr", metavar="LANG")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        result = run(args)
    except (AttributeError, IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
