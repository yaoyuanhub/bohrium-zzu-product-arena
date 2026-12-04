"""Load a case, read bounded evidence, compile batches, and deliver its contract."""
import argparse
import csv
from datetime import datetime, timezone
from io import StringIO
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
from ocr import options as ocr_options, scan_page, validate as validate_ocr
from tables import match_tables, materialize, table_text


def timestamp():
    return datetime.now(timezone.utc)


def work_file(work, name):
    return under(work, name + ".json")


def metrics(work, operation, started, result):
    if not work_file(work, "session").is_file():
        return
    path = work_file(work, "metrics")
    snapshot = load(path) if path.exists() else {"tool_calls": [], "model_requests": None}
    clock = load(work_file(work, "session"))["started_utc"]
    elapsed = round((timestamp() - datetime.fromisoformat(clock)).total_seconds(), 3)
    snapshot["tool_calls"].append({"operation": operation,
                                   "seconds": round((timestamp() - started).total_seconds(), 3),
                                   "elapsed_since_load": elapsed, "ok": "error" not in result and result.get("delivered", True)})
    if result.get("delivered") and result.get("verified_claims"):
        snapshot.setdefault("first_evidenced_delivery_seconds", elapsed)
    if result.get("delivered") and result.get("status") == "success":
        snapshot["latest_complete_delivery_seconds"] = elapsed
    if operation == "budget" and result.get("model_requests_observed") is not None:
        snapshot["model_requests"] = {"observed": result["model_requests_observed"], "source": "caller"}
    save(path, snapshot)


def record_metrics(work, operation, started, result):
    try:
        metrics(Path(work).resolve(), operation, started, result)
    except (OSError, ValueError, KeyError) as exc:
        result["metrics_warning"] = str(exc)


def read_surface(cat, index, explicit=False):
    if explicit:
        return cat["spans"]
    structured = {name for name, doc in index["documents"].items()
                  if any(key.startswith(("pdf-block:","pdf-ocr:")) for key in doc["blocks"])}
    return [span for span in cat["spans"] if
            not (span["file"] in structured and span["locator"].startswith("pdf-page:"))
            and span["kind"] not in {"margin","table_row","table_header","table_cell"}]


def material_outline(index):
    outline = {}
    for name, document in index["documents"].items():
        sections, figures = {}, []
        for locator, block in document["blocks"].items():
            if block["kind"] in {"heading", "paragraph", "caption"} and block["section"]:
                sections.setdefault(block["section"], locator)
            key = block.get("figure")
            if not key and block["kind"] == "caption":
                matched = re.search(r"(?i)/(fig(?:ure)?|table|图|表)\s*(\d+[a-z]?)", locator)
                if matched:
                    key = ("table:" if matched[1].lower() in {"table", "表"} else "figure:") + matched[2].lower()
            if key:
                figures.append({"id": key, "locator": locator, "page": block.get("physical_page")})
        for obj in document.get("objects",[]):
            if obj["kind"] in {"figure","equation","table_candidate"}:
                figures = [entry for entry in figures if entry["locator"]!=obj.get("locator")]
                figures.append(obj)
        for table in match_tables(document,"all"):
            item = {"id":table["id"],"aliases":table.get("aliases",[]),"locator":table.get("caption"),
                    "pages":[page["page"] for page in table.get("pages",[])],"row_count":len(table["rows"]),
                    "kind":"table"}
            figures = [entry for entry in figures if entry["locator"] is None or entry["locator"]!=item["locator"]]
            figures.append(item)
        outline[name] = {"sections": sections, "figures_tables": figures,
                         "physical_page_count":len(document.get("pages",{})),
                         "ocr_pages":{p:d["ocr"]["status"] for p,d in document.get("pages",{}).items()
                                      if d["ocr"]["status"]!="native_text_sufficient"},
                         "pdf_blocks": sum(key.startswith("pdf-block:") for key in document["blocks"]),
                         "layout_warning": document.get("layout_warning")}
    return outline


