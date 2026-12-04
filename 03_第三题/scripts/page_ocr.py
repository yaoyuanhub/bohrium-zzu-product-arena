"""Plan and run bounded region OCR while retaining a separate recognition layer."""
from collections import defaultdict
import csv
from io import StringIO
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time


def intersect(a, b):
    return [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]


def area(rect):
    return max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])


def settings(args, inventory):
    model = getattr(args, "ocr_data", None) or os.environ.get("TESSDATA_PREFIX")
    model = str(Path(model).resolve()) if model else None
    binary = shutil.which("tesseract")
    requested = getattr(args, "ocr_engine", "auto")
    language = getattr(args, "ocr_language", "eng")
    if not re.fullmatch(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", language):
        raise ValueError("invalid local OCR language identifier")
    fingerprints = {}
    if model:
        for name in language.split("+"):
            item = Path(model) / (name + ".traineddata")
            if item.is_file():
                stat = item.stat()
                fingerprints[name] = [stat.st_size, stat.st_mtime_ns]
    backend = None
    if requested in {"auto", "tesseract"} and binary:
        backend = "tesseract"
    elif requested in {"auto", "pymupdf"} and model and len(fingerprints) == len(language.split("+")):
        backend = "pymupdf-tesseract"
    pages = getattr(args, "ocr_pages", []) or []
    selected = []
    for value in pages:
        for token in value.split(","):
            match = re.fullmatch(r"(?:(D\d+):)?([1-9]\d*)", token.strip(), re.I)
            if not match:
                raise ValueError("--ocr-pages accepts comma-separated physical page numbers or D1:2")
            selected.append([(match[1] or "D1").upper(), int(match[2])])
    mode = getattr(args, "ocr", "auto")
    if mode == "pages" and not selected:
        raise ValueError("--ocr pages needs at least one --ocr-pages entry")
    if mode not in {"pages", "force"} and selected:
        raise ValueError("--ocr-pages requires --ocr pages or --ocr force")
    return {"mode": mode, "selected": selected, "backend": backend, "language": language, "model": model,
            "models": fingerprints, "binary": binary, "max_pages": min(getattr(args, "ocr_max_pages", 3), 12),
            "page_seconds": min(getattr(args, "ocr_page_seconds", 15), 90),
            "total_seconds": min(getattr(args, "ocr_total_seconds", 45), 240),
            "focus": [row["text"] for row in inventory["questions"]]}


def page_region(slot, blocks):
    width, height = slot.get("width"), slot.get("height")
    if not width or not height:
        return None, {}
    full = [0, 0, width, height]
    body = [width * .035, height * .11, width * .965, height * .93]
    figures = [intersect(full, r) for r in slot.get("image_regions", [])]
    figures = [r for r in figures if area(r) >= .12 * area(full)]
    # Keep the actual raster extent, including headings on a fully scanned page.
    region = [min(r[0] for r in figures), min(r[1] for r in figures),
              max(r[2] for r in figures), max(r[3] for r in figures)] if figures else body
    inside = [b for b in blocks if b.get("bbox") and b.get("kind") != "table" and
              area(intersect(b["bbox"], region)) >= .5 * max(1, area(b["bbox"]))]
    characters = sum(sum(not c.isspace() for c in b["text"]) for b in inside)
    total = sum(sum(not c.isspace() for c in b["text"]) for b in blocks if b.get("kind") != "table")
    covered = min(1, sum(area(intersect(b["bbox"], region)) for b in inside) / max(1, area(region)))
    raster = min(1, sum(area(r) for r in figures) / area(full))
    return region, {"native_region_chars": characters, "native_page_chars": total,
                    "native_area_fraction": round(covered, 4), "image_fraction": round(raster, 4),
                    "suspected_mixed": bool(raster >= .20 and total > characters and characters < 90)}


def rank_page(metrics, blocks, focus):
    page_text = " ".join(b["text"].casefold() for b in blocks)
    keywords = set(re.findall(r"[A-Za-z]{4,}|[\u3400-\u9fff]{2,5}", " ".join(focus).casefold()))
    relevant = sum(1 for word in keywords if word in page_text)
    return relevant, metrics["image_fraction"], -metrics["native_region_chars"]


def apply_ocr(path, document, records, config, budget):
    if not config or config["mode"] == "off":
        return records
    selected = {n for d, n in config["selected"] if d == document["id"]}
    slots = document.get("pages", [])
    if selected - {s["pdf_page"] for s in slots}:
        raise ValueError("specified OCR page is absent from " + document["id"])
    by_page = defaultdict(list)
    for block in records:
        by_page[block["pdf_page"]].append(block)
    candidates = []
    for slot in slots:
        n = slot["pdf_page"]
        region, metrics = page_region(slot, by_page[n])
        if not region:
            continue
        suspect = ((metrics["image_fraction"] >= .18 and
                    (metrics["native_region_chars"] < 90 or metrics["native_area_fraction"] < .017)) or
                   ("image_regions" not in slot and metrics["native_page_chars"] < 30 and not slot.get("error")))
        slot["text_coverage"] = metrics
        trigger = n in selected if config["mode"] == "pages" else (not selected or n in selected) if config["mode"] == "force" else suspect
        if trigger:
            candidates.append((rank_page(metrics, by_page[n], config["focus"]), slot, region))
    for _, slot, region in sorted(candidates, key=lambda item: (item[0], -item[1]["pdf_page"]), reverse=True):
        n = slot["pdf_page"]
        remaining = budget["deadline"] - time.monotonic()
        if remaining <= 0 or budget["spent"] >= config["max_pages"]:
            report, blocks = {"status": "budget_exhausted", "region": region, "language": config["language"],
                              "backend": config["backend"], "elapsed_seconds": 0}, []
        else:
            if config["backend"]:
                budget["spent"] += 1
            report, blocks = recognize(path, n, region, config, min(config["page_seconds"], remaining))
        slot["ocr"] = report
        for block in blocks:
            repeated = next((native for native in by_page[n] if native.get("source_layer") != "ocr"
                             and norm_text(block["text"]) == norm_text(native["text"]) and native.get("bbox")
                             and area(intersect(block["bbox"], native["bbox"])) >= .4 * area(block["bbox"])), None)
            if repeated:
                repeated.setdefault("ocr_duplicates", []).append(
                    {"text": block["text"], "bbox": block["bbox"], "backend": block["ocr_backend"],
                     "language": block["ocr_language"], "words": block["words"]})
            else:
                by_page[n].append(block)
        report["retained_blocks"] = sum(b.get("source_layer") == "ocr" for b in by_page[n])
        if report["status"] != "performed":
            document["warnings"].append({"kind": "ocr_" + report["status"], "pdf_page": n,
                                         "detail": report.get("detail", "inspect the original page region")})
    output = []
    for slot in slots:
        page_blocks = by_page[slot["pdf_page"]]
        if slot.get("ocr", {}).get("retained_blocks"):
            from pdf_source import geometric_order
            page_blocks, _, _ = geometric_order(page_blocks, slot["width"])
        output.extend(page_blocks)
    return output


def norm_text(text):
    return " ".join(text.casefold().split())


def recognize(path, page, region, config, timeout):
    backend = config.get("backend")
    report = {"backend": backend, "language": config["language"], "region": region}
    start = time.monotonic()
    if not backend or timeout <= 0:
        return dict(report, status="unavailable" if not backend else "timeout", elapsed_seconds=0,
                    detail="no OCR executable or configured traineddata" if not backend else "OCR deadline exhausted"), []
    script = str(Path(__file__).resolve())
    call = [sys.executable, script, str(path.resolve()), str(page),
            json.dumps(region), backend, config["language"], config.get("binary") or "", str(max(.01, timeout)),
            "1" if config.get("model") else "0", config.get("password_env") or ""]
    try:
        proc = subprocess.run(call, cwd=config.get("model"), capture_output=True, timeout=timeout)
        if proc.returncode:
            raise ValueError(proc.stderr.decode("utf-8", "replace").strip()[-650:])
        rows = json.loads(proc.stdout)
        records = [dict(row, pdf_page=page, source_layer="ocr", verification="manual",
                        ocr_backend=backend, ocr_language=config["language"]) for row in rows]
        report["status"] = "performed" if records else "empty"
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        report.update(status="timeout" if isinstance(exc, subprocess.TimeoutExpired) else "failed", detail=str(exc))
        records = []
    report["elapsed_seconds"] = round(time.monotonic() - start, 3)
    return report, records


def lines_from_words(entries, region, size):
    groups = defaultdict(list)
    sx, sy = (region[2] - region[0]) / size[0], (region[3] - region[1]) / size[1]
    for text, rect, line, confidence in entries:
        x0, y0, x1, y1 = rect
        groups[line].append({"text": text, "bbox": [region[0] + x0*sx, region[1] + y0*sy,
                                                    region[0] + x1*sx, region[1] + y1*sy],
                             "confidence": confidence})
    result = []
    for words in groups.values():
        bbox = [min(w["bbox"][0] for w in words), min(w["bbox"][1] for w in words),
                max(w["bbox"][2] for w in words), max(w["bbox"][3] for w in words)]
        result.append({"text": " ".join(w["text"] for w in words), "bbox": bbox, "words": words})
    return result


def worker(path, number, box, backend, language, executable, timeout, local_models, password_env):
    deadline = time.monotonic() + float(timeout)
    try:
        import fitz
    except ImportError:
        fitz = None
    n = int(number)
    if fitz:
        from pdf_source import open_pdf
        with open_pdf(path, os.environ.get(password_env) if password_env else None) as document:
            pix = document[n - 1].get_pixmap(dpi=225, clip=fitz.Rect(box), alpha=False)
            image = pix.tobytes("png")
    elif backend == "tesseract":
        binary = shutil.which("pdftoppm")
        if not binary:
            raise ValueError("PDF region renderer unavailable")
        x, y, x1, y1 = [round(v * 225 / 72) for v in box]
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "region"
            subprocess.run([binary, "-f", number, "-l", number, "-r", "225", "-x", str(x), "-y", str(y),
                            "-W", str(x1 - x), "-H", str(y1 - y), "-singlefile", "-png", path, str(target)],
                           check=True, capture_output=True, timeout=float(timeout))
            image = target.with_suffix(".png").read_bytes()
    else:
        raise ValueError("PyMuPDF OCR unavailable in this interpreter")
    if backend == "pymupdf-tesseract":
        # Relative traineddata paths let the native engine open models even on
        # Windows workspaces whose absolute path contains non-ASCII characters.
        raw = pix.pdfocr_tobytes(language=language, tessdata=".")
        with fitz.open("pdf", raw) as recognized:
            page = recognized[0]
            words = ((w[4], w[:4], (w[5], w[6]), None) for w in page.get_text("words"))
            return lines_from_words(words, box, (page.rect.width, page.rect.height))
    language_args = ["--tessdata-dir", "."] if local_models == "1" else []
    proc = subprocess.run([executable, "stdin", "stdout", "-l", language, *language_args,
                           "-c", "tessedit_create_tsv=1"], input=image,
                          capture_output=True, check=True, timeout=max(.01, deadline-time.monotonic()))
    words = []
    rows = csv.DictReader(StringIO(proc.stdout.decode("utf-8-sig")), delimiter="\t")
    if not rows.fieldnames or not {"level", "text", "conf"}.issubset(rows.fieldnames):
        raise ValueError("Tesseract did not return a TSV word stream")
    for row in rows:
        if row["level"] == "5" and row["text"].strip():
            x, y, w, h = [int(row[k]) for k in ("left", "top", "width", "height")]
            words.append((row["text"], (x, y, x+w, y+h),
                          tuple(row[k] for k in ("block_num", "par_num", "line_num")), float(row["conf"])))
    size = struct.unpack(">II", image[16:24])
    return lines_from_words(words, box, size)


if __name__ == "__main__":
    pdf, number, coords, backend, language, executable, timeout, local_models, password_env = sys.argv[1:]
    data = worker(pdf, number, json.loads(coords), backend, language, executable, timeout, local_models, password_env)
    print(json.dumps(data, ensure_ascii=True))
