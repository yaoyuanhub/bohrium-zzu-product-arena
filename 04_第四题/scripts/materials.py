"""Create compact, portable selectors on the exact material supplied by the case."""
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from importlib.metadata import version
from pathlib import Path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_file(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".np-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def write_json(path, obj):
    write_file(path, json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_blocks(value, pointer=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from json_blocks(v, pointer + "/" + k.replace("~", "~0").replace("/", "~1"))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from json_blocks(v, pointer + "/" + str(i))
    else:
        yield "json:" + pointer, value if isinstance(value, str) else json.dumps(value)


def pdf_pages(path, view):
    exe = shutil.which("pdftotext")
    if exe:
        try:
            data = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(path), "-"],
                                  capture_output=True, check=True, timeout=90)
            pages = data.stdout.decode("utf-8").replace("\r\n", "\n").split("\f")
            view["extractor"] = "pdftotext -layout -enc UTF-8"
            return pages[:-1] if pages and pages[-1] == "" else pages
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass
    from pypdf import PdfReader
    view["extractor"] = "pypdf " + version("pypdf")
    return [p.extract_text() or "" for p in PdfReader(str(path)).pages]


def extract(path, raw, view):
    ext = path.suffix.lower()
    if ext == ".pdf":
        for i, page in enumerate(pdf_pages(path, view), 1):
            yield "pdf-page:" + str(i), page
        return
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
        yield "image:1", ""
        return
    if ext not in {".json", ".jsonl", ".csv", ".tsv", ".txt", ".md", ".tex", ".xml", ".html"}:
        raise ValueError("unsupported format; use an available renderer and document the derived view")
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if ext == ".json":
        yield from json_blocks(json.loads(text))
    elif ext == ".jsonl":
        for i, line in enumerate(text.splitlines(), 1):
            if line.strip():
                yield from json_blocks(json.loads(line), "/line-" + str(i))
    elif ext in {".csv", ".tsv"}:
        reader = csv.reader(io.StringIO(text), delimiter="," if ext == ".csv" else "\t")
        for r, row in enumerate(reader, 1):
            for c, cell in enumerate(row, 1):
                yield f"cell:R{r}C{c}", cell
    else:
        for m in re.finditer(r"[^\n]+(?:\n(?![ \t]*\n)[^\n]+)*", text):
            first = text.count("\n", 0, m.start()) + 1
            yield f"line:{first}", m.group()


def index_files(paths, root):
    documents, warnings = {}, []
    root = Path(root).resolve()
    for name in paths:
        path = Path(name).resolve()
        key = path.relative_to(root).as_posix()
        try:
            raw = path.read_bytes()
            record = {"sha256": digest(raw), "blocks": {}, "view": {"type": path.suffix.lower()}}
            documents[key] = record
            record["blocks"].update(extract(path, raw, record["view"]))
            if not any(v.strip() for v in record["blocks"].values()):
                warnings.append({"file": key, "reason": "no selectable text; inspect rendered material"})
            elif path.suffix.lower() == ".pdf":
                for loc, value in record["blocks"].items():
                    if not value.strip():
                        warnings.append({"file": key, "locator": loc, "reason": "page requires visual inspection"})
        except Exception as exc:
            # Parser-specific exceptions vary by optional PDF backend. Keep other documents.
            warnings.append({"file": key, "reason": f"{type(exc).__name__}: {exc}"})
    return {"index_version": 1, "documents": documents, "warnings": warnings}


def anchor(spec, documents):
    file, locator = spec["file"], spec["locator"]
    doc = documents[file]
    block = doc["blocks"][locator]
    shared = {"file": file, "locator": locator, "source_sha256": doc["sha256"]}
    if spec.get("mode") == "visual":
        if not locator.startswith(("pdf-page:", "image:")):
            raise ValueError("visual selector needs an indexed PDF page or image")
        box = spec["region"]
        if not (isinstance(box, list) and len(box) == 4 and all(type(v) in (float, int) for v in box)
                and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
            raise ValueError("invalid normalized [left,top,right,bottom] region")
        for key in ("description", "panel", "inspection"):
            if not isinstance(spec.get(key), str) or not spec[key].strip():
                raise ValueError("visual selector requires " + key)
        return dict(shared, mode="visual", region=box, **{k: spec[k] for k in ("description", "panel", "inspection")})
    quote = spec["quote"]
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError("empty quote")
    pattern = r"\s+".join(re.escape(t) for t in quote.split())
    # A truncated numeral or missing minus sign is not an exact numerical quote.
    if quote.strip()[0].isdigit():
        pattern = r"(?<![\d.−+\-])" + pattern
    if quote.strip()[-1].isdigit():
        pattern += r"(?!\d|\.\d|[eE][+\-]?\d)"
    matches = [m for m in re.finditer(pattern, block)
               if ("start" not in spec or m.start() == spec["start"])
               and ("prefix" not in spec or block[:m.start()].endswith(spec["prefix"]))
               and ("suffix" not in spec or block[m.end():].startswith(spec["suffix"]))]
    if len(matches) != 1:
        raise ValueError(f"{file} {locator}: {len(matches)} matches for {quote[:100]!r}; inspect block, specify start or context")
    m = matches[0]
    return dict(shared, mode="text", exact=m.group(), start=m.start(), end=m.end(),
                prefix=block[max(0, m.start()-32):m.start()], suffix=block[m.end():m.end()+32])

