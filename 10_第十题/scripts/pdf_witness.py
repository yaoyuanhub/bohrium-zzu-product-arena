"""Extract PDF evidence, render selected pages, or test a final PDF for phrases."""
import argparse
from collections import defaultdict
from contextlib import redirect_stdout
import csv
from io import StringIO
from pathlib import Path
import re
import shutil
import subprocess

from tex_source import dump, sha, ws


def selected_pages(spec, count, maximum=None):
    if not spec:
        return list(range(1, min(count, maximum or count) + 1))
    items = []
    for value in spec.split(","):
        interval = value.strip().split("-")
        if not 1 <= len(interval) <= 2:
            raise ValueError(f"Invalid physical-page range: {value}")
        start, end = int(interval[0]), int(interval[-1])
        if not 1 <= start <= end <= count:
            raise ValueError(f"Page range outside 1 through {count}: {value}")
        items.extend(range(start, end + 1))
    return sorted(set(items))


def union(boxes):
    return [min(box[0] for box in boxes), min(box[1] for box in boxes),
            max(box[2] for box in boxes), max(box[3] for box in boxes)] if boxes else None


def lines(words):
    result = []
    for word in sorted(words, key=lambda w: (w["bbox"][1], w["bbox"][0])):
        y = word["bbox"][1]
        previous = result[-1] if result else None
        if previous and abs(previous[0]["bbox"][1] - y) <= 3:
            previous.append(word)
        else:
            result.append([word])
    return [sorted(line, key=lambda w: w["bbox"][0]) for line in result]


def identify_gaps(rows, width):
    candidates = []
    for index, row in enumerate(rows):
        for left, right in zip(row, row[1:]):
            if right["bbox"][0] - left["bbox"][2] < 22:
                continue
            middle = (right["bbox"][0] + left["bbox"][2]) / 2
            if width * .18 <= middle <= width * .82:
                candidates.append((middle, index))
    groups = []
    for x, index in sorted(candidates):
        if not groups or abs(x - groups[-1][0][0]) > width * .06:
            groups.append([])
        groups[-1].append((x, index))
    valid = [group for group in groups if len({index for _, index in group}) >= 3]
    valid.sort(key=lambda group: -len(set(index for _, index in group)))
    return sorted(sum(x for x, _ in g) / len(g) for g in valid[:2])


def reading_blocks(words, width):
    rows = lines(words)
    gaps = identify_gaps(rows, width)
    if not gaps:
        return [row for row in rows], [], "Physical line order; confirm ambiguous columns on the page image."
    blocks = []
    band = defaultdict(list)

    def flush():
        for column in sorted(band):
            blocks.extend(band[column])
        band.clear()

    for row in rows:
        columns = defaultdict(list)
        for word in row:
            column = sum((word["bbox"][0] + word["bbox"][2]) / 2 > gap for gap in gaps)
            columns[column].append(word)
        across = any(
            row[0]["bbox"][0] < gap < row[-1]["bbox"][2]
            and not any(left["bbox"][2] <= gap <= right["bbox"][0]
                        and right["bbox"][0] - left["bbox"][2] >= 22
                        for left, right in zip(row, row[1:]))
            for gap in gaps)
        if across:
            flush()
            blocks.append(row)
        else:
            for column, chunk in columns.items():
                band[column].append(chunk)
    flush()
    return blocks, gaps, "Repeated horizontal gaps; full-width lines divide vertical reading bands."


def ocr_page(page, image, language, dpi, fitz):
    tool = shutil.which("tesseract")
    row = {"language": language, "dpi": dpi, "image": str(image), "exit": None}
    if not tool:
        return [], dict(row, error="Tesseract unavailable; inspect the rendered page")
    command = [tool, str(image), "stdout", "-l", language, "tsv"]
    row["command"] = command
    try:
        proc = subprocess.run(command, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], dict(row, error=str(exc))
    row["exit"] = proc.returncode
    transcript = image.with_suffix(".ocr.tsv")
    transcript.write_bytes(proc.stdout)
    stderr = image.with_suffix(".ocr.stderr.txt")
    stderr.write_bytes(proc.stderr)
    row.update(tsv=str(transcript), tsv_sha256=sha(transcript), stderr=str(stderr))
    if proc.returncode != 0:
        return [], dict(row, error=proc.stderr.decode("utf-8", errors="replace").strip())
    values = []
    pix = fitz.Pixmap(str(image))
    sx, sy = page.rect.width / pix.width, page.rect.height / pix.height
    for token in csv.DictReader(StringIO(proc.stdout.decode("utf-8")), delimiter="\t"):
        if token.get("level") != "5" or not str(token.get("text", "")).strip():
            continue
        x, y, w, h = (int(token[field]) for field in ("left", "top", "width", "height"))
        display = fitz.Rect(x * sx, y * sy, (x+w) * sx, (y+h) * sy)
        native = display * page.derotation_matrix
        values.append({"text": token["text"], "bbox": list(native), "confidence": token["conf"]})
    return values, row


