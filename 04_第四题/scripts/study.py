"""Load a case, read bounded evidence, compile batches, and deliver its contract."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import subprocess
import sys

from common import atomic, digest, encode, load, save, under
from contract import at, consistency, contract, project, shape
from exports import claims_text, rdf_text
from ledger import compile_batches, resolve_files
from materials import catalog, index_tree, IMAGE


def timestamp():
    return datetime.now(timezone.utc)


def work_file(work, name):
    return under(work, name + ".json")


def task_path(root):
    return under(root, "task.md")


def safe_roots(source, work, output):
    pairs = [(source, work), (source, output), (work, output)]
    if any(a.is_relative_to(b) or b.is_relative_to(a) for a, b in pairs):
        raise ValueError("Use separate, non-nested input, work and output roots")


def delivery_paths(spec, output):
    result_path = under(output, spec["result_file"])
    needed = {name: under(output, name) for name in spec["files"] if name != spec["result_file"]}
    if result_path in needed.values() or len(set(needed.values())) != len(needed):
        raise ValueError("Output file names resolve to duplicate paths")
    return result_path, needed


def validate_extra_paths(result_path, required, artifacts):
    paths = [result_path, *required.values(), *artifacts.keys()]
    unique = set(paths)
    if result_path in artifacts or any(path in prior.parents for prior in unique for path in unique if path != prior):
        raise ValueError("Output files conflict with each other")


def load_case(args):
    root, work, output = (Path(path).resolve() for path in (args.input, args.work, args.out))
    safe_roots(root, work, output)
    case_file = under(root, "case.json")
    case = load(case_file)
    if "case_id" not in case:
        raise ValueError("case.json requires case_id")
    contract_data = contract(case, args.exact_fields)
    result_path, needed = delivery_paths(contract_data, output)
    validate_extra_paths(result_path, needed, {})
    session = {"input": str(root), "work": str(work), "out": str(output),
               "case_sha256": digest(case_file), "started_utc": timestamp().isoformat(),
               "task_sha256": digest(task_path(root)) if task_path(root).is_file() else None,
               "selected": sorted(set(args.file)) if args.file else None,
               "exact_fields": args.exact_fields}
    session_path = work_file(work, "session")
    if session_path.exists():
        old = load(session_path)
        if {k: v for k, v in old.items() if k != "started_utc"} != {k: v for k, v in session.items() if k != "started_utc"}:
            raise ValueError("Existing session has different inputs/options; use a new work directory")
        session = old
        if work_file(work, "index").exists():
            resolve_files(session, load(work_file(work, "index")))
    else:
        save(session_path, session)
    read_state = work_file(work, "state")
    if not read_state.exists():
        save(read_state, {"case_id": case["case_id"], "status": "partial", "sources": [],
                          "uncertainty": [], "changes": [], "scope": [], "skips": {}})
    empty = {"case_id": case["case_id"], "status": "undetermined", "answers": [], "findings": [],
             "evidence": [], "sources": [], "changes": [],
             "uncertainty": [{"type": "reading_in_progress", "detail": "No source has been verified yet."}],
             "local_ids": {}}
    initial = project(empty, contract_data)
    errors, mode = shape(initial, contract_data)
    contract_data["initial_errors"] = errors
    contract_data["initial_validation"] = mode
    save(work_file(work, "contract"), contract_data)
    (work / "batches").mkdir(exist_ok=True)
    checkpoint = False
    if not result_path.exists() and not work_file(work, "projected").exists():
        save(work_file(work, "projected"), initial)
        meaningful = ("status" in initial or "uncertainty" in initial) and "case_id" in initial
        if not errors and meaningful and not needed:
            save(result_path, initial)
            checkpoint = True
    index = index_tree(root, case, args.file)
    cat = catalog(index, case)
    save(work_file(work, "index"), index)
    save(work_file(work, "catalog"), cat)
    previews = []
    remaining = 1200
    for unit in sorted(cat["spans"], key=lambda s: -s["candidate_rank"]):
        if not unit["candidate_rank"] or remaining <= 0 or len(previews) == 10:
            break
        text = index["documents"][unit["file"]]["blocks"][unit["locator"]]["text"][unit["start"]:unit["end"]]
        length = min(remaining, 270)
        previews.append(dict(unit, text=text[:length], preview_complete=len(text) <= length))
        remaining -= min(length, len(text))
    return {"contract": contract_data, "candidate_previews": previews, "files": cat["files"],
            "works": cat["works"], "warnings": index["warnings"][:30],
            "warning_count": len(index["warnings"]), "initial_result_written": checkpoint}


def values(opts):
    return {v.strip() for group in opts or [] for v in group.split(",") if v.strip()}


def read_case(args):
    work = Path(args.work).resolve()
    cat = load(work_file(work, "catalog"))
    index = load(work_file(work, "index"))
    files = {f["file"] for f in cat["files"] if not args.file or args.file in (f["id"], f["file"])}
    if args.paper:
        files &= {f["file"] for f in cat["files"] if f["work"] == args.paper}
    locs, selected = values(args.locator), values(args.span)
    units = [s for s in cat["spans"] if s["file"] in files and
             (not args.section or s["section"].casefold() == args.section.casefold()) and
             (not locs or s["locator"] in locs) and (not selected or s["id"] in selected) and
             (not args.candidates or locs or selected or s["candidate_rank"])]
    if args.candidates and not (locs or selected):
        units.sort(key=lambda s: -s["candidate_rank"])
    all_matches = {s["id"] for s in units}
    if args.part < 1 or not 1 <= args.limit <= 12000:
        raise ValueError("part must be positive and limit between 1 and 12000")
    left, right = (args.part - 1) * args.limit, args.part * args.limit
    matches, offset = [], 0
    for unit in units:
        length = unit["end"] - unit["start"]
        if offset < right and offset + length > left:
            start = unit["start"] + max(0, left - offset)
            end = unit["start"] + min(length, right - offset)
            block = index["documents"][unit["file"]]["blocks"][unit["locator"]]
            details = {k: block[k] for k in ("physical_page", "printed_label", "original_id",
                       "row", "column", "cells", "row_label", "header_rows") if k in block}
            matches.append(dict(unit, **details, start=start, end=end, span_start=unit["start"],
                                span_end=unit["end"], text=block["text"][start:end]))
        offset += length
    visual = [{"file": name, "locator": loc, "flags": block["flags"], "physical_page": block.get("physical_page")}
              for name in sorted(files) for loc, block in index["documents"][name]["blocks"].items()
              if (not locs or loc in locs) and set(block["flags"]) & {"no_text_layer", "visual_review"}]
    return {"part": args.part, "next_part": args.part + 1 if offset > right else None,
            "total_original_characters": offset, "units": matches, "visual_review": visual,
            "requested_spans_not_matched": sorted(selected - all_matches),
            "requested_locators_not_matched": sorted(locs - {s["locator"] for s in units} -
                                                     {s["locator"] for s in visual})}


def new_artifacts(ledger, spec, output, rdf_arg, claims_arg):
    artifacts, checks = {}, []
    result_path, required = delivery_paths(spec, output)
    for path in required.values():
        if path.suffix.lower() in {".nq", ".trig", ".jsonld"}:
            fmt = path.suffix.lower()[1:]
            artifacts[path], mode = rdf_text(ledger, fmt)
            checks.append({"at": str(path.relative_to(output)), "validation": mode})
        elif path.suffix.lower() in {".csv", ".jsonl"} and re.search(r"claim|finding|assert", path.stem, re.I):
            artifacts[path] = claims_text(ledger, path.suffix.lower()[1:])
        elif path.suffix.lower() == ".json" and path.stem in {"ledger", "evidence", "sources"}:
            payload = ledger if path.stem == "ledger" else ledger[path.stem]
            artifacts[path] = encode(payload) + "\n"
        else:
            raise ValueError(f"Required custom artifact needs a task-specific delivery: {path.name}")
    if rdf_arg:
        path = next((p for p in artifacts if p.suffix == "." + rdf_arg), under(output, "nanopubs." + rdf_arg))
        if path not in artifacts:
            artifacts[path], mode = rdf_text(ledger, rdf_arg)
            checks.append({"at": str(path.relative_to(output)), "validation": mode})
    if claims_arg:
        path = next((p for p in artifacts if p.suffix == "." + claims_arg), under(output, "claims." + claims_arg))
        artifacts.setdefault(path, claims_text(ledger, claims_arg))
    validate_extra_paths(result_path, required, artifacts)
    return result_path, artifacts, checks


def build_case(args):
    work = Path(args.work).resolve()
    session, state, index, cat, spec = (load(work_file(work, name)) for name in
                                       ("session", "state", "index", "catalog", "contract"))
    output = Path(session["out"])
    resolve_files(session, index)
    case = load(under(session["input"], "case.json"))
    batches, read_errors = [], []
    for path in sorted((work / "batches").glob("*.json")):
        try:
            batches.append((path.name, load(under(work, "batches/" + path.name))))
        except (ValueError, OSError) as exc:
            read_errors.append(at(path.name, str(exc)))
    if read_errors and state.get("status") == "success":
        state["status"] = "partial"
    ledger, quality = compile_batches(index, cat, case, state, batches)
    quality["check"].extend(read_errors)
    ledger["uncertainty"].extend({"type": "unreadable_batch", **row} for row in read_errors)
    if args.checkpoint and ledger["status"] == "success":
        ledger["status"] = "partial"
        ledger["uncertainty"].append({"type": "checkpoint", "detail": "Final review is pending."})
    try:
        fields = load(args.fields) if args.fields else None
        custom = load(args.result) if args.result else None
        if args.fields and not isinstance(fields, dict) or args.result and not isinstance(custom, dict):
            raise ValueError("--fields and --result must contain objects")
        candidate = project(ledger, spec, fields=fields, custom=custom)
    except (ValueError, TypeError, OSError) as exc:
        candidate = None
        quality["contract_errors"].append(at("$", str(exc)))
    if candidate is not None:
        save(work_file(work, "projected"), candidate)
        errors, mode = shape(candidate, spec)
        quality["validation"] = mode
        quality["contract_errors"].extend(errors + consistency(candidate, ledger))
    saved = False
    if not quality["contract_errors"]:
        try:
            result_path, artifacts, checks = new_artifacts(ledger, spec, output, args.rdf, args.claims_export)
            resolve_files(session, index)
            for path, content in sorted(artifacts.items()):
                atomic(path, content)
            save(result_path, candidate)
            quality["artifacts"] = checks
            saved = True
        except (OSError, ValueError, RuntimeError) as exc:
            quality["contract_errors"].append(at("$output", str(exc)))
    save(work_file(work, "ledger"), ledger)
    save(work_file(work, "quality"), quality)
    return {"delivered": saved, "status": ledger["status"], "claims": len(ledger["findings"]),
            "evidence": len(ledger["evidence"]), "check": quality["check"], "review_count": len(quality["review"]),
            "uncovered_count": len(quality["uncovered"]), "contract_errors": quality["contract_errors"]}


def budget(args):
    session = load(work_file(Path(args.work), "session"))
    elapsed = round((timestamp() - datetime.fromisoformat(session["started_utc"])).total_seconds(), 2)
    if args.requests is not None and args.requests < 0:
        raise ValueError("requests cannot be negative")
    requests = max(0, 64 - args.requests) if args.requests is not None else None
    seconds = max(0, round(900 - elapsed, 2))
    return {"elapsed_seconds": elapsed, "seconds_remaining": seconds, "requests_remaining": requests,
            "finish_now": seconds <= 150 or (requests is not None and requests <= 10)}


def render(args):
    work = Path(args.work).resolve()
    index = load(work_file(work, "index"))
    session = load(work_file(work, "session"))
    resolve_files(session, index)
    cat = load(work_file(work, "catalog"))
    file = next((x for x in cat["files"] if args.file in (x["id"], x["file"])), None)
    if file is None or args.page < 1:
        raise ValueError("Choose an indexed file and positive page number")
    src = under(session["input"], file["file"])
    locator = f"pdf-page:{args.page}" if src.suffix.lower() == ".pdf" else "image:1"
    block = index["documents"][file["file"]]["blocks"].get(locator)
    if block is None or (locator == "image:1" and (args.page != 1 or src.suffix.lower() not in IMAGE)):
        raise ValueError("Requested visual page is not indexed")
    dst = under(work, f"visual/{file['id']}-{args.page}.png")
    dst.parent.mkdir(exist_ok=True)
    if locator.startswith("pdf"):
        tool = shutil.which("pdftoppm")
        attempt = (subprocess.run([tool, "-f", str(args.page), "-l", str(args.page), "-r", "150",
                                   "-singlefile", "-png", str(src), str(dst.with_suffix(""))],
                                  capture_output=True, timeout=45) if tool else None)
        if attempt is not None and attempt.returncode == 0 and dst.is_file():
            method = "pdftoppm at 150 DPI"
        else:
            try:
                import fitz
            except ImportError as exc:
                raise ValueError(f"Open the original at {locator}; install pdftoppm or PyMuPDF to render") from exc
            with fitz.open(src) as pdf:
                pdf[args.page-1].get_pixmap(dpi=150).save(dst)
            method = "PyMuPDF at 150 DPI"
    else:
        dst = src
        method = "original visual attachment"
    answer = {"file": file["file"], "locator": locator, "image": str(dst), "method": method, "flags": block["flags"]}
    if args.ocr:
        if not set(block["flags"]) & {"no_text_layer", "character_decode_review", "verify_columns_on_page",
                                     "verify_pdf_reading_order", "visual_review"}:
            raise ValueError("OCR is reserved for reviewed pages with missing or suspect extraction")
        if not re.fullmatch("[A-Za-z0-9_+]+", args.ocr):
            raise ValueError("Invalid OCR language code")
        tesseract = shutil.which("tesseract")
        if not tesseract:
            answer["ocr"] = {"status": "unavailable", "next": "Use the rendered image to verify the region manually."}
        else:
            process = subprocess.run([tesseract, str(dst), "stdout", "-l", args.ocr],
                                     check=True, capture_output=True, timeout=45)
            transcript = under(work, f"visual/{file['id']}-{args.page}.ocr.txt")
            atomic(transcript, process.stdout.decode("utf-8", errors="replace"))
            answer["ocr"] = {"view": "tesseract-full-page", "language": args.ocr, "text": str(transcript),
                             "verification": "Confirm suspect digits, signs and labels on the original image."}
    return answer


def add_build_flags(parser):
    parser.add_argument("--checkpoint", action="store_true")
    supplied = parser.add_mutually_exclusive_group()
    supplied.add_argument("--fields", type=Path)
    supplied.add_argument("--result", type=Path)
    parser.add_argument("--rdf", choices=("nq", "trig", "jsonld"))
    parser.add_argument("--claims-export", choices=("csv", "jsonl"))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    cli = commands.add_parser("load")
    cli.add_argument("--input", required=True)
    cli.add_argument("--out", required=True)
    cli.add_argument("--file", action="append")
    cli.add_argument("--exact-fields", action="store_true")
    cli = commands.add_parser("read")
    cli.add_argument("--file")
    cli.add_argument("--paper")
    cli.add_argument("--section")
    cli.add_argument("--locator", action="append")
    cli.add_argument("--span", action="append")
    cli.add_argument("--candidates", action="store_true")
    cli.add_argument("--part", type=int, default=1)
    cli.add_argument("--limit", type=int, default=7200)
    add_build_flags(commands.add_parser("build"))
    commands.add_parser("budget").add_argument("--requests", type=int)
    cli = commands.add_parser("render")
    cli.add_argument("--file", required=True)
    cli.add_argument("--page", type=int, default=1)
    cli.add_argument("--ocr")
    for command in commands.choices.values():
        command.add_argument("--work", required=True)
    args = parser.parse_args()
    operations = {"load": load_case, "read": read_case, "build": build_case, "budget": budget, "render": render}
    try:
        answer = operations[args.operation](args)
        print(encode(answer))
        return 0 if answer.get("delivered", True) else 2
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(encode({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
