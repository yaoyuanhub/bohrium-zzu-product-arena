"""Extract candidate text blocks with physical page or line anchors."""

import argparse
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

from common import require, write_json


def document_page_count(source):
    executable = shutil.which("pdfinfo")
    if executable:
        try:
            result = subprocess.run([executable, str(source)], capture_output=True, timeout=15,
                                    env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired):
            return None
        match = re.search(rb"(?m)^Pages:[ \t]*(\d+)", result.stdout)
        if result.returncode == 0 and match:
            return int(match[1])
    return None


def extract_pdf(source, first, last, layout):
    executable = shutil.which("pdftotext")
    problems = []
    if executable:
        command = [executable, "-enc", "UTF-8"]
        if first is not None or last is not None:
            command += ["-f", str(first or 1)]
        if last is not None:
            command += ["-l", str(last)]
        if layout:
            command.append("-layout")
        try:
            run = subprocess.run(command + [str(source), "-"], capture_output=True, timeout=90)
            if run.returncode == 0:
                pages = run.stdout.decode("utf-8").replace("\r\n", "\n").split("\f")
                if pages[-1] == "":
                    pages.pop()
                total = document_page_count(source)
                start = first or 1
                stop = last if last is not None else total
                require(total is None or (start <= total and (stop is None or stop <= total)),
                        "Requested range exceeds the physical PDF pages")
                expected = stop - start + 1 if stop is not None else None
                if pages and (expected is None or len(pages) == expected):
                    return pages, "pdftotext", problems, total
                problems.append("pdftotext: extracted page boundaries do not match the requested range")
            else:
                problems.append("pdftotext: " + run.stderr.decode("utf-8", errors="replace").strip())
        except (OSError, subprocess.TimeoutExpired, UnicodeError) as exc:
            problems.append(f"pdftotext: {exc}")
    try:
        import fitz
    except ImportError as exc:
        details = "; ".join(problems) or "pdftotext unavailable"
        raise ValueError(f"PDF extraction unavailable ({details}). Use declared rendering/OCR tools.") from exc
    try:
        with fitz.open(str(source)) as doc:
            start, stop = first or 1, last or len(doc)
            require(not doc.needs_pass, "PDF requires a password")
            require(1 <= start <= stop <= len(doc), "Requested range exceeds the physical PDF pages")
            return [doc[i].get_text(sort=layout) for i in range(start - 1, stop)], "PyMuPDF", problems, len(doc)
    except RuntimeError as exc:
        raise ValueError(f"PyMuPDF: {exc}") from exc


def anchored(lines, first=1):
    """Return each contiguous nonblank group with inclusive line bounds."""
    start = None
    group = []
    for number, line in enumerate([*lines, ""], first):
        if line.strip():
            if start is None:
                start = number
            group.append(line)
        elif group:
            yield start, number - 1, "\n".join(group)
            start, group = None, []


def page_check(number, text):
    chars = [item for item in text if not item.isspace()]
    findings = []
    if not chars:
        findings.append("no_text")
    elif len(chars) < 80:
        findings.append("low_text_volume")
    if any(char == "\ufffd" or unicodedata.category(char) in {"Co", "Cc"} for char in chars):
        findings.append("suspect_glyph")
    if sum(bool(re.search(r"\S[ \t]{4,}\S", line)) for line in text.splitlines()) >= 3:
        findings.append("check_column_or_table_order")
    return {"page": number, "nonspace_characters": len(chars), "findings": findings}


def inventory(source, first, last, layout):
    require(source.is_file(), f"Source does not exist: {source}")
    require((first is None or first > 0) and (last is None or last >= (first or 1)),
            "Invalid inclusive range")
    blocks = []
    warnings = []
    page_details = {}
    suffix = source.suffix.lower()
    if suffix == ".pdf":
        pages, method, notes, total = extract_pdf(source, first, last, layout)
        page_details = {"pdf_page_count": total, "requested_page_start": first or 1,
                        "requested_page_end": last, "extracted_page_count": len(pages),
                        "page_checks": [page_check(number, page) for number, page in enumerate(pages, first or 1)]}
        for number, page in enumerate(pages, first or 1):
            groups = list(anchored(page.splitlines()))
            for start, end, original in groups:
                blocks.append({"id": f"p{number:04d}-l{start:04d}", "pages": [number],
                               "anchor": f"PDF physical page {number}, extracted lines {start}-{end}",
                               "source": original})
            if not groups:
                reason = f"Physical page {number} has no extracted text. Check rendered page and OCR availability."
                blocks.append({"id": f"p{number:04d}-no-text", "pages": [number],
                               "anchor": f"PDF physical page {number}", "source": "", "source_issue": reason})
        notes.append("Verify read order, captions, tables, formulas and page labels against the rendered original.")
    else:
        require(suffix in {".txt", ".md", ".markdown"}, "Supported formats: UTF-8 TXT/Markdown and PDF")
        require(not layout, "--layout is for PDF")
        lines = source.read_text(encoding="utf-8-sig").splitlines()
        if first is not None or last is not None:
            require((last or first or 1) <= len(lines), "Requested range exceeds text lines")
        for start, end, original in anchored(lines[(first or 1) - 1:last], first or 1):
            blocks.append({"id": f"l{start:04d}", "anchor": f"lines {start}-{end}", "source": original})
        if not blocks:
            warnings.append("The selected text range contains no nonblank content.")
        method, notes = "UTF-8 text", []
    return {"source_file": source.name, "method": method, "extraction_notes": notes,
            "warnings": warnings, "blocks": blocks, **page_details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--first", type=int)
    parser.add_argument("--last", type=int)
    parser.add_argument("--layout", action="store_true")
    args = parser.parse_args()
    try:
        require(args.source.resolve() != args.inventory.resolve(), "Inventory must use a separate path")
        write_json(args.inventory, inventory(args.source, args.first, args.last, args.layout))
    except (OSError, ValueError) as exc:
        print(f"read_source: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
