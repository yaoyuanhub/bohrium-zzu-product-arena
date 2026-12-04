"""Index paper text with reproducible locators. Python 3.8+, optional Poppler."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from html.parser import HTMLParser


def norm(text):
    return " ".join(unicodedata.normalize("NFKC", text).replace("\u00ad", "").split())


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as stream:
        temp = stream.name
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    os.replace(temp, path)


class ArticleText(HTMLParser):
    """Keep heading order, row and block boundaries in conventional article HTML."""
    ignored = {"nav", "script", "style", "footer", "noscript", "head", "aside"}
    blocks = {"p", "div", "article", "li", "table", "figcaption", "caption", "pre", "section", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = []
        self.parts = []
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        if tag in self.ignored:
            self.hidden.append(tag)
        if self.hidden:
            return
        if tag == "tr":
            self.in_cell = False
            self.parts.append("\n")
        elif tag in {"th", "td"}:
            self.in_cell = True
            self.parts.append(" | ")
        elif self.in_cell and (tag in self.blocks or tag == "br"):
            self.parts.append(" ")
        elif re.fullmatch("h[1-6]", tag):
            self.parts.extend(["\n\n", "#" * int(tag[1]) + " "])
        elif tag in self.blocks:
            self.parts.append("\n\n")
        elif tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in {"th", "td", "tr"}:
            self.in_cell = False
        elif self.in_cell and tag in self.blocks:
            self.parts.append(" ")
        elif tag in self.blocks or re.fullmatch("h[1-6]", tag):
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def extract_pdf(path, warnings):
    binary = shutil.which("pdftotext")
    problem = "pdftotext unavailable"
    if binary:
        try:
            proc = subprocess.run([binary, "-layout", "-enc", "UTF-8", str(path.resolve()), "-"],
                                  capture_output=True, timeout=120)
            if proc.returncode == 0:
                return proc.stdout.decode("utf-8"), "pdf-layout"
            problem = proc.stderr.decode("utf-8", "replace").strip()[:400] or "pdftotext failed"
        except (OSError, subprocess.TimeoutExpired) as exc:
            problem = str(exc)
    warnings.append({"kind": "parser_fallback", "detail": problem})
    try:
        import fitz
    except ImportError as exc:
        raise ValueError(problem + "; no PyMuPDF fallback; use a verified page transcript") from exc
    try:
        with fitz.open(path) as pdf:
            if pdf.needs_pass:
                raise ValueError("encrypted PDF requires authorized readable copy")
            pages = []
            for page in pdf:
                chunks = page.get_text("blocks", sort=True)
                pages.append("\n\n".join(chunk[4] for chunk in chunks if chunk[6] == 0))
            return "\f".join(pages), "pdf-pymupdf"
    except RuntimeError as exc:
        raise ValueError("PDF fallback failed: " + str(exc)) from exc


def extract(path, warnings):
    ext = path.suffix.lower()
    if ext == ".pdf":
        return extract_pdf(path, warnings)
    if ext not in {".txt", ".md", ".markdown", ".html", ".htm"}:
        raise ValueError("convert with the runtime's format-specific reader; record original location")
    text = path.read_text(encoding="utf-8-sig")
    if "\x00" in text:
        raise ValueError("unexpected binary/UTF-16 input; inspect encoding")
    if ext in {".html", ".htm"}:
        reader = ArticleText()
        reader.feed(text)
        reader.close()
        return "".join(reader.parts), "html-blocks"
    return text, "source-lines"


def make_index(paths):
    docnames = [p.name for p in paths]
    if len(set(docnames)) != len(docnames):
        raise ValueError("duplicate filenames: stage uniquely named copies and retain the mapping")
    docs, blocks = [], []
    for num, path in enumerate(paths, 1):
        doc = {"id": "D%d" % num, "file": path.name, "warnings": []}
        docs.append(doc)
        try:
            doc["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            text, mode = extract(path, doc["warnings"])
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            doc["warnings"].append({"kind": "read_failed", "detail": str(exc)})
            continue
        doc["mode"] = mode
        pages = text.replace("\r\n", "\n").split("\f")
        if mode == "pdf-layout" and pages[-1] == "" and len(pages) > 1:
            pages.pop()
        parents = []
        serial = 0
        for page, body in enumerate(pages, 1):
            if len(norm(body)) < 30 and mode.startswith("pdf-"):
                doc["warnings"].append({"kind": "sparse_text", "pdf_page": page})
            if mode == "pdf-layout" and sum(bool(re.search(r"\S {5,}\S", line)) for line in body.splitlines()) >= 4:
                doc["warnings"].append({"kind": "layout_review", "pdf_page": page})
            buffer = []
            begin = 0
            def flush(last):
                nonlocal serial
                if not buffer:
                    return
                serial += 1
                info = {"id": "%s.B%04d" % (doc["id"], serial), "doc": doc["id"],
                        "section": [h[1] for h in parents], "lines": [begin, last],
                        "text": "\n".join(buffer)}
                if mode.startswith("pdf-"):
                    info["pdf_page"] = page
                elif len(pages) > 1:
                    info["text_segment"] = page
                blocks.append(info)
                buffer.clear()
            for lineno, line in enumerate(body.splitlines(), 1):
                stripped = line.strip()
                heading = re.fullmatch(r"(#{1,6})[ \t]+(.+)", stripped)
                if not stripped or heading:
                    flush(lineno - 1)
                if heading:
                    level, title = len(heading[1]), heading[2]
                    parents = [item for item in parents if item[0] < level] + [(level, title)]
                if stripped:
                    if not buffer:
                        begin = lineno
                    buffer.append(line.rstrip())
                    if heading:
                        flush(lineno)
            flush(len(body.splitlines()))
        if serial == 0:
            doc["warnings"].append({"kind": "empty"})
        doc["blocks"] = serial
    return {"version": 1, "documents": docs, "blocks": blocks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    build = sub.add_parser("build")
    build.add_argument("output")
    build.add_argument("files", nargs="+", type=Path)
    find = sub.add_parser("find")
    find.add_argument("index")
    find.add_argument("query", help="literal substring in text, section or ID")
    find.add_argument("--limit", type=int, default=12)
    verify = sub.add_parser("check-files", help="verify the current files against a saved index")
    verify.add_argument("index")
    verify.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    if args.cmd == "build":
        idx = make_index(args.files)
        write_json(args.output, idx)
        print(json.dumps(idx["documents"], ensure_ascii=False))
        return 0 if idx["blocks"] else 2
    if args.cmd == "check-files":
        docs = read_json(args.index)["documents"]
        if len(docs) != len(args.files):
            print("file manifest length changed")
            return 2
        for doc, path in zip(docs, args.files):
            if (doc["file"] != path.name or not path.is_file() or
                    doc.get("sha256") != hashlib.sha256(path.read_bytes()).hexdigest()):
                print("missing, changed or reordered: " + str(path))
                return 2
        print("source manifest verified")
        return 0
    query = norm(args.query).casefold()
    hits = [b for b in read_json(args.index)["blocks"]
            if query in norm(" ".join([b["id"], *b["section"], b["text"]])).casefold()]
    for b in hits[:args.limit]:
        print(json.dumps(b, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
