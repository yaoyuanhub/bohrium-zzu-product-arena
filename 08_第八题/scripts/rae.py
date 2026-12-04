"""Inspect case materials and build an evidence-grounded research argument or bounded revision."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import re
import shutil
import subprocess
import sys
import tempfile
from bisect import bisect_right
from pathlib import Path

from graph import ArgumentGraph, TEXT_SUFFIXES, source_text
from primitives import bind_slot, clean_draft, load, local_file, norm, pointer_value, publish
from schema import MODES, SCHEMAS, TRACKS, contract_validate, validate

OUTLINE_MODES = {"full", "introduction", "related", "position"}
GAP_MODES = OUTLINE_MODES - {"related"}
PHASES = ("evidence", "checkpoint", "argument", "draft", "final")
REF_HEADING = r"(?im)^\s*(?:#{1,6}\s*)?(?:参考文献|references|bibliography)\s*[:：]?\s*$"
OUTPUT_RECORDS = ("evidence_ledger", "revision_log", "review_report",
                  "comparison_matrix", "gap_analysis", "argument_map")


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def emit(data):
    sys.stdout.buffer.write(dump(data).encode("utf-8"))


def write_json(path, data):
    path.write_bytes(dump(data).encode("utf-8"))


def explicit_mode(case):
    # Do not interpret an unrelated domain field as a mode.
    mode = case.get("task_mode")
    return mode if mode in MODES else None


def inspect(args):
    case = load(args.case)
    files = []
    for path in sorted(args.input.rglob("*")):
        if path.is_file():
            try:
                path.resolve().relative_to(args.input.resolve())
            except ValueError:
                continue
            files.append({"path": path.relative_to(args.input).as_posix(), "bytes": path.stat().st_size})
    task = args.input / "task.md"
    emit({"case_id": case["case_id"], "explicit_mode": explicit_mode(case),
          "task_file": "task.md" if task.is_file() else None,
          "embedded_task": case.get("task"), "output_contract": case.get("output_contract"),
          "files": files})


def index_material(args):
    path = local_file(args.input, args.path)
    suffix = path.suffix.lower()
    extract_name = args.extract or args.from_extract
    if extract_name and (suffix != ".pdf" or Path(extract_name).name != extract_name
                         or "/" in extract_name or "\\" in extract_name or not extract_name.endswith(".txt")):
        raise ValueError("PDF extract requires a plain .txt filename in the work directory")
    if args.from_extract:
        contents = local_file(args.work, args.from_extract).read_text(encoding="utf-8-sig")
        if not contents.strip():
            raise ValueError("empty PDF extract; use the readable original page or try rendering/OCR")
    elif args.extract:
        tool = shutil.which("pdftotext")
        if not tool:
            raise ValueError("pdftotext unavailable; use native PDF reader and provide original page references")
        converted = subprocess.run([tool, "-layout", "-enc", "UTF-8", str(path), "-"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=45)
        contents = converted.stdout.decode("utf-8")
        if not contents.strip():
            raise ValueError("PDF text layer empty; inspect pages with available OCR or rendering tools")
        args.work.mkdir(parents=True, exist_ok=True)
        (args.work / args.extract).write_bytes(converted.stdout)
    elif suffix in TEXT_SUFFIXES | {".json"}:
        contents = path.read_text(encoding="utf-8-sig")
    else:
        raise ValueError("Use the available native reader for this format")
    terms = [term.casefold() for term in args.term]
    if not terms and args.page is None:
        raise ValueError("supply a search term with --term or select a page with --page")
    if not 1 <= args.limit <= 80 or not 0 <= args.context <= 5:
        raise ValueError("limit must be 1..80 and context 0..5")
    pages = contents.split("\f")
    if len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    if args.page is not None and not 1 <= args.page <= len(pages):
        raise ValueError(f"page must be in 1..{len(pages)}")
    if args.after_line < 0 or (args.after_line and args.page is None):
        raise ValueError("--after-line is a nonnegative cursor used with --page")
    selection = enumerate(pages, 1) if args.page is None else [(args.page, pages[args.page - 1])]
    hits = []
    for page, value in selection:
        lines = value.splitlines()
        for index, line in enumerate(lines[args.after_line:], args.after_line):
            if terms and not any(term in line.casefold() for term in terms):
                continue
            context = args.context if terms else 0
            start = max(0, index - context)
            stop = min(len(lines), index + context + 1)
            hits.append({"page": page, "line": index + 1, "lines": [start + 1, stop],
                         "text": "\n".join(lines[start:stop])[:1400]})
    shown = hits[:args.limit]
    next_line = shown[-1]["line"] if args.page is not None and len(hits) > len(shown) else None
    emit({"path": args.path, "extract": extract_name, "terms": args.term, "page_count": len(pages),
          "next_after_line": next_line, "matches": shown, "total_hits": len(hits)})


def records(args, phase):
    case = load(args.case)
    task = load(args.work / "task_spec.json")
    errors = validate(task, SCHEMAS["task_spec"], "task_spec")
    if errors:
        raise ValueError("\n".join(errors))
    mode = task["mode"]
    if explicit_mode(case) and explicit_mode(case) != mode:
        raise ValueError("task_spec mode conflicts with the explicit case task_mode")
    expected = {"task_spec", "research_brief", "evidence_ledger"}
    if phase in {"argument", "draft", "final"} and mode in OUTLINE_MODES:
        expected.update(("comparison_matrix", "argument_map"))
        if mode in GAP_MODES:
            expected.add("gap_analysis")
    if phase in {"checkpoint", "draft", "final"}:
        expected.update(("delivery", "revision_log"))
    if phase == "final":
        expected.add("review_report")
    data = {"task_spec": task}
    for name in sorted(expected - {"task_spec"}):
        file = args.work / (name + ".json")
        if not file.is_file():
            errors.append(f"{name}.json is required for {mode}/{phase}")
            continue
        instance = load(file)
        errors.extend(validate(instance, SCHEMAS[name], name))
        data[name] = instance
    if errors:
        raise ValueError("\n".join(errors))
    case_id = case.get("case_id")
    if not case_id or any(v["case_id"] != case_id for v in data.values()):
        raise ValueError("missing or inconsistent case_id")
    return case, data


def constraints(graph, manuscript, checkpoint=False):
    spec = graph.data["task_spec"]
    body = re.split(REF_HEADING, manuscript, maxsplit=1)[0]
    limits = spec["length"]
    unit = limits["unit"]
    graph.need(limits["minimum"] <= limits["maximum"], "task_spec: inconsistent length limits")
    if unit != "none":
        target = body if limits["scope"] == "body" else manuscript
        if limits["scope"] == "body":
            target = re.sub(r"(?m)^#{1,6}\s+.*$", "", target)
            target = re.sub(r"\[\d+(?:[\s,–-]+\d+)*\]", "", target)
        count = {"words": lambda: len(re.findall(r"\b\w+(?:[-’']\w+)*\b", target)),
                 "han": lambda: len(re.findall(r"[\u3400-\u9fff]", target)),
                 "characters": lambda: len(target.strip())}[unit]()
        minimum = 0 if checkpoint else limits["minimum"]
        graph.need(minimum <= count <= limits["maximum"],
                   f"task_spec: {count} {unit} outside declared range")
    for heading in spec.get("required_headings", []):
        headings = re.findall(r"(?m)^\s*#{1,6}[ \t]+(.+)$", manuscript)
        graph.need(checkpoint or heading in headings, f"task_spec: required heading absent: {heading}")
    scope = spec.get("original_scope")
    expected = source_text(local_file(graph.input, scope["source"]), scope, graph.cache) if scope else ""
    placeholders = {}
    for lock in graph.index(spec["locks"], "locks").values():
        original = lock["original"]
        replacement = lock["replacement"]
        text = source_text(local_file(graph.input, lock["source"]), lock, graph.cache)
        graph.need(text.count(original) == 1, f"{lock['id']}: original is not unique in selected source")
        if scope:
            graph.need(expected.count(original) == 1, f"{lock['id']}: replacement lies outside original scope")
            placeholder = "\x00" + lock["id"] + "\x00"
            expected = expected.replace(original, placeholder, 1)
            placeholders[placeholder] = replacement
        else:
            graph.need(bool(replacement and replacement in manuscript),
                       f"{lock['id']}: locked or approved replacement text absent")
            if original != replacement:
                graph.review.append(f"{lock['id']}: verify adjacent unchanged content from raw case")
    for placeholder, replacement in placeholders.items():
        expected = expected.replace(placeholder, replacement)
    if scope:
        graph.need(expected == manuscript, "task_spec: manuscript changes outside approved replacements")
    elif graph.mode in {"edit", "citations"} and not spec["locks"]:
        graph.review.append("Manual scope verification needed. No exact original_scope or locked span declared.")
    if not manuscript.strip() and graph.status != "failed":
        graph.errors.append("empty editable deliverable")


def reviews(graph, manuscript):
    report = graph.data.get("review_report")
    revisions = graph.data["revision_log"]
    log = graph.index(revisions["changes"], "changes")
    uncertain = graph.index(revisions["uncertainties"], "uncertainties")
    issues = {}
    if report:
        graph.need(report["draft_sha256"] == digest(manuscript), "review_report: review is for a different draft")
        seen = Counter(row["track"] for row in report["reviews"])
        graph.need(seen == dict.fromkeys(TRACKS, 1), "review_report: supply each of the three tracks exactly once")
        for record in report["reviews"]:
            track = record["track"]
            if record["execution"] != "independent":
                graph.need(bool(record["limits"]), f"{track}: declare the scope of review isolation")
                graph.review.append(f"{track}: {record['execution']} ({record['reviewer']})")
            if record["execution"] == "unavailable":
                graph.need(not record["issues"], f"{track}: unavailable reviewer cannot report findings")
            if not record["issues"]:
                graph.need(bool(record["limits"]), f"{track}: record what could actually be checked")
            for key, issue in graph.index(record["issues"], "review issue").items():
                graph.need(key not in issues, f"review_report: repeated issue {key}")
                issues[key] = issue
                graph.links(issue["evidence"], graph.evidence, key)
                blocking = issue["must_fix"] or issue["severity"] == "critical"
                if blocking and issue["disposition"] == "open":
                    graph.errors.append(f"{key}: unresolved mandatory review issue")
                if blocking and issue["disposition"] == "accepted_limit":
                    graph.need(issue["severity"] != "critical" and graph.status != "complete" and bool(uncertain),
                               f"{key}: must-fix limit needs partial delivery and a stated uncertainty")
                if issue["disposition"] == "addressed":
                    graph.need(any(key in row["review_issues"] for row in log.values()),
                               f"{key}: addressed issue missing from revision_log")
    for key, row in log.items():
        graph.links(row["evidence"], graph.evidence, key)
        if report:
            graph.links(row["review_issues"], issues, key)
        graph.need(not row["after"] or row["after"] in manuscript, f"{key}: revised span absent from current draft")
        graph.need(bool(row["before"] != row["after"]), f"{key}: no-op change entry")
    for key, row in uncertain.items():
        graph.links(row["checked"], graph.evidence, key)
    if graph.status != "complete":
        graph.need(bool(uncertain), "partial/failed delivery requires a concrete uncertainty or failure cause")


def draft_and_data(args, phase, locations=None):
    case, data = records(args, phase)
    if phase not in {"checkpoint", "draft", "final"}:
        return case, data, None, data["task_spec"].get("status", "complete")
    delivery = data["delivery"]
    manuscript, spans = clean_draft((args.work / "marked.md").read_text(encoding="utf-8-sig"), locations)
    claims = data["evidence_ledger"]["claims"]
    if set(spans) != {row["id"] for row in claims}:
        raise ValueError("marked spans and ledger claim IDs must match exactly")
    for row in claims:
        row["span"] = spans[row["id"]]
    return case, data, manuscript, delivery["status"]


def verify(args, phase):
    case, data, manuscript, status = draft_and_data(args, phase)
    graph = ArgumentGraph(data, args.input, args.work, status)
    errors, notes = graph.run(manuscript)
    result = None
    if manuscript is not None:
        checkpoint = phase == "checkpoint"
        if checkpoint:
            graph.need(graph.mode in OUTLINE_MODES, "checkpoint is for drafting and positioning tasks")
            graph.need(status == "partial", "checkpoint requires partial status")
            graph.need(bool(graph.claims), "checkpoint requires at least one evidence-linked manuscript claim")
        constraints(graph, manuscript, checkpoint)
        reviews(graph, manuscript)
        delivery = data["delivery"]
        result = delivery["result"]
        bindings = delivery["bindings"]
        if any(b.startswith(a + "/") for a in bindings for b in bindings if a != b):
            errors.append("delivery: overlapping output bindings")
        additions = delivery.get("artifacts", [])
        name = args.name
        outputs = {name, "result.json", *(key + ".json" for key in OUTPUT_RECORDS if key in data)}
        for item in additions:
            if Path(item).name != item or "/" in item or "\\" in item or item in outputs:
                raise ValueError("artifact filename reserved or not a plain file: " + item)
            local_file(args.work, item)
        values = {"manuscript": manuscript, "artifact": name, "sources": data["evidence_ledger"]["papers"],
                  "evidence_ledger": data["evidence_ledger"], "changes": data["revision_log"]["changes"],
                  "uncertainties": data["revision_log"]["uncertainties"]}
        if "review_report" in data:
            values["review"] = data["review_report"]
        for pointer, key in bindings.items():
            if key != "review" or phase == "final":
                bind_slot(result, pointer, values[key])
        if delivery.get("status_pointer"):
            desired = delivery.get("status_values", {}).get(status, status)
            bind_slot(result, delivery["status_pointer"], desired)
        for key in ("status", "state"):
            if result.get(key) in ("complete", "ready", "partial", "failed"):
                canonical = "complete" if result[key] == "ready" else result[key]
                graph.need(status == canonical, f"delivery: {key} contradicts workflow status")
        graph.need(result.get("case_id") == case["case_id"], "result: case_id absent or changed")
        for key in case.get("required_artifacts", []) if isinstance(case.get("required_artifacts"), list) else []:
            if isinstance(key, str):
                graph.need(key in outputs or key in additions, f"result: missing required artifact {key}")
        failures, manual = contract_validate(case.get("output_contract"), result)
        errors.extend(failures)
        notes.extend(manual)
    report = {"valid": not errors, "phase": phase, "mode": graph.mode, "case_id": case["case_id"],
              "errors": errors, "manual_checks": list(dict.fromkeys(notes))}
    if manuscript is not None:
        report["draft_sha256"] = digest(manuscript)
    return report, data, manuscript, result


def review_claims(data, manuscript, locations, track):
    ledger = data["evidence_ledger"]
    evidence = {row["id"]: row for row in ledger["evidence"]}
    papers = {row["id"]: row for row in ledger["papers"]}
    line_breaks = [m.start() for m in re.finditer("\n", manuscript)]
    compare_ids = {cid for row in data.get("argument_map", {}).get("outline", [])
                   if row["role"] == "comparison" for cid in row["claims"]}
    rows, excerpts = [], {}
    for claim in ledger["claims"]:
        key, span = claim["id"], claim["span"]
        anchors = [evidence[eid] for eid in claim["evidence"] if eid in evidence]
        if track == "argument" and not (key in compare_ids or claim["role"] in
                                       {"comparison", "gap", "contribution", "prior"}):
            continue
        quantified = re.sub(r"\[\d+(?:[\s,–-]+\d+)*\]", "", span)
        has_number = bool(re.search(r"(?i)\d|\b(?:half|twice|percent|proportion|ratio)\b|半数|比率|倍", quantified))
        first = locations[key]
        lines = [bisect_right(line_breaks, first - 1) + 1,
                 bisect_right(line_breaks, first + len(span) - 2) + 1]
        rows.append({"id": key, "lines": lines, "role": claim["role"], "text": span,
                     "quantitative_readback": has_number or bool(claim.get("values"))
                     or any("metric" in a for a in anchors), "evidence": claim["evidence"]})
        for anchor in anchors:
            paper = papers.get(anchor["paper"], {})
            excerpts[anchor["id"]] = {"source": paper.get("path"), "work": paper.get("work"),
                                     "version": paper.get("version"), "access": paper.get("access"),
                                     "location": anchor["location"], "excerpt": anchor["quote"][:800],
                                     "excerpt_truncated": len(anchor["quote"]) > 800,
                                     "declared_conditions": anchor["conditions"],
                                     "declared_scope": anchor["scope"], "declared_metric": anchor.get("metric")}
    return {"claims": sorted(rows, key=lambda row: locations[row["id"]]), "source_excerpts": excerpts}


def review_packet(args):
    locations = {}
    case, data, manuscript, _ = draft_and_data(args, "draft", locations)
    task = data["task_spec"]
    guide = Path(__file__).resolve().parents[1] / "references" / "review.md"
    packet = {"track": args.track, "case_id": case["case_id"], "draft_sha256": digest(manuscript),
          "review_protocol": str(guide), "original_inputs": [str(args.input / p) for p in task["materials"]],
          "task": str(args.input / "task.md") if (args.input / "task.md").is_file() else case.get("task"),
          "case_contract": case.get("output_contract"), "manuscript": manuscript}
    if args.track in {"argument", "scientific"}:
        packet["readback"] = review_claims(data, manuscript, locations, args.track)
    emit(packet)


def build(args, phase="final"):
    report, data, manuscript, result = verify(args, phase)
    if not report["valid"]:
        emit(report)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        stage = Path(tmp)
        (stage / args.name).write_bytes(manuscript.encode("utf-8"))
        for key in OUTPUT_RECORDS:
            if key in data:
                write_json(stage / (key + ".json"), data[key])
        write_json(stage / "result.json", result)
        additions = data["delivery"].get("artifacts", [])
        for name in additions:
            shutil.copyfile(args.work / name, stage / name)
        names = sorted(p.name for p in stage.iterdir() if p.name != "result.json")
        names.append("result.json")
        if phase == "checkpoint" and any((args.out / name).exists() for name in names):
            raise ValueError("checkpoint would overwrite a deliverable; use the existing output and continue in work")
        publish(stage, args.out, names)
    emit(report)
    return 0


def main():
    router = argparse.ArgumentParser(description=__doc__)
    sub = router.add_subparsers(dest="command", required=True)
    for command in ("inspect", "index", "check", "review-packet", "checkpoint", "build"):
        parser = sub.add_parser(command)
        parser.add_argument("--input", type=Path, default=Path("/input"))
        parser.add_argument("--case", type=Path)
        parser.add_argument("--work", type=Path, default=Path("/app/work"))
        if command in {"check", "checkpoint", "build"}:
            parser.add_argument("--name", default="manuscript.md")
        if command == "check":
            parser.add_argument("--phase", choices=PHASES, default="final")
        if command in {"checkpoint", "build"}:
            parser.add_argument("--out", type=Path, default=Path("/app/output"))
        if command == "review-packet":
            parser.add_argument("track", choices=TRACKS)
        if command == "index":
            parser.add_argument("path")
            parser.add_argument("--term", action="append", default=[])
            parser.add_argument("--limit", type=int, default=30)
            parser.add_argument("--context", type=int, default=1)
            parser.add_argument("--page", type=int)
            parser.add_argument("--after-line", type=int, default=0)
            extract = parser.add_mutually_exclusive_group()
            extract.add_argument("--extract")
            extract.add_argument("--from-extract")
    args = router.parse_args()
    args.case = args.case or args.input / "case.json"
    try:
        if hasattr(args, "name") and not re.fullmatch(r"[^\\/:]+\.(?:md|tex|txt)", args.name):
            raise ValueError("--name requires a plain .md/.tex/.txt filename")
        if args.command == "inspect":
            return inspect(args)
        if args.command == "index":
            return index_material(args)
        if args.command == "review-packet":
            return review_packet(args)
        if args.command == "build":
            return build(args)
        if args.command == "checkpoint":
            return build(args, "checkpoint")
        report, _, _, _ = verify(args, args.phase)
        emit(report)
        return int(not report["valid"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, subprocess.SubprocessError) as exc:
        emit({"valid": False, "errors": [str(exc)]})
        return 1


if __name__ == "__main__":
    sys.exit(main())