def image_coverage(boxes, width, height):
    clipped = [(max(0, x), max(0, y), min(width, right), min(height, bottom))
               for x, y, right, bottom in boxes if max(0, x) < min(width, right)
               and max(0, y) < min(height, bottom)]
    xs = sorted({x for left, _, right, _ in clipped for x in (left, right)})
    area = 0
    for x, right in zip(xs, xs[1:]):
        intervals = sorted((top, bottom) for left, top, end, bottom in clipped if left <= x < end)
        cursor = 0
        for top, bottom in intervals:
            area += (right - x) * max(0, bottom - max(cursor, top))
            cursor = max(cursor, bottom)
    return area / max(1, width * height)


def margin_candidates(segments, pages):
    similar = defaultdict(list)
    for segment in segments:
        box, height = segment.get("display_bbox"), pages[segment["page"]]["display_size"][1]
        if box and (box[1] < .08 * height or box[3] > .92 * height):
            text = re.sub(r"\d+", "#", ws(segment["text"]))
            similar[text].append(segment)
    result = []
    for text, group in similar.items():
        hits = {segment["page"] for segment in group}
        if len(hits) >= 2 and len(hits) / len(pages) >= .6:
            for segment in group:
                segment["margin_candidate"] = True
            result.append({"text_pattern": text, "pages": sorted(hits),
                           "segments": [s["segment_id"] for s in group]})
    return result


def poppler(path, result, pages, maximum, render):
    info, texttool = shutil.which("pdfinfo"), shutil.which("pdftotext")
    if not info or not texttool:
        raise ValueError("Install PyMuPDF or Poppler (pdfinfo and pdftotext)")
    details = subprocess.run([info, str(path)], capture_output=True, timeout=20)
    match = re.search(rb"(?m)^Pages:\s*(\d+)", details.stdout)
    if details.returncode or not match:
        raise ValueError(details.stderr.decode("utf-8", errors="replace") or "Could not read PDF page count")
    count = int(match[1])
    selected = selected_pages(pages, count, maximum)
    result.update(parser="poppler", mode="text", total_pages=count, selected_pages=selected)
    ver = subprocess.run([texttool, "-v"], capture_output=True, timeout=10)
    result["parser_version"] = (ver.stderr or ver.stdout).decode("utf-8", errors="replace").splitlines()[0]
    result["limitations"].append("Plain text fallback provides physical pages. Coordinates and column order need visual review.")
    for number in selected:
        text = subprocess.run([texttool, "-f", str(number), "-l", str(number), "-enc", "UTF-8", str(path), "-"],
                              capture_output=True, timeout=30, check=True).stdout.decode("utf-8")
        result["pages"].append({"page": number, "needs_reading": len(text.split()) < 10,
                                "rotation": None, "geometry": False})
        for index, paragraph in enumerate(filter(str.strip, re.split(r"\n\s*\n", text)), 1):
            result["segments"].append({"segment_id": f"{result['source_id']}:p{number}:{index}",
                                       "page": number, "text": paragraph.strip(), "bbox": None,
                                       "display_bbox": None, "words": []})
        if render:
            ppm = shutil.which("pdftoppm")
            if not ppm:
                result["limitations"].append("Rendering needs pdftoppm.")
                continue
            render.mkdir(parents=True, exist_ok=True)
            prefix = render / f"page-{number:03d}"
            subprocess.run([ppm, "-f", str(number), "-l", str(number), "-r", "144", "-cropbox", "-png",
                            "-singlefile", str(path), str(prefix)], timeout=40, check=True, capture_output=True)
            image = prefix.with_suffix(".png")
            if image.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
                raise ValueError("Poppler did not produce a PNG preview")
            result["previews"].append({"page": number, "path": str(image), "sha256": sha(image), "dpi": 144})
    return result