def task_modes(case, text):
    explicit = case.get("task_mode")
    if isinstance(explicit, str) and explicit.strip():
        return [explicit]
    patterns = {
        "answer": r"\b(?:answer|what|which|how many|give|report)\b|回答|多少|哪些",
        "extract": r"\b(?:extract|list|enumerate)\b|抽取|提取|列出",
        "verify": r"\b(?:verify|check|adjudicate|verdict)\b|核验|核对|判断",
    }
    return [kind for kind, pattern in patterns.items() if re.search(pattern, text, re.I)]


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
    settings = ocr_options(args)
    validate_ocr(settings)
    index = index_tree(root, case, args.file, ocr_settings=settings, cache=work / "visual" / "ocr")
    task = task_path(root).read_text(encoding="utf-8-sig") if task_path(root).is_file() else ""
    cat = catalog(index, case, task)
    outline = material_outline(index)
    save(work_file(work, "outline"), outline)
    save(work_file(work, "index"), index)
    save(work_file(work, "catalog"), cat)
    previews = []
    remaining = 1200
    for unit in sorted(read_surface(cat, index), key=lambda s: -s["candidate_rank"]):
        if not unit["candidate_rank"] or remaining <= 0 or len(previews) == 10:
            break
        text = index["documents"][unit["file"]]["blocks"][unit["locator"]]["text"][unit["start"]:unit["end"]]
        length = min(remaining, 270)
        previews.append(dict(unit, text=text[:length], preview_complete=len(text) <= length))
        remaining -= min(length, len(text))
    brief = {name: dict(record, sections=dict(list(record["sections"].items())[:10]),
                        figures_tables=record["figures_tables"][:8]) for name, record in outline.items()}
    state = load(read_state)
    required_reading = state.get("scope") or case.get("scope",case.get("required_reading",[]))
    return {"contract": contract_data, "task_modes_hint": task_modes(case, task), "candidate_previews": previews,
            "required_reading":required_reading,"recommended_reading":[p["id"] for p in previews[:5]],
            "files": cat["files"], "outline": brief,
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
    figure = args.figure or args.object
    if args.format != "json" and not args.table:
        raise ValueError("--format applies to a table query")
    selected_tables, selected_objects = [], []
    page_filter = set(args.page or [])
    if args.table:
        if args.table_rows < 1 or args.table_rows > 500:
            raise ValueError("--table-rows must be 1–500")
        for name in sorted(files):
            doc = index["documents"][name]
            for table in match_tables(doc,args.table.casefold()):
                record = materialize(doc,table,args.row,args.cell)
                if page_filter:
                    record["rows"] = [r for r in record["rows"] if r.get("physical_page") in page_filter]
                    record["row_found"] = any(r["kind"]=="data" for r in record["rows"])
                selected_tables.append(record)
        if args.format != "json":
            return {"rendered_table":table_text(selected_tables,args.format)}
        if not args.row:
            first = max(0,args.part-1)*args.table_rows
            for record in selected_tables:
                data = [row for row in record["rows"] if row["kind"]=="data"]
                record["total_data_rows"] = len(data)
                last = first+args.table_rows
                record["next_table_part"] = args.part+1 if last<len(data) else None
                record["rows"] = [row for row in record["rows"] if row["kind"]=="header"]+data[first:last]
        for record in selected_tables:
            record["table"] = {key:value for key,value in record["table"].items() if key!="rows"}
        related = {r["id"] for item in selected_tables for r in item["rows"]}
        related |= {c["locator"] for item in selected_tables for r in item["rows"] for c in r["cells"]
                    if c and c.get("locator")}
        locs = locs & related if locs else related
        if not locs:
            files.clear()
    if figure:
        outline = load(work_file(work, "outline")) if work_file(work, "outline").exists() else material_outline(index)
        selected_objects = [dict(obj,file=name,selected_panel=obj.get("panels",{}).get(args.panel))
                            for name in sorted(files) for obj in outline[name]["figures_tables"]
                            if (obj["id"]==figure.casefold() or figure.casefold() in obj.get("aliases",[]))
                            and (not page_filter or obj.get("page") in page_filter)]
        found = {f["locator"] for f in selected_objects if f.get("locator")}
        files &= {obj["file"] for obj in selected_objects}
        locs = (locs & found) if locs else found
        if not locs:
            files.clear()
    units = [s for s in read_surface(cat, index, bool(locs or selected)) if s["file"] in files and
             (not args.section or s["section"].casefold() == args.section.casefold()) and
             (not args.paragraph or args.paragraph == s["locator"] or
              args.paragraph == s.get("paragraph_id") and s["kind"] not in {"heading","metadata"}) and
             (not page_filter or index["documents"][s["file"]]["blocks"][s["locator"]].get("physical_page") in page_filter) and
             (not locs or s["locator"] in locs) and (not selected or s["id"] in selected) and
             (not args.candidates or locs or selected or s["candidate_rank"])]
    if args.candidates and not (locs or selected):
        units.sort(key=lambda s: -s["candidate_rank"])
    all_matches = {s["id"] for s in units}
    if args.part < 1 or not 1 <= args.limit <= 12000:
        raise ValueError("part must be positive and limit between 1 and 12000")
    text_part = 1 if args.table and not args.row else args.part
    left, right = (text_part - 1) * args.limit, text_part * args.limit
    matches, offset = [], 0
    for unit in units:
        length = unit["end"] - unit["start"]
        if offset < right and offset + length > left:
            start = unit["start"] + max(0, left - offset)
            end = unit["start"] + min(length, right - offset)
            block = index["documents"][unit["file"]]["blocks"][unit["locator"]]
            details = {k: block[k] for k in ("physical_page", "printed_label", "original_id",
                       "row", "column", "cells", "row_label", "header_rows", "bbox", "block_id",
                       "figure", "figure_hint", "continuation_from", "page_offset", "view", "extractor_version",
                       "table_id","row_id","headers","notes","words","ocr")
                       if k in block}
            matches.append(dict(unit, **details, start=start, end=end, span_start=unit["start"],
                                span_end=unit["end"], text=block["text"][start:end]))
        offset += length
    visual = [{"file": name, "locator": loc, "flags": block["flags"], "physical_page": block.get("physical_page")}
              for name in sorted(files) for loc, block in index["documents"][name]["blocks"].items()
              if (not locs or loc in locs) and set(block["flags"]) & {"no_text_layer", "visual_review"}]
    pages = [{"file":name, **{key:val for key,val in page.items() if key!="ocr"},
              "ocr":{key:val for key,val in page["ocr"].items() if key!="lines"}}
             for name in sorted(files) for p,page in index["documents"][name].get("pages",{}).items()
             if page_filter and int(p) in page_filter]
    reading = [item for name in sorted(files) for item in index["documents"][name].get("reading_connections",[])
               if any(part["locator"] in {row["locator"] for row in matches} for part in item["parts"])]
    next_part = args.part+1 if offset>right and not args.table else None
    return {"part": args.part, "next_part":next_part,
            "requested_figure": figure,
            "tables":selected_tables,"objects":selected_objects,"pages":pages,"reading_connections":reading,
            "missing":[str(value) for value,matched in ((args.table,bool(selected_tables) and
                       any(t["row_found"] for t in selected_tables)),(figure,bool(selected_objects)),
                       (args.panel,any(o["selected_panel"] for o in selected_objects)),
                       (args.paragraph,bool(units))) if value and not matched]+[str(page) for page in
                       sorted(page_filter-{p["physical_page"] for p in pages})],
            "total_original_characters": offset, "units": matches, "visual_review": visual,
            "requested_spans_not_matched": sorted(selected - all_matches),
            "requested_locators_not_matched": sorted(locs - {s["locator"] for s in units} -
                                                     {s["locator"] for s in visual})}


def new_artifacts(ledger, spec, output, rdf_arg, claims_arg, export_all=False, quality=None):
    artifacts, checks = {}, []
    result_path, required = delivery_paths(spec, output)
    paths = list(required.values())
    if export_all:
        for name in ("nanopubs.nq","nanopubs.trig","nanopubs.jsonld","claims.csv","claims.jsonl",
                     "quality.json","report.md","tables.json","tables.html"):
            path = under(output,name)
            if path not in paths:
                paths.append(path)
    for path in paths:
        if path.suffix.lower() in {".nq", ".trig", ".jsonld"}:
            fmt = path.suffix.lower()[1:]
            artifacts[path], mode = rdf_text(ledger, fmt)
            checks.append({"at": str(path.relative_to(output)), "validation": mode})
        elif path.suffix.lower() in {".csv", ".jsonl"} and re.search(r"claim|finding|assert", path.stem, re.I):
            artifacts[path] = claims_text(ledger, path.suffix.lower()[1:])
        elif path.suffix.lower() == ".json" and path.stem in {"ledger", "evidence", "sources", "tables","verdicts"}:
            payload = ledger if path.stem == "ledger" else ledger[path.stem]
            artifacts[path] = encode(payload) + "\n"
        elif path.name == "quality.json":
            artifacts[path] = encode(quality if quality is not None else {"status":ledger["status"],
                                                                         "uncertainty":ledger["uncertainty"]})+"\n"
        elif path.name in {"tables.md","tables.html"}:
            artifacts[path] = table_text(ledger.get("tables",[]),path.suffix[1:])
        elif path.name == "report.md":
            lines = ["# Evidence report","","Case: "+str(ledger["case_id"]),
                     "State: "+ledger["status"],""]
            for claim in ledger["findings"]:
                lines.append(f'- {claim["id"]} {claim["statement"]}')
                for witness in claim["evidence"]:
                    lines.append(f'  - {witness["role"]} {witness["file"]} / {witness["locator"]} ({witness["id"]})')
            for verdict in ledger.get("verdicts",[]):
                lines.append(f'- {verdict["verdict"]} · {verdict["given_claim"]} · {verdict["reason"]}')
            artifacts[path] = "\n".join(lines)+"\n"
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
            result_path, artifacts, checks = new_artifacts(ledger, spec, output, args.rdf, args.claims_export,
                                                          args.export_all,quality)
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
            "verified_claims": len(ledger["findings"]) - len(ledger.get("pending_claim_ids", [])),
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
            "model_requests_observed": args.requests,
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
    document = index["documents"][file["file"]]
    if args.object:
        requested = args.object.casefold()
        objects = [obj for obj in document.get("objects",[]) if requested==obj["id"] or requested in obj.get("aliases",[])]
        for table in match_tables(document,requested):
            objects.extend(dict(obj,id=table["id"],panels={}) for obj in table.get("pages",[]))
        if len(objects)>1:
            objects = [obj for obj in objects if obj["page"]==args.page]
        if len(objects)!=1:
            raise ValueError("Object not unique; select the indexed object and physical page")
        target = objects[0]
        region = target.get("panels",{}).get(args.panel) if args.panel else target.get("bbox")
        if not region:
            raise ValueError("Object or panel has no verified geometric region; render its page")
        import fitz
        ocr_render = {"dpi":max(100,args.dpi),"language":args.ocr or "eng",
                      "enabled":True,"pages":[],"seconds":45}
        if not 100 <= args.dpi <= 600:
            raise ValueError("DPI must be 100–600 for an object render")
        with fitz.open(src) as pdf:
            page = pdf[target["page"]-1]
            page.set_rotation(0)
            rect = fitz.Rect(*[v*d for v,d in zip(region,[page.rect.width,page.rect.height]*2)])
            object_name = re.sub(r"[^A-Za-z0-9._-]+","-",target["id"])
            panel_name = f"-{args.panel}" if args.panel else ""
            dest = under(work,f"visual/{file['id']}-{target['page']}-{object_name}{panel_name}"
                         f"-{'crop' if args.crop else 'preview'}.png")
            dest.parent.mkdir(exist_ok=True)
            if args.crop:
                pix = page.get_pixmap(clip=rect,dpi=args.dpi)
            else:
                annotated = page.add_rect_annot(rect)
                annotated.set_colors(stroke=(0.9,0,0))
                annotated.update()
                pix = page.get_pixmap(dpi=args.dpi)
            pix.save(dest)
            result = {"image":str(dest),"object":target["id"],"physical_page":target["page"],"region":region}
            if args.ocr:
                if not args.crop:
                    page.delete_annot(annotated)
                try:
                    result["ocr"] = scan_page(page,ocr_render,45,region,dest.parent,dest.stem+"-ocr")
                except (ValueError,RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
                    result["ocr"] = {"status":"engine_unavailable_or_failed","detail":str(exc)}
            return result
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
        if locator.startswith("pdf"):
            import fitz
            bounds = [float(val) for val in args.region.split(",")] if args.region else None
            if bounds and not (len(bounds)==4 and 0<=bounds[0]<bounds[2]<=1 and 0<=bounds[1]<bounds[3]<=1):
                raise ValueError("--region needs normalized left,top,right,bottom")
            settings = {"dpi":max(100,args.dpi),"language":args.ocr,"enabled":True,"pages":[],"seconds":45}
            validate_ocr(settings)
            with fitz.open(src) as pdf:
                page = pdf[args.page-1]
                page.set_rotation(0)
                try:
                    answer["ocr"] = scan_page(page,settings,45,bounds,dst.parent,f"{file['id']}-{args.page}-ocr")
                    save(dst.with_suffix(".ocr.json"),answer["ocr"])
                except (ValueError,RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
                    answer["ocr"] = {"status":"unavailable","issue":str(exc),"next":"Inspect the rendered page."}
            return answer
        if not set(block["flags"]) & {"no_text_layer", "character_decode_review", "verify_columns_on_page",
                                     "verify_pdf_reading_order", "visual_review"}:
            raise ValueError("OCR is reserved for reviewed pages with missing or suspect extraction")
        if not re.fullmatch("[A-Za-z0-9_+]+", args.ocr):
            raise ValueError("Invalid OCR language code")
        tesseract = shutil.which("tesseract")
        if not tesseract:
            answer["ocr"] = {"status": "unavailable", "issue": "Tesseract is unavailable",
                             "next": "Inspect the rendered page or image and record a visual witness."}
            return answer
        ocr_image = dst
        bounds = None
        if args.region:
            try:
                from PIL import Image
            except ImportError:
                answer["ocr"] = {"status": "unavailable", "issue": "Pillow is needed for an OCR crop",
                                 "next": "Use full-page OCR or inspect the attached rendered page."}
                return answer
            bounds = [float(val) for val in args.region.split(",")]
            if not (len(bounds) == 4 and 0 <= bounds[0] < bounds[2] <= 1 and 0 <= bounds[1] < bounds[3] <= 1):
                raise ValueError("--region needs normalized left,top,right,bottom")
            ocr_image = under(work, f"visual/{file['id']}-{args.page}.crop.png")
            with Image.open(dst) as image:
                dims = [image.width, image.height] * 2
                image.crop(tuple(round(value * size) for value, size in zip(bounds, dims))).save(ocr_image)
        transcript = under(work, f"visual/{file['id']}-{args.page}.ocr.txt")
        process = subprocess.run([tesseract, str(ocr_image), "stdout", "-l", args.ocr, "--psm", "6" if bounds else "3", "tsv"],
                                 capture_output=True, timeout=45)
        if process.returncode:
            answer["ocr"] = {"status": "failed", "issue": process.stderr.decode("utf-8", errors="replace")[:400],
                             "next": "Verify the source visually and confirm installed language data."}
            return answer
        rows = list(csv.DictReader(StringIO(process.stdout.decode("utf-8", errors="replace")), delimiter="\t"))
        words = [row for row in rows if row.get("text", "").strip()]
        atomic(transcript, " ".join(row["text"] for row in words) + "\n")
        uncertain = [row["text"] for row in words if re.search(r"[0-9−%]", row["text"]) and float(row["conf"]) < 85]
        answer["ocr"] = {"status": "transcribed", "view": "tesseract-tsv", "language": args.ocr,
                         "text": str(transcript), "region": bounds, "low_confidence_numeric_tokens": uncertain,
                         "verification": "Confirm OCR transcription, signs and labels against the original image."}
    return answer


def add_build_flags(parser):
    parser.add_argument("--checkpoint", action="store_true")
    supplied = parser.add_mutually_exclusive_group()
    supplied.add_argument("--fields", type=Path)
    supplied.add_argument("--result", type=Path)
    parser.add_argument("--rdf", choices=("nq", "trig", "jsonld"))
    parser.add_argument("--claims-export", choices=("csv", "jsonl"))
    parser.add_argument("--export-all", action="store_true")


def add_ocr_flags(parser):
    parser.add_argument("--no-ocr", action="store_true")
    parser.add_argument("--ocr-lang", default="eng")
    parser.add_argument("--ocr-pages", default="")
    parser.add_argument("--ocr-region",action="append",help="PAGE:left,top,right,bottom; include a region in the indexed OCR view")
    parser.add_argument("--ocr-dpi", type=int,default=240)
    parser.add_argument("--ocr-seconds", type=int,default=90)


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
    add_ocr_flags(cli)
    cli = commands.add_parser("read")
    cli.add_argument("--file")
    cli.add_argument("--paper")
    cli.add_argument("--section")
    cli.add_argument("--locator", action="append")
    cli.add_argument("--span", action="append")
    cli.add_argument("--figure", help="figure:4 or table:2")
    cli.add_argument("--object", help="equation:1 or figure:4")
    cli.add_argument("--page", action="append",type=int)
    cli.add_argument("--paragraph")
    cli.add_argument("--table", help="table:i, table:2 or all")
    cli.add_argument("--row", help="stable row ID or original row number")
    cli.add_argument("--cell", type=int,help="one-based column")
    cli.add_argument("--table-rows",type=int,default=80,help="maximum data rows per JSON page")
    cli.add_argument("--panel")
    cli.add_argument("--format",choices=("json","md","html"),default="json")
    cli.add_argument("--candidates", action="store_true")
    cli.add_argument("--part", type=int, default=1)
    cli.add_argument("--limit", type=int, default=12000)
    add_build_flags(commands.add_parser("build"))
    commands.add_parser("budget").add_argument("--requests", type=int)
    cli = commands.add_parser("render")
    cli.add_argument("--file", required=True)
    cli.add_argument("--page", type=int, default=1)
    cli.add_argument("--ocr")
    cli.add_argument("--region", help="OCR crop as normalized left,top,right,bottom")
    cli.add_argument("--object", help="figure:4, table:i or equation:1")
    cli.add_argument("--panel")
    cli.add_argument("--crop",action="store_true")
    cli.add_argument("--dpi",type=int,default=150)
    for command in commands.choices.values():
        command.add_argument("--work", required=True)
    args = parser.parse_args()
    operations = {"load": load_case, "read": read_case, "build": build_case, "budget": budget, "render": render}
    started = timestamp()
    try:
        answer = operations[args.operation](args)
        record_metrics(args.work, args.operation, started, answer)
        print(answer["rendered_table"] if "rendered_table" in answer else encode(answer))
        return 0 if answer.get("delivered", True) else 2
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        failure = {"error": str(exc)}
        record_metrics(args.work, args.operation, started, failure)
        print(encode(failure), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
