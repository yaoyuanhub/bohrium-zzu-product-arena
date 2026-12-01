"""Build a paragraph inventory from UTF-8 text, Markdown or a text-layer PDF."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

BLOCK_START = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+\.\s+|(?:Figure|Fig\.|Table)\s+\d+\b|[图表]\s*\d+)")
TABLE_ROW = re.compile(r"^\s*\|")


def paragraphs(page):
    lines = page.splitlines()
    first = 0
    for index, line in enumerate(lines):
        boundary = not line.strip() or BLOCK_START.match(line) or TABLE_ROW.match(line)
        if boundary and first < index:
            yield first + 1, index, "\n".join(lines[first:index])
            first = index
        if not line.strip():
            first = index + 1
        elif TABLE_ROW.match(line) or re.match(r"^\s*#{1,6}\s+", line):
            yield index + 1, index + 1, line
            first = index + 1
    if first < len(lines):
        yield first + 1, len(lines), "\n".join(lines[first:])


def load_pages(path, layout):
    if path.suffix.lower() == ".pdf":
        command = ["pdftotext", "-enc", "UTF-8"]
        if layout:
            command.append("-layout")
        try:
            result = subprocess.run(command + [str(path.resolve()), "-"], capture_output=True, timeout=90)
            if result.returncode:
                raise ValueError(result.stderr.decode("utf-8", "replace").strip()[:300])
            text = result.stdout.decode("utf-8-sig")
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            try:
                import fitz
            except ImportError:
                raise ValueError(f"pdftotext unavailable or failed ({error}); PyMuPDF unavailable. Inspect original pages.") from error
            with fitz.open(path) as doc:
                if doc.needs_pass:
                    raise ValueError("PDF is encrypted; obtain readable material")
                pages = [page.get_text("text", sort=True) for page in doc]
            return pages, True, "PyMuPDF sorted text (pdftotext fallback)"
        paged = True
        method = "pdftotext -layout" if layout else "pdftotext"
    elif path.suffix.lower() in {".txt", ".md"}:
        text = path.read_text(encoding="utf-8-sig")
        paged = "\f" in text
        method = "UTF-8 text"
    else:
        raise ValueError("Provide a PDF, UTF-8 .txt or .md; use a format-aware reader for other sources.")
    pages = text.split("\f")
    if len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    return pages, paged, method


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--layout", action="store_true", help="Ask pdftotext to retain physical layout")
    parser.add_argument("--first", type=int, default=1, help="First physical page, inclusive")
    parser.add_argument("--last", type=int, help="Last physical page, inclusive")
    args = parser.parse_args()
    if args.source.resolve() == args.inventory.resolve():
        raise ValueError("Inventory and source must have different paths")
    pages, paged, method = load_pages(args.source, args.layout)
    last = len(pages) if args.last is None else args.last
    if not 1 <= args.first <= last <= len(pages):
        raise ValueError("Requested page range is outside the available material")
    blocks, warnings = [], []
    for page_num in range(args.first, last + 1):
        page = pages[page_num - 1]
        if not page.strip():
            warnings.append(f"{args.source.name}, page {page_num}: no extracted text; inspect the original.")
        for first, end, value in paragraphs(page):
            prefix = f"p{page_num:04d}-" if paged else ""
            location = f"physical page {page_num}, " if paged else ""
            blocks.append({"id": f"{prefix}L{first:04d}", "anchor": f"{args.source.name}, {location}lines {first}-{end}", "source": value})
    if not blocks and not warnings:
        warnings.append("The selected scope yielded no source blocks.")
    inventory = {"document": args.source.name, "extraction_method": method, "blocks": blocks, "warnings": warnings}
    args.inventory.parent.mkdir(parents=True, exist_ok=True)
    args.inventory.write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(blocks)} source blocks, {len(warnings)} extraction warnings")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
