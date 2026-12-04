"""Bounded and resumable PDF reading with a portable, verified page checkpoint."""
from collections import defaultdict
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from xml.etree import ElementTree as ET

from case_output import atomic_text, output_lock
from page_ocr import apply_ocr
from paper_sources import piece
from pdf_source import native_page, open_pdf, organize_pages, run_tool
from source_index import read_json, write_json

SCHEMA = "paper-trail-pdf/v1"
READY = "parsed"


def signed(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def fingerprint(path):
    value = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def page_set(selection, count):
    if not selection:
        return list(range(1, count + 1))
    numbers = set()
    for item in selection.split(","):
        match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", item)
        if not match:
            raise ValueError("pages must use physical numbers or ranges, for example 1,3-5")
        start, end = int(match[1]), int(match[2] or match[1])
        if not 1 <= start <= end <= count:
            raise ValueError("physical page selection outside 1–%d" % count)
        numbers.update(range(start, end + 1))
    return sorted(numbers)


def versions():
    found = {}
    for name in ("PyMuPDF", "pdfplumber"):
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = None
    return found


def envelope(path, password_name):
    initial = path.stat()
    digest = fingerprint(path)
    current = path.stat()
    source_stat = [initial.st_size, initial.st_mtime_ns]
    if source_stat != [current.st_size, current.st_mtime_ns]:
        raise ValueError("PDF changed during fingerprinting")
    result = {"file": path.name, "sha256": digest, "bytes": initial.st_size}
    available = versions()
    try:
        password = os.environ.get(password_name) if password_name else None
        with open_pdf(path, password) as doc:
            return dict(result, page_count=doc.page_count, bookmarks=doc.get_toc(), backend="pdf-pymupdf",
                        extraction="permitted", dependencies=available, source_stat=source_stat)
    except PermissionError:
        raise
    except (ImportError, RuntimeError, ValueError) as primary:
        # An explicit authorization request may not fall back to a CLI that
        # would need the secret as a process argument.
        if password_name:
            raise ValueError("authorized PDF could not be opened with PyMuPDF") from primary
        raw = run_tool(["pdfinfo", str(path)], timeout=15).decode("utf-8", "replace")
        encrypted = re.search(r"^Encrypted:\s+yes.*", raw, re.M | re.I)
        if encrypted and not re.search(r"copy:yes", encrypted[0], re.I):
            raise PermissionError("PDF does not allow text extraction")
        count = re.search(r"^Pages:\s+(\d+)", raw, re.M)
        if not count:
            raise ValueError("pdfinfo did not establish a valid PDF page count")
        available["Poppler"] = "pdfinfo/pdftotext"
        return dict(result, page_count=int(count[1]), bookmarks=[], backend="pdf-poppler",
                    extraction="permitted", dependencies=available, fallback=type(primary).__name__,
                    source_stat=source_stat)


def poppler_page(path, number):
    args = ["pdftotext", "-f", str(number), "-l", str(number), "-bbox-layout", "-enc", "UTF-8", str(path), "-"]
    xml = ET.fromstring(run_tool(args, timeout=15))
    page = xml.find(".//{*}page")
    if page is None:
        raise ValueError("Poppler did not return the requested physical page")
    parts = []
    for block in page.findall(".//{*}block"):
        lines = [" ".join(w.text or "" for w in line.findall("{*}word")) for line in block.findall("{*}line")]
        text = "\n".join(lines).strip()
        if text:
            parts.append(piece(text, bbox=[float(block.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax")]))
    return {"width": float(page.get("width")), "height": float(page.get("height")),
            "rotation": None, "coordinates": {"basis": "Poppler page display geometry", "transform": None}}, parts


def page_worker(path, config):
    number, backend, password_name = config["page"], config["backend"], config.get("password_env")
    warnings, rendered = [], None
    initial = path.stat()
    if [initial.st_size, initial.st_mtime_ns] != config["source_stat"]:
        raise ValueError("PDF changed since opening")
    if backend == "pdf-poppler":
        meta, blocks = poppler_page(path, number)
        if config.get("image"):
            prefix = str(Path(config["image"]).with_suffix(""))
            run_tool(["pdftoppm", "-f", str(number), "-l", str(number), "-r", "125",
                      "-singlefile", "-png", str(path), prefix], timeout=15)
            rendered = "pages/" + Path(config["image"]).name
    else:
        with open_pdf(path, os.environ.get(password_name) if password_name else None) as doc:
            page = doc[number - 1]
            meta, blocks = native_page(page, warnings, detail=True, tables=config["tables"],
                                       password=os.environ.get(password_name) if password_name else None)
            if config.get("image"):
                page.get_pixmap(dpi=125, alpha=False).save(config["image"])
                rendered = "pages/" + Path(config["image"]).name
    final = path.stat()
    if [final.st_size, final.st_mtime_ns] != config["source_stat"]:
        raise ValueError("PDF changed while reading the page")
    return {"meta": meta, "raw_blocks": blocks, "warnings": warnings, "image": rendered, "backend": backend}


def call_worker(operation, path, meta, timeout):
    if timeout <= 0:
        raise subprocess.TimeoutExpired(operation, 0)
    cp = subprocess.run([sys.executable, str(Path(__file__).resolve()), operation, str(path),
                         json.dumps(meta, ensure_ascii=True)], capture_output=True, timeout=timeout)
    if cp.returncode:
        try:
            problem = json.loads(cp.stdout)
        except ValueError as exc:
            raise ValueError("PDF worker failed without a usable diagnostic") from exc
        if problem.get("type") == "PermissionError":
            raise PermissionError(problem["error"])
        raise ValueError(problem.get("error", "PDF worker failed"))
    return json.loads(cp.stdout)


def materialize(raw, source, params, signature, started, reused):
    warnings = [w for page in raw for w in page.get("warnings", [])]
    parsed = [(p["page"], (p["meta"], p["raw_blocks"])) for p in raw if p["state"] == READY]
    # The original physical page number is independent of the order in which
    # pages were completed. Copy the extraction view before cross-page labeling.
    copy = json.loads(json.dumps(parsed, ensure_ascii=False))
    records, slots = organize_pages(copy, source.get("bookmarks", []), warnings)
    grouped = defaultdict(list)
    for block in records:
        grouped[block["pdf_page"]].append(block)
    by_slot = {slot["pdf_page"]: slot for slot in slots}
    pages = []
    for p in raw:
        n = p["page"]
        slot = by_slot.get(n, {"pdf_page": n})
        slot.update({k: v for k, v in p.items() if k not in {"page", "meta", "raw_blocks", "warnings"}})
        slot["blocks"] = grouped[n]
        slot["warnings"] = [w for w in warnings if w.get("pdf_page") == n]
        pages.append(slot)
    completed = [p["page"] for p in raw if p["state"] == READY]
    unfinished = [p["page"] for p in raw if p["state"] not in {READY, "not_requested"}]
    public = {"schema": SCHEMA, "source": source, "params": params, "parse_signature": signature,
              "completed": completed, "unfinished": unfinished, "pages": pages,
              "elapsed_seconds": round(time.monotonic() - started, 3), "reused_pages": reused,
              "state": ("complete" if completed and not unfinished else "partial" if completed else
                        "running" if any(p["state"] == "pending" for p in raw) else "failed")}
    public["content_sha256"] = signed({k: v for k, v in public.items() if k != "elapsed_seconds"})
    return public


def save_progress(work, raw, doc):
    write_json(work / "pdf-resume.json", {"signature": doc["parse_signature"], "raw_sha256": signed(raw), "pages": raw})
    write_json(work / "document.json", doc)
    lines = ["# " + doc["source"]["file"], "", "状态 " + doc["state"], ""]
    for p in doc["pages"]:
        lines.extend(["## PDF physical page %d" % p["pdf_page"], "", "状态 " + p["state"], ""])
        for b in p["blocks"]:
            if b.get("page_footer") or b.get("repeated_margin"):
                continue
            if b.get("title"):
                lines.extend(["### " + b["title"], ""])
            if b.get("source_layer") == "ocr":
                lines.extend(["来源 OCR", ""])
            lines.extend([b["text"], ""])
    atomic_text(work / "document.md", "\n".join(lines) + "\n")


def parse(path, work, params, ocr, reset=False):
    started = time.monotonic()
    deadline = started + params["total_seconds"]
    path, work = path.resolve(), work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() != ".pdf" or not path.is_file():
        raise ValueError("parse-pdf needs an existing local PDF")
    with output_lock(work / "pdf-document.lock"):
        return run_locked(path, work, params, ocr, reset, started, deadline)


def run_locked(path, work, params, ocr, reset, started, deadline):
    password = params.get("password_env")
    if password and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", password):
        raise ValueError("provide a process environment variable name, not a password")
    try:
        source = call_worker("probe", path, {"password_env": password}, deadline - time.monotonic())
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        old = work / "document.json"
        state = {"status": "failed", "source": path.name, "elapsed_seconds": round(time.monotonic()-started, 3),
                 "reason": "total budget reached during opening/fingerprint" if isinstance(exc, subprocess.TimeoutExpired) else str(exc),
                 "last_saved_checkpoint": str(old) if old.is_file() else None,
                 "authorized": False if isinstance(exc, PermissionError) else None}
        write_json(work / "pdf-failure.json", state)
        return state
    requested = page_set(params.get("pages"), source["page_count"])
    source_stat = source.pop("source_stat")
    for doc_id, number in ocr.get("selected", []):
        if doc_id != "D1" or number not in requested:
            raise ValueError("OCR selection must name a requested physical page of this PDF")
    settings = {"requested": requested, "table_backend": params["tables"],
                "render": params["render"], "ocr": ocr}
    signature = signed({"source": source["sha256"], "backend": source["backend"],
                        "dependencies": source["dependencies"], "settings": settings})
    resume = work / "pdf-resume.json"
    previous = read_json(resume) if resume.is_file() and not reset else {}
    if previous and previous.get("raw_sha256") != signed(previous.get("pages", [])):
        raise ValueError("PDF resume records changed; rerun with --refresh-index to rebuild from source")
    reusable = {p["page"]: p for p in previous.get("pages", []) if p["state"] == READY
                and (not params["render"] or (p.get("image") and (work / p["image"]).is_file()))
                and p.get("meta", {}).get("ocr", {}).get("status") not in {"budget_exhausted", "timeout", "failed"}}
    if previous.get("signature") != signature:
        reusable = {}
    raw = [reusable.get(n, {"page": n, "state": "pending" if n in requested else "not_requested"})
           for n in range(1, source["page_count"] + 1)]
    tried, ocr_budget = 0, {"deadline": min(deadline, time.monotonic()+ocr["total_seconds"]), "spent": 0}
    if params["render"]:
        (work / "pages").mkdir(exist_ok=True)
    for p in raw:
        if p["state"] != "pending":
            continue
        left = deadline - time.monotonic()
        if left <= .02:
            p["state"] = "budget_exhausted"
            continue
        if tried >= params["max_pages"]:
            p["state"] = "page_limit"
            continue
        number = p["page"]
        spec = {"page": number, "backend": source["backend"], "tables": params["tables"],
                "password_env": password, "source_stat": source_stat,
                "image": str(work / "pages" / ("page-%04d.png" % number)) if params["render"] else None}
        tried += 1
        before = time.monotonic()
        try:
            saved = call_worker("page", path, spec, min(params["page_seconds"], max(.001, left-.02)))
            p.update(saved, state=READY)
            p["meta"]["pdf_page"] = number
            for block in p["raw_blocks"]:
                block["pdf_page"] = number
                block.setdefault("source_layer", "native")
            chosen = [item for item in ocr.get("selected", []) if item[1] == number]
            per_page = dict(ocr, selected=chosen, password_env=password)
            if ocr.get("selected") and not chosen:
                per_page["mode"] = "off"
            ocr_document = {"id": "D1", "pages": [p["meta"]], "warnings": p["warnings"]}
            p["raw_blocks"] = apply_ocr(path, ocr_document, p["raw_blocks"], per_page, ocr_budget)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            timed_out = isinstance(exc, subprocess.TimeoutExpired)
            p.update(state="page_timeout" if timed_out else "unreadable_page", backend=source["backend"],
                     warnings=[{"kind": "page_timeout" if timed_out else "unreadable_page", "pdf_page": number,
                                "detail": "page worker exceeded deadline" if timed_out else str(exc)}])
        p["elapsed_seconds"] = round(time.monotonic()-before, 3)
        doc = materialize(raw, source, settings, signature, started, sorted(reusable))
        save_progress(work, raw, doc)
    doc = materialize(raw, source, settings, signature, started, sorted(reusable))
    save_progress(work, raw, doc)
    return {"status": doc["state"], "completed": doc["completed"], "unfinished": doc["unfinished"],
            "reused_pages": doc["reused_pages"], "elapsed_seconds": doc["elapsed_seconds"],
            "document": str(work / "document.json"), "reading": str(work / "document.md"),
            "sha256": source["sha256"], "parse_signature": signature, "backend": source["backend"]}


def imported(path, payload=None):
    doc = read_json(path) if payload is None else payload
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise ValueError("unrecognized PDF page interchange format")
    check = {k: v for k, v in doc.items() if k not in {"content_sha256", "elapsed_seconds"}}
    if doc.get("content_sha256") != signed(check):
        raise ValueError("PDF page interchange hash mismatch")
    source = doc.get("source", {})
    if (not re.fullmatch(r"[0-9a-f]{64}", source.get("sha256", "")) or
            not isinstance(source.get("file"), str) or Path(source["file"]).name != source["file"] or
            type(source.get("page_count")) is not int or source["page_count"] != len(doc.get("pages", []))):
        raise ValueError("invalid PDF original identity or page count")
    slots, blocks = [], []
    for n, page in enumerate(doc["pages"], 1):
        if page.get("pdf_page") != n or not isinstance(page.get("blocks"), list):
            raise ValueError("invalid physical page ordering or block list")
        slots.append({k: v for k, v in page.items() if k != "blocks"})
        for b in page["blocks"]:
            if b.get("pdf_page") != n or not isinstance(b.get("text"), str):
                raise ValueError("invalid PDF page/block anchor")
            coords = b.get("bbox")
            if coords is not None and (not isinstance(coords, list) or len(coords) != 4 or
                    not all(type(v) in {int, float} and math.isfinite(v) for v in coords) or
                    coords[0] > coords[2] or coords[1] > coords[3]):
                raise ValueError("invalid PDF block geometry")
            blocks.append(b)
    return doc, slots, blocks


if __name__ == "__main__":
    op, filename, args = sys.argv[1:]
    try:
        config = json.loads(args)
        result = envelope(Path(filename), config.get("password_env")) if op == "probe" else page_worker(Path(filename), config)
        print(json.dumps(result, ensure_ascii=True))
    except (OSError, RuntimeError, ValueError, IndexError, subprocess.TimeoutExpired) as exc:
        # Avoid returning formatted process arguments or passing secrets to
        # other backends in diagnostics.
        print(json.dumps({"type": type(exc).__name__, "error": str(exc) if isinstance(exc, PermissionError)
                          else "PDF backend failed: " + type(exc).__name__}, ensure_ascii=True))
        sys.exit(1)