def extract(path, pages=None, maximum=None, characters=False, ocr=False, language="eng",
            render=None, identity=None, parser=None):
    fingerprint = sha(path)
    display_name = identity or path.name
    result = {"source_id": f"{display_name}@{fingerprint}", "path": display_name, "sha256": fingerprint,
              "segments": [], "pages": [], "tables": [], "limitations": [], "margin_candidates": [],
              "continuation_candidates": [], "ocr_runs": [], "previews": [], "status": "checked"}
    try:
        import pymupdf as fitz
    except ImportError:
        fitz = None
    if not fitz or parser == "poppler":
        if parser == "pymupdf":
            raise ValueError("The recorded PyMuPDF parser is unavailable")
        poppler(path, result, pages, maximum, render)
        if characters or ocr:
            result["limitations"].append("Character and OCR modes require PyMuPDF in this implementation.")
        if any(page["needs_reading"] for page in result["pages"]):
            result["limitations"].append("Some pages have sparse text; read the available page renderings.")
        result["status"] = "review"
        return result
    with fitz.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("PDF requires an authorized unlocked copy")
        selected = selected_pages(pages, doc.page_count, maximum)
        result.update(parser="pymupdf", parser_version=fitz.VersionBind, total_pages=doc.page_count,
                      selected_pages=selected, mode="characters" if characters else "words",
                      extraction_options={"pages": pages, "maximum": maximum, "characters": characters,
                                          "ocr": ocr, "language": language})
        for number in selected:
            page = doc[number - 1]
            width, height = page.cropbox.width, page.cropbox.height
            words = [{"text": word[4], "bbox": list(word[:4]), "block": word[5], "source_line": word[6]}
                     for word in page.get_text("words") if ws(word[4])]
            body = [w for w in words if .08 * height <= w["bbox"][1] <= .92 * height]
            images = [x["bbox"] for x in page.get_image_info()]
            coverage = image_coverage(images, width, height)
            sparse = not words or len(body) < 10 and coverage >= .5
            page_data = {"page": number, "rotation": page.rotation, "native_size": [width, height],
                         "display_size": [page.rect.width, page.rect.height], "cropbox": list(page.cropbox),
                         "native_to_display": list(page.rotation_matrix), "needs_reading": sparse,
                         "image_cover_estimate": round(coverage, 3), "geometry": True}
            result["pages"].append(page_data)
            if render or (sparse and ocr):
                target = render or path.parent / "pdf-previews"
                target.mkdir(parents=True, exist_ok=True)
                image = target / f"page-{number:03d}.png"
                page.get_pixmap(dpi=144, alpha=False).save(image)
                fitz.Pixmap(str(image))
                result["previews"].append({"page": number, "path": str(image), "sha256": sha(image), "dpi": 144})
            if sparse and ocr:
                ocr_words, row = ocr_page(page, image, language, 144, fitz)
                result["ocr_runs"].append(dict(row, page=number))
                if ocr_words:
                    words = ocr_words
                    sparse = False
                    page_data["needs_reading"] = False
                    page_data["text_origin"] = "ocr"
            if sparse:
                result["limitations"].append(f"Physical page {number}: sparse text over image or empty text layer.")
            elif page_data.get("text_origin") == "ocr":
                result["limitations"].append(f"Physical page {number}: reread formula characters and OCR against the image.")
            for word in words:
                word["display_bbox"] = list(fitz.Rect(word["bbox"]) * page.rotation_matrix)
            ordered, gaps, reason = reading_blocks(words, width)
            page_data.update(gaps=gaps, reading_order=reason)
            for index, block in enumerate(ordered, 1):
                result["segments"].append({"segment_id": f"{result['source_id']}:p{number}:{index}",
                                           "text": " ".join(w["text"] for w in block), "page": number,
                                           "bbox": union([w["bbox"] for w in block]),
                                           "display_bbox": union([w["display_bbox"] for w in block]), "words": block})
            if characters:
                chars = []
                for block in page.get_text("rawdict", flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
                    for line in block.get("lines", []):
                        for span in line["spans"]:
                            chars.extend({"text": ch["c"], "size": span["size"], "font": span["font"],
                                          "bbox": list(ch["bbox"]),
                                          "display_bbox": list(fitz.Rect(ch["bbox"]) * page.rotation_matrix)}
                                         for ch in span["chars"])
                page_data["characters"] = chars
            if page.get_drawings() and hasattr(page, "find_tables"):
                try:
                    with redirect_stdout(StringIO()):
                        tables = page.find_tables().tables
                    for table in tables:
                        rows = table.extract()
                        result["tables"].append({"page": number, "bbox": list(table.bbox), "rows": rows,
                                                 "cells": [list(c) if c else None for c in table.cells],
                                                 "header": list(table.header.names)})
                except (RuntimeError, ValueError) as exc:
                    result["limitations"].append(f"Physical page {number}: table geometry unavailable ({exc}).")
        page_map = {page["page"]: page for page in result["pages"]}
        result["margin_candidates"] = margin_candidates(result["segments"], page_map)
        for i, table in enumerate(result["tables"]):
            for previous in result["tables"][:i]:
                if previous["page"] + 1 == table["page"] and previous["header"] == table["header"] and any(table["header"]):
                    result["continuation_candidates"].append({"pages": [previous["page"], table["page"]],
                                                              "header": table["header"]})
    result["status"] = "review" if result["limitations"] else "checked"
    return result


def find_phrases(report, phrases):
    pages = {p["page"]: p for p in report["pages"]}
    matches = {}
    for phrase in phrases:
        needle = ws(phrase)
        pattern = re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", re.I)
        locations = []
        for number, data in pages.items():
            rows = [s for s in report["segments"] if s["page"] == number]
            words = [w for row in rows for w in
                     (row["words"] or [{"text": t, "display_bbox": None} for t in ws(row["text"]).split()])]
            if data.get("geometry"):
                width, height = data["display_size"]
                words = [w for w in words if (box := w["display_bbox"]) and -.05 <= box[0] < box[2] <= width+.05
                         and -.05 <= box[1] < box[3] <= height+.05]
            offsets, end = [], 0
            for word in words:
                offsets.append((end, end + len(word["text"]), word))
                end += len(word["text"]) + 1
            for match in pattern.finditer(" ".join(w["text"] for w in words)):
                boxes = [w["display_bbox"] for begin, finish, w in offsets
                         if begin < match.end() and finish > match.start() and w.get("display_bbox")]
                locations.append({"page": number, "display_bbox": union(boxes)})
        matches[phrase] = locations
    return matches


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", help="PDF file, or 'extract' followed by a PDF file")
    parser.add_argument("source", nargs="?")
    parser.add_argument("--pages")
    parser.add_argument("--max-pages", type=int)
    parser.add_argument("--find", action="append", default=[])
    parser.add_argument("--characters", action="store_true")
    parser.add_argument("--ocr", action="store_true")
    parser.add_argument("--ocr-language", default="eng")
    parser.add_argument("--render", type=Path, metavar="DIRECTORY")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        if args.max_pages is not None and args.max_pages <= 0:
            raise ValueError("--max-pages must be positive")
        if (args.pdf == "extract") != bool(args.source):
            raise ValueError("Use 'extract PDF' or 'PDF'")
        if any(not ws(phrase) for phrase in args.find):
            raise ValueError("--find requires a nonempty phrase")
        if args.ocr and not args.render:
            if not args.report:
                raise ValueError("Specify --render DIRECTORY or --report FILE for OCR artifacts")
            args.render = args.report.parent / (args.report.stem + "-previews")
        pdf = Path(args.source or args.pdf).resolve(strict=True)
        extracting = args.pdf == "extract"
        report = extract(pdf, args.pages, args.max_pages if extracting else None, args.characters,
                         args.ocr, args.ocr_language, args.render)
        if not extracting:
            matches = find_phrases(report, args.find)
            missing = [phrase for phrase, hits in matches.items() if not hits]
            over = args.max_pages is not None and report["total_pages"] > args.max_pages
            report.update(matches=matches, missing=missing, max_pages=args.max_pages, page_limit_exceeded=over)
            if missing or over:
                report["status"] = "review"
            if not args.characters:
                del report["segments"]
        dump(report, args.report)
        return 0 if report["status"] == "checked" else 2
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        dump({"status": "failed", "error": str(exc)}, args.report)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
