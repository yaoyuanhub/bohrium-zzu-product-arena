"""Run a case from its first checkpoint through source reading and final audit."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import subprocess
import tempfile
import time

from case_input import identity, load_case, within
from case_output import (as_json, atomic_text, bound_views, check_bindings, contract_fields,
                         contradicts_completion, current, digest, expand, is_partial,
                         output_lock, publish, schema_contract)
from note_audit import check_contract, check_ledger, render
from pdf_source import open_pdf, run_tool
from pdf_document import page_set, parse as parse_pdf
from projection import aliases_for, audit_fields, bindings_view, field_rule, project_defaults, resolve_rule
from question_inventory import build_inventory, projection_issues, question_issues
from page_ocr import recognize, settings as ocr_settings
from reader_tools import brief, export, lookup, overlay, terms
from reading_index import INDEX_VERSION, locate, make_index, reading_view, sha256, window
from review_evidence import prepare
from source_index import read_json, write_json
from study_views import alias_warnings, card_issues, knowledge_tsv


GAPS_BLOCKING = {"missing", "unreadable", "conflict", "pending", "in_progress", "failed", "insufficient"}
CASE_COMMANDS = {"init", "index", "questions", "write", "check", "audit", "repair"}


def load_optional(path, default):
    return read_json(path) if path.is_file() else default


def case_paths(args):
    saved = load_optional(args.work / "case-state.json", {})
    extras = getattr(args, "material", None) or saved.get("explicit_materials", [])
    case, task, materials = load_case(args.case, extras)
    info = dict(identity(args.case, task), case_id=case["case_id"], explicit_materials=extras)
    changed = {k for k, value in info.items() if saved and saved.get(k) != value} - {"explicit_materials"}
    refresh = args.command == "questions" and args.refresh
    if changed and not (refresh and changed == {"task_sha256"}):
        raise ValueError("case or task changed since init; use questions --refresh for a task-only revision or a fresh work/output pair")
    return case, task, materials, info


def local_files(output, work, case, generated):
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
        if name in generated and name not in manifest:
            artifacts[name] = generated[name]
            continue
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


def resolve_inputs(args, paths, inventory):
    index = read_json(args.work / "index.json")
    verify_fresh(index, paths)
    ledger = read_json(args.work / "ledger.json")
    binding = ledger.get("index_signature")
    if binding != index["signature"]:
        raise ValueError("ledger.index_signature must match the current index after rechecking anchors")
    ledger, fixes, errors, review = prepare(index, ledger)
    ledger["reading_scope"] = inventory["scope"]
    for answer in ledger.get("answers", []):
        answer["claims"] = list(dict.fromkeys([*answer.get("claims", []),
                            *(cid for part in answer.get("parts", []) for cid in part.get("claims", []))]))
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
            if kind in {"missing", "read_failed", "empty", "unreadable_page", "sparse_text", "mixed_page_review",
                        "page_limit", "page_timeout", "budget_exhausted", "pending"}:
                pos = key + (":p" + str(warning["pdf_page"]) if "pdf_page" in warning else "")
                yield pos, "%s %s (%s)" % (doc["file"], kind, pos)


def review_issues(review, info, index, ledger, ledger_hash, skipped, inventory):
    issues = []
    if any(review.get(k) != value for k, value in {
            "task_sha256": info["task_sha256"], "index_signature": index["signature"],
            "ledger_sha256": ledger_hash}.items()):
        issues.append("review.json must bind the actual task, index and ledger SHA-256")
    if not info["task_sha256"]:
        issues.append("reader task is missing")
    issues.extend(question_issues(inventory, index, ledger, review))
    checked = review.get("claims", {})
    for claim in ledger["claims"]:
        decision = checked.get(claim["id"], {})
        if decision.get("decision") != "verified" or not decision.get("reason"):
            issues.append("claim not semantically verified: " + claim["id"])
    if not ledger["claims"] and not all(a.get("status") == "insufficient" for a in ledger.get("answers", [])):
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
                "knowledge_points", "concepts", "evidence", "term_index", "errors", "conflicts", "limitations",
                "uncertainties", "open_issues", "unresolved_items", "change_log", "changelog", "revision_log",
                "study_limitations", "limitations_and_scope", "key_concepts", "knowledge_items", "source_refs",
                "citations", "references_used", "run_status", "completion_status", "state"}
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
        rule = resolve_rule(contract, rule)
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

    for key in sorted((wanted & fields.keys()) - non_core):
        yield from walk(field_rule(contract, key), fields[key], key)


def project(args, case, info, inventory, index=None, ledger=None, audit=None, stage="partial"):
    out, work = args.out, args.work
    checkpoint = index is None
    complete = stage == "complete"
    contract = case["output_contract"]
    wanted = contract_fields(contract) | {"case_id"}
    cid = case["case_id"]
    if not checkpoint:
        ledger = dict(ledger, _reviewed=complete)
    views, claims = ({}, {}) if checkpoint else bound_views(index, ledger, inline=not aliases_for(wanted, "sources"))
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
    if index:
        abstracts = {section["id"] for section in index["sections"] if
                     section["title"].strip().casefold() in {"abstract", "摘要"} and section["doc"] == "D1"}
        defaults["__abstract"] = " ".join(b["text"] for b in index["blocks"] if
                                         b["section_id"] in abstracts and b.get("kind") not in {"heading", "title"}
                                         and not b.get("repeated_margin") and not b.get("page_footer"))
    # Earlier checkpoints can use genuinely unknown placeholders only.
    if checkpoint:
        defaults.update(paper_card={}, section_notes=[], sources=[], answers=[], knowledge_points=[],
                        citation_metadata={}, limitations=[])
    fields = project_defaults(defaults, contract, wanted, complete, checkpoint)
    extra = load_optional(work / ("checkpoint-fields.json" if checkpoint else "fields.json"), {})
    if not isinstance(extra, dict):
        raise ValueError("field mapping must be a JSON object")
    if not schema_contract(contract) and set(extra) - wanted:
        raise ValueError("field mapping adds undeclared output fields")
    fields.update(expand(extra, claims))
    checks = check_contract(case, fields)
    errors = checks["errors"]
    for key in aliases_for(fields, "status"):
        if not complete and not is_partial(fields[key]):
            errors.append("result." + key + ": stage status must describe partial work")
        if complete and contradicts_completion(fields[key]):
            errors.append("result." + key + ": final status conflicts with completion")
    binding_fields = bindings_view(fields)
    if not checkpoint and not audit["errors"]:
        try:
            check_bindings(binding_fields, views, claims)
        except ValueError as exc:
            errors.append(str(exc))
    if audit:
        errors.extend(audit["errors"])
    raw_knowledge = [] if checkpoint else [dict(item, sources=[s["id"] if isinstance(s, dict) else s for s in item["sources"]])
                                            for item in views["knowledge_points"]]
    ledger_hash = sha256(work / "ledger.json") if not checkpoint else None
    generated = {} if checkpoint else {
        "knowledge.tsv": knowledge_tsv(raw_knowledge, complete).encode("utf-8"),
        "evidence-catalog.json": (json.dumps({"index_signature": index["signature"], "ledger_sha256": ledger_hash,
                                             "stage": stage, "sources": views["sources"]},
                                            ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    }
    if not checkpoint:
        machine = {"stage": stage, "case_sha256": info["case_sha256"], "index_signature": index["signature"],
                   "ledger_sha256": ledger_hash, "result_sha256": digest(as_json(fields).encode("utf-8")),
                   "knowledge_sha256": digest(generated["knowledge.tsv"]),
                   "evidence_catalog_sha256": digest(generated["evidence-catalog.json"]),
                   "checks": audit["counts"], "review": audit["review"], "repairs": audit["repairs"],
                   "projection": audit_fields(contract, wanted, fields, complete, {}, list(errors))}
        generated["machine-report.json"] = as_json(machine).encode("utf-8")
    include_notes, attachments, missing = local_files(out, work, case, generated)
    if complete:
        acceptance = load_optional(work / "review.json", {})
        errors.extend(review_issues(acceptance, info, index, ledger, ledger_hash, limits, inventory))
        errors.extend(projection_issues(binding_fields, inventory, ledger, acceptance, views))
        errors.extend(card_issues(ledger, views, index))
        errors.extend(empty_core(fields, contract, wanted, acceptance.get("accepted_empty", {})))
        errors.extend("required attachment missing: " + name for name in missing)
        delivered = {"result.json", *attachments}
        if include_notes:
            delivered.add("notes.md")
        for requirement in inventory.get("delivery_constraints", []):
            for name in requirement["files"]:
                if name not in delivered and name not in missing:
                    errors.append(requirement["location"] + ": requested deliverable absent from projection: " + name)
    notes = render(index, ledger) if not checkpoint and not (audit and audit["errors"]) else "# 阅读检查点\n\n" + message + "\n"
    notes = notes.rstrip() + "\n\n**运行状态** " + stage + "\n"
    if not complete and not checkpoint:
        notes += "\n" + "\n".join("- " + reason for _, reason in limits) + "\n"
    metadata = {"case_sha256": info["case_sha256"], "task_sha256": info["task_sha256"],
                "index_signature": index["signature"] if index else None, "ledger_sha256": ledger_hash,
                "mapping_sha256": sha256(work / ("checkpoint-fields.json" if checkpoint else "fields.json")),
                "inventory_sha256": sha256(work / "questions.json"),
                "knowledge_sha256": digest(generated["knowledge.tsv"]) if generated else None,
                "review_sha256": sha256(work / "review.json") if complete else None}
    return fields, notes if include_notes else None, attachments, errors, checks["review"] + alias_warnings(raw_knowledge), metadata, generated


def last_valid(args, transaction):
    receipt = load_optional(transaction / "published.json", {})
    hashes = receipt.get("after", {})
    if receipt.get("committed") and all(current(args.out / name) == hash_ for name, hash_ in hashes.items()):
        return {"stage": receipt["stage"], "files": hashes, "result": str(args.out / "result.json")}
    return None


def write_result(args, case, info, inventory, transaction, index=None, ledger=None, audit=None):
    stage = "complete" if getattr(args, "complete", False) else "partial"
    try:
        fields, notes, artifacts, errors, review, meta, generated = project(args, case, info, inventory, index, ledger, audit, stage)
    except (KeyError, TypeError, ValueError) as exc:
        fields, errors = {}, ["projection failed: " + str(exc)]
    contract = case["output_contract"]
    accepted = load_optional(args.work / "review.json", {}).get("accepted_empty", {}) if stage == "complete" else {}
    write_json(args.work / "projection-audit.json",
               audit_fields(contract, contract_fields(contract) | {"case_id"}, fields, stage == "complete", accepted, errors))
    if errors:
        draft = {"case_id": case["case_id"], "stage": "partial", "published": False, "errors": errors,
                 "candidate": fields, "last_valid": last_valid(args, transaction),
                 "resume": "Resolve field mapping or audit, then rerun write"}
        write_json(args.work / "partial.json", draft)
        if index:
            raise ValueError("candidate held in work/partial.json: " + " | ".join(errors))
        return draft
    claims = [c["id"] for c in ledger["claims"]] if ledger else []
    publish(args.out, transaction, case["case_id"], fields, notes, stage, claims, artifacts, meta)
    for name, value in generated.items():
        atomic_text(args.work / name, value.decode("utf-8"))
    return {"stage": stage, "claims": len(claims), "published": True,
            "result": str(args.out / "result.json"), "review": (audit or {}).get("review", []) + review}


def check_result(args, case, info, inventory, transaction, paths):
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
    if (receipt["context"]["task_sha256"] != info["task_sha256"] or
            receipt["context"].get("inventory_sha256") != sha256(args.work / "questions.json")):
        raise ValueError("last valid publication belongs to an earlier task inventory; rerun write")
    if receipt["context"]["index_signature"]:
        index, ledger, audit = resolve_inputs(args, paths, inventory)
        fields, notes, artifacts, errors, _, meta, generated = project(args, case, info, inventory, index, ledger, audit, receipt["stage"])
        if errors or fields != result or meta != receipt["context"]:
            raise ValueError("output differs from the current validated projection: " + " | ".join(errors))
        if notes is not None and digest(notes.encode("utf-8")) != receipt["after"].get("notes.md"):
            raise ValueError("notes.md differs from the current ledger")
        if any(digest(data) != receipt["after"].get(name) for name, data in artifacts.items()):
            raise ValueError("staged attachments differ from the published files")
        if any(digest(data) != current(args.work / name) for name, data in generated.items()):
            raise ValueError("working knowledge view differs from the published edition")
    return {"stage": receipt["stage"], "case_id": case["case_id"], "files": receipt["after"]}


def get_inventory(args, case, task, info):
    path = args.work / "questions.json"
    refresh = args.command == "questions" and args.refresh
    with output_lock(args.work / "questions.lock"):
        last = load_optional(path, {})
        supplements = load_optional(args.work / "question-splits.json", {})
        inventory = build_inventory(case, task, info, last, supplements)
        if sha256(task) != info["task_sha256"] or sha256(args.case) != info["case_sha256"]:
            raise ValueError("case or task changed during question inventory; retry")
        if (args.command == "init" and not last) or refresh:
            write_json(path, inventory)
        elif not last:
            raise ValueError("run init to freeze the reader question inventory")
        elif last != inventory:
            raise ValueError("reader question inventory changed; review the source and run questions --refresh")
        if refresh:
            prior = {q["id"]: q["sha256"] for q in last.get("questions", [])}
            now = {q["id"]: q["sha256"] for q in inventory["questions"]}
            write_json(args.work / "question-revision.json",
                       {"changed": sorted(key for key in now.keys() | prior.keys() if now.get(key) != prior.get(key)),
                        "reused": sorted(key for key in now.keys() & prior.keys() if now[key] == prior[key])})
            write_json(args.work / "case-state.json", info)
        return inventory


def run(args):
    work = args.work.resolve()
    args.work = work
    if args.command == "parse-pdf":
        return parse_pdf(args.source, work, pdf_options(args), ocr_settings(args, {"questions": []}),
                         reset=args.refresh_index)
    if args.command == "check-contract":
        case, result = read_json(args.case), read_json(args.result)
        report = check_contract(case, result)
        want = contract_fields(case["output_contract"]) | {"case_id"}
        status_values = [result[key] for key in aliases_for(result, "status")]
        complete = bool(status_values) and not any(is_partial(v) or contradicts_completion(v) for v in status_values)
        details = audit_fields(case["output_contract"], want, result, complete, {}, report["errors"])
        if not status_values:
            details["stage"] = "unspecified"
        combined = dict(details, valid=not report["errors"], result=str(args.result.resolve()), review=report["review"])
        write_json(work / "external-contract-check.json", combined)
        return combined
    if args.command not in CASE_COMMANDS:
        index = read_json(work / "index.json")
        if args.command == "anchor":
            return lookup(index, work, args.id, min(5, args.context), args.revision, args.draft)
        if args.command == "export-reading":
            return export(index, work, args.out, args.section, args.after, args.max_blocks)
        if args.command == "terms":
            return terms(index, args.limit)
        if args.command == "brief":
            return brief(index, read_json(work / "questions.json"))
        if args.command == "outline":
            return {"signature": index["signature"], "documents": index["documents"], "sections": index["sections"]}
        if args.command == "read":
            return window(index, args.section, args.cursor, args.max_chars)
        if args.command == "locate":
            return locate(index, args.query, args.limit, args.section)
        document = next((d for d in index["documents"] if d["id"] == args.document), None)
        if not document or not document.get("pages"):
            raise ValueError("select an indexed physical PDF page")
        path = Path(document["path"])
        if sha256(path) != document["sha256"]:
            raise ValueError("source changed since indexing")
        if document.get("mode") == "pdf-page-json":
            original = next((doc for doc in index["documents"] if doc.get("sha256") == document["original_sha256"] and
                             Path(doc["path"]).suffix.lower() == ".pdf"), None)
            if not original:
                raise ValueError("add the original PDF matching the imported SHA-256 to render its page")
            path = Path(original["path"])
            if sha256(path) != document["original_sha256"]:
                raise ValueError("original PDF changed since indexing")
        return visual_selection(document, path, args, index)
    work.mkdir(parents=True, exist_ok=True)
    case, task, paths, info = case_paths(args)
    inventory = get_inventory(args, case, task, info)
    if args.command == "questions":
        return inventory
    if args.command in {"audit", "repair"}:
        from ledger_tools import run_ledger_check

        with output_lock(work / "index.lock"):
            index = read_json(work / "index.json")
            verify_fresh(index, paths)
            return run_ledger_check(work, index, section_checks, args.command == "repair",
                                    getattr(args, "apply", False))
    if args.command == "index":
        if not (work / "case-state.json").exists():
            raise ValueError("run init before indexing")
        if not paths:
            raise ValueError("no mapped files; pass --material CASE_RELATIVE_FILE for each original")
        config = ocr_settings(args, inventory)
        bounded = pdf_options(args, prefix="pdf_")
        if any(int(d[1:]) > len(paths) for d, n in config["selected"]):
            raise ValueError("specified OCR document is absent from the material list")
        with output_lock(work / "index.lock"):
            expected = [(p, sha256(p)) for p in paths]
            cached = load_optional(work / "index.json", {})
            recorded = [(Path(d["path"]), d.get("sha256")) for d in cached.get("documents", [])]
            reuse = (not bounded and not args.refresh_index and not cached.get("pdf_params") and cached.get("version") == INDEX_VERSION and
                     cached.get("ocr_config") == config and recorded == expected)
            index = cached if reuse else make_index(paths, config, bounded, work)
            if expected != [(p, sha256(p)) for p in paths]:
                raise ValueError("materials changed while indexing; retry")
            if not reuse:
                write_json(work / "index.json", index)
            if not reuse or not (work / "reading.txt").is_file():
                atomic_text(work / "reading.txt", reading_view(index))
            write_json(work / "case-state.json", info)
        result = brief(index, inventory) if args.brief else {"signature": index["signature"], "documents": index["documents"]}
        return dict(result, task=str(task), reused_index=reuse)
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
                    return check_result(args, case, info, inventory, transaction, paths)
            return write_result(args, case, info, inventory, transaction)
        with output_lock(work / "index.lock"):
            if args.command == "check":
                return check_result(args, case, info, inventory, transaction, paths)
            index, ledger, audit = resolve_inputs(args, paths, inventory)
            write_json(work / "audit.json", audit)
            return write_result(args, case, info, inventory, transaction, index, ledger, audit)


def visual_selection(document, path, args, index):
    count = len(document["pages"])
    if args.page is not None and not 1 <= args.page <= count:
        raise ValueError("physical page is outside the indexed document")
    if args.page is not None and not args.pages and not args.region:
        return visual_page(document, path, args, index)
    if args.page is None and not args.pages and not args.region:
        raise ValueError("visual needs --page, --pages or --region")
    requests = [(p, args.box) for p in page_set(args.pages, count)] if args.pages else []
    if args.page:
        requests.append((args.page, args.box))
    for value in args.region or []:
        match = re.fullmatch(r"([1-9]\d*):(.+)", value)
        if not match or not 1 <= int(match[1]) <= count:
            raise ValueError("--region uses indexed physical page:X0,Y0,X1,Y1")
        box = [float(v) for v in match[2].split(",")]
        if len(box) != 4:
            raise ValueError("--region requires four coordinates")
        requests.append((int(match[1]), box))
    results = []
    for n, box in requests:
        local = argparse.Namespace(**vars(args))
        local.page = n
        local.box = box
        try:
            results.append(visual_page(document, path, local, index))
        except (ValueError, OSError, RuntimeError) as exc:
            results.append({"physical_page": n, "region": box, "status": "failed", "error": str(exc)})
    return {"pages": results, "rendered": sum("image" in r for r in results)}


def visual_page(document, path, args, index):
    page_meta = document["pages"][args.page - 1]
    box = args.box
    if box and (not all(math.isfinite(v) for v in box) or not (0 <= box[0] < box[2] <= page_meta.get("width", 0))
                or not (0 <= box[1] < box[3] <= page_meta.get("height", 0))):
        raise ValueError("--box must lie inside the indexed physical page in PDF points")
    suffix = "-" + digest(str(box).encode())[:10] if box else ""
    target = args.work / ("%s-p%04d%s.png" % (args.document, args.page, suffix))
    native, raster_coverage = "", None
    try:
        import fitz
    except ImportError:
        crop = []
        if box:
            pixels = [round(value * 2.5) for value in box]
            crop = ["-x", str(pixels[0]), "-y", str(pixels[1]), "-W", str(pixels[2] - pixels[0]),
                    "-H", str(pixels[3] - pixels[1])]
        run_tool(["pdftoppm", "-f", str(args.page), "-l", str(args.page), "-r", "180", *crop, "-singlefile",
                  "-png", str(path), str(target.with_suffix(""))], timeout=45)
        backend = "pdftoppm"
        records = [b for b in index["blocks"] if b["doc"] == document["id"] and b.get("pdf_page") == args.page
                   and not (b.get("repeated_margin") or b.get("page_footer"))]
        native = "\n".join(b["text"] for b in records if not box or (b.get("bbox") and
                           all(box[i] <= b["bbox"][i] for i in (0, 1)) and all(b["bbox"][i] <= box[i] for i in (2, 3))))
    else:
        with open_pdf(path, os.environ.get(args.password_env) if args.password_env else None) as pdf:
            page = pdf[args.page - 1]
            target_box = fitz.Rect(box) if box else page.rect
            source_box = target_box * page.derotation_matrix
            native = page.get_text("text", clip=source_box)
            raster_area = sum((source_box & fitz.Rect(image["bbox"])).get_area() for image in page.get_image_info())
            raster_coverage = min(1, round(raster_area / source_box.get_area(), 3)) if source_box.get_area() else None
            page.get_pixmap(dpi=180, clip=target_box).save(target)
        backend = "PyMuPDF"
    report = {"file": document.get("original_file", document["file"]), "physical_page": args.page, "image": str(target),
              "render_backend": backend, "verification": "manual",
              "source_sha256": document.get("original_sha256", document["sha256"]),
              "region_pdf_points": box, "printed_page": page_meta.get("printed_page"),
              "native_characters": sum(not char.isspace() for char in native), "image_area_fraction": raster_coverage}
    if native.strip():
        text_path = target.with_suffix(".native.txt")
        atomic_text(text_path, native)
        report["native_text"] = str(text_path)
    write_json(target.with_suffix(".json"), report)
    if args.ocr:
        timeout = min(args.ocr_timeout, 90)
        ocr = {"backend": "tesseract", "language": args.ocr, "timeout_seconds": timeout, "page_limit": 1}
        report["ocr"] = ocr
        enough = report["native_characters"] >= 24 and (raster_coverage is None or raster_coverage < .35)
        if enough:
            ocr["status"] = "skipped_native_text"
        elif args.ocr_data:
            args.ocr_language = args.ocr
            config = ocr_settings(args, {"questions": []})
            config["password_env"] = args.password_env
            region = box or [0, 0, page_meta.get("width", 0), page_meta.get("height", 0)]
            result, rows = recognize(path, args.page, region, config, timeout)
            ocr.update(result)
            if rows:
                atomic_text(target.with_suffix(".ocr.txt"), "\n".join(row["text"] for row in rows) + "\n")
                ocr["text"] = str(target.with_suffix(".ocr.txt"))
        else:
            try:
                text = run_tool(["tesseract", str(target), "stdout", "-l", args.ocr], timeout=timeout).decode("utf-8")
                atomic_text(target.with_suffix(".ocr.txt"), text)
                ocr.update(status="performed" if text.strip() else "empty", text=str(target.with_suffix(".ocr.txt")))
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                ocr.update(status="timeout" if isinstance(exc, subprocess.TimeoutExpired) else "unavailable_or_failed",
                           reason=str(exc))
        write_json(target.with_suffix(".json"), report)
    if args.overlay:
        report["overlay"] = overlay(index, document, args.page, report)
        if report["overlay"].get("path"):
            try:
                import fitz
                with fitz.open("svg", Path(report["overlay"]["path"]).read_bytes()) as graphic:
                    png = target.with_suffix(".overlay.png")
                    graphic[0].get_pixmap(matrix=fitz.Matrix(2, 2)).save(png)
                report["overlay"]["png"] = str(png)
            except (ImportError, OSError, RuntimeError) as exc:
                report["overlay"]["png_status"] = type(exc).__name__
        write_json(target.with_suffix(".json"), report)
    return report


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return n


def seconds(value):
    n = float(value)
    if not math.isfinite(n) or not 0 < n <= 900:
        raise argparse.ArgumentTypeError("expected seconds in (0, 900]")
    return n


def pdf_options(args, prefix=""):
    names = ("pages", "max_pages", "total_seconds", "page_seconds", "password_env", "tables", "render")
    values = {name: getattr(args, prefix + name) for name in names}
    if prefix and all(value is None or value is False for value in values.values()):
        return None
    defaults = {"max_pages": 10000, "total_seconds": 120, "page_seconds": 25, "tables": "auto", "render": False}
    return dict({**defaults, **{k: v for k, v in values.items() if v is not None}},
                reset=getattr(args, "refresh_index", False))


def add_pdf_options(command, prefix=""):
    command.add_argument("--" + prefix + "pages")
    command.add_argument("--" + prefix + "max-pages", type=positive)
    command.add_argument("--" + prefix + "total-seconds", type=seconds)
    command.add_argument("--" + prefix + "page-seconds", type=seconds)
    command.add_argument("--" + prefix + "password-env")
    command.add_argument("--" + prefix + "tables", choices=("auto", "native", "pdfplumber", "off"))
    command.add_argument("--" + prefix + "render", action="store_true")


def add_ocr_options(command):
    command.add_argument("--ocr", choices=("auto", "off", "pages", "force"), default="auto")
    command.add_argument("--ocr-pages", action="append")
    command.add_argument("--ocr-engine", choices=("auto", "tesseract", "pymupdf"), default="auto")
    command.add_argument("--ocr-language", default="eng")
    command.add_argument("--ocr-data", type=Path)
    command.add_argument("--ocr-max-pages", type=positive, default=3)
    command.add_argument("--ocr-page-seconds", type=positive, default=15)
    command.add_argument("--ocr-total-seconds", type=positive, default=45)


def runtime_record(args, started, code, result):
    """Keep local wall-clock observations separate from output and model counts."""
    path = args.work.resolve()
    if not path.is_dir():
        return
    try:
        with output_lock(path / "runtime.lock"):
            file = path / "runtime.json"
            record = load_optional(file, {"started_epoch": started, "commands": [], "milestones": {}})
            elapsed = round(time.time() - record["started_epoch"], 3)
            record["commands"].append({"command": args.command, "exit": code, "elapsed": elapsed,
                                       "duration": round(time.time() - started, 3)})
            if isinstance(result, dict) and result.get("published"):
                record["milestones"].setdefault("first_legal", elapsed)
                if result.get("claims", 0):
                    record["milestones"].setdefault("first_substantive", elapsed)
                if result.get("stage") == "complete":
                    record["milestones"]["final_written"] = elapsed
            if args.command == "check" and isinstance(result, dict) and result.get("stage") == "complete":
                record["milestones"]["final_checked"] = elapsed
            write_json(file, record)
    except (OSError, ValueError):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "index", "questions", "brief", "outline", "read", "locate", "anchor",
                 "export-reading", "terms", "visual", "parse-pdf", "check-contract", "audit", "repair", "write", "check"):
        command = commands.add_parser(name)
        command.add_argument("--work", required=True, type=Path)
        if name in CASE_COMMANDS:
            command.add_argument("--case", required=True, type=Path)
        if name in {"init", "write", "check"}:
            command.add_argument("--out", required=True, type=Path)
        if name == "index":
            command.add_argument("--material", action="append")
            command.add_argument("--brief", action="store_true")
            command.add_argument("--refresh-index", action="store_true")
            add_ocr_options(command)
            add_pdf_options(command, "pdf-")
        if name == "parse-pdf":
            command.add_argument("--source", required=True, type=Path)
            command.add_argument("--refresh-index", action="store_true")
            add_pdf_options(command)
            add_ocr_options(command)
        if name == "check-contract":
            command.add_argument("--case", required=True, type=Path)
            command.add_argument("--result", required=True, type=Path)
        if name == "repair":
            command.add_argument("--apply", action="store_true")
        if name == "questions":
            command.add_argument("--refresh", action="store_true")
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
        if name == "anchor":
            command.add_argument("--id", required=True)
            command.add_argument("--context", type=int, choices=range(6), default=1)
            command.add_argument("--revision")
            command.add_argument("--draft", action="store_true")
        if name == "export-reading":
            command.add_argument("--out", required=True, type=Path)
            command.add_argument("--section", action="append", default=[])
            command.add_argument("--after")
            command.add_argument("--max-blocks", type=positive)
        if name == "terms":
            command.add_argument("--limit", type=positive, default=20)
        if name == "visual":
            command.add_argument("--document", required=True)
            command.add_argument("--page", type=positive)
            command.add_argument("--pages")
            command.add_argument("--region", action="append")
            command.add_argument("--password-env")
            command.add_argument("--ocr", metavar="LANG")
            command.add_argument("--ocr-data", type=Path)
            command.add_argument("--ocr-timeout", type=positive, default=45)
            command.add_argument("--box", nargs=4, type=float, metavar=("X0", "Y0", "X1", "Y1"))
            command.add_argument("--overlay", action="store_true")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    started = time.time()
    try:
        result = run(args)
    except (AttributeError, IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        runtime_record(args, started, 1, None)
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    status = (args.command == "parse-pdf" and result["status"] == "failed") or (
        args.command == "check-contract" and not result["valid"]) or (
        args.command in {"audit", "repair"} and bool(result["errors"]))
    runtime_record(args, started, int(status), result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return int(status)


if __name__ == "__main__":
    sys.exit(main())
