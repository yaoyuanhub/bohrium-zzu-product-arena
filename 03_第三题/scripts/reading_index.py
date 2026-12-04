"""Create a versioned, navigable index and expose bounded reading windows."""
from collections import Counter
import hashlib
import json
import re
import subprocess
import time
from xml.parsers.expat import ExpatError
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from paper_sources import structured
from page_ocr import apply_ocr
from pdf_document import SCHEMA as PDF_SCHEMA, imported as import_pdf, parse as bounded_pdf
from pdf_source import read_pdf
from source_index import norm, read_json


INDEX_VERSION = 4
INTERNAL_BLOCK_FIELDS = {"rows", "coordinate_rows", "grid_cells", "semantic_cells", "words", "line_spans", "ocr_duplicates"}


def sha256(path):
    try:
        with path.open("rb") as stream:
            signature = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                signature.update(chunk)
            return signature.hexdigest()
    except FileNotFoundError:
        return None


def make_index(paths, ocr_config=None, pdf_params=None, work=None):
    index = {"version": INDEX_VERSION, "documents": [], "sections": [], "blocks": []}
    budget = {"deadline": None, "spent": 0}
    for number, path in enumerate(paths, 1):
        document = {"id": "D%d" % number, "file": path.name, "path": str(path), "warnings": []}
        index["documents"].append(document)
        try:
            document["sha256"] = sha256(path)
            if document["sha256"] is None:
                raise FileNotFoundError("case material missing: " + str(path))
            if path.suffix.lower() == ".pdf":
                if pdf_params:
                    config = dict(ocr_config, selected=[["D1", n] for d, n in ocr_config["selected"] if d == document["id"]])
                    report = bounded_pdf(path, work / ("pdf-" + document["id"]), pdf_params, config,
                                         reset=pdf_params.get("reset", False))
                    if "document" not in report:
                        raise ValueError(report["reason"])
                    snapshot, slots, raw = import_pdf(report["document"])
                    mode, bookmarks = snapshot["source"]["backend"], snapshot["source"]["bookmarks"]
                    document["pdf_progress"] = report
                    for p in slots:
                        document["warnings"].extend(p["warnings"])
                        if p["state"] not in {"parsed", "not_requested"}:
                            document["warnings"].append({"kind": p["state"], "pdf_page": p["pdf_page"]})
                else:
                    raw, mode, slots, bookmarks = read_pdf(path, document["warnings"])
                document.update(pages=slots, bookmarks=bookmarks)
                if ocr_config and not pdf_params:
                    if budget["deadline"] is None:
                        budget["deadline"] = time.monotonic() + ocr_config["total_seconds"]
                    raw = apply_ocr(path, document, raw, ocr_config, budget)
            elif path.suffix.lower() == ".json":
                payload = read_json(path)
                if isinstance(payload, dict) and payload.get("schema") == PDF_SCHEMA:
                    snapshot, slots, raw = import_pdf(path, payload)
                    original = snapshot["source"]
                    mode = "pdf-page-json"
                    document.update(pages=slots, bookmarks=original["bookmarks"],
                                    original_file=original["file"], original_sha256=original["sha256"],
                                    original_backend=original["backend"])
                    for p in slots:
                        document["warnings"].extend(p["warnings"])
                        if p["state"] not in {"parsed", "not_requested"}:
                            document["warnings"].append({"kind": p["state"], "pdf_page": p["pdf_page"]})
                else:
                    raw, mode = structured(path)
            else:
                raw, mode = structured(path)
        except (OSError, ValueError, ParseError, ExpatError, BadZipFile, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
            document.update(mode="unreadable", blocks=0)
            document["warnings"].append({"kind": "missing" if not path.exists() else "read_failed", "detail": str(exc)})
            continue
        document["mode"] = mode
        add_sections(index, document, raw)
    index["ocr_config"] = ocr_config
    if pdf_params:
        index["pdf_params"] = {k: v for k, v in pdf_params.items() if k not in {"reset", "password_env"}}
    # Timings are receipts, not part of physical source or index identity.
    stable = json.loads(json.dumps(index, ensure_ascii=False))
    for doc in stable["documents"]:
        for slot in doc.get("pages", []):
            slot.get("ocr", {}).pop("elapsed_seconds", None)
    payload = json.dumps(stable, sort_keys=True, ensure_ascii=False).encode("utf-8")
    index["signature"] = hashlib.sha256(payload).hexdigest()
    return index


def add_sections(index, document, raw):
    key = document["id"]
    stack, sections, serial = [], [], 0

    def section(title, level, basis, block):
        new = {"id": "%s.S%03d" % (key, len(sections) + 1), "doc": key,
               "title": title, "level": level, "parent": stack[-1]["id"] if stack else None,
               "basis": basis, "first": block["id"], "last": block["id"]}
        if block.get("native_id"):
            new["native_id"] = block["native_id"]
        if "pdf_page" in block:
            new["pdf_pages"] = [block["pdf_page"]] * 2
        sections.append(new)
        stack.append(new)

    for record in raw:
        if not record["text"]:
            continue
        serial += 1
        b = dict(record, id="%s.B%04d" % (key, serial), doc=key, paragraph=serial)
        if "pdf_page" in b:
            b.setdefault("source_layer", "native")
        for cell in b.get("semantic_cells", []):
            cell.update(id="%s.R%d.C%d" % (b["id"], cell["row_number"], cell["column_number"]),
                        pdf_page=b["pdf_page"])
        if record.get("title") and not record.get("repeated_margin"):
            level = record["level"]
            while stack and stack[-1]["level"] >= level:
                stack.pop()
            section(record["title"], level, record.get("heading_basis", "source"), b)
        elif not stack:
            section(document["file"], 0, "inferred-document-opening", b)
        b["section_id"] = stack[-1]["id"]
        b["section"] = [s["title"] for s in stack if s["level"]]
        index["blocks"].append(b)
        for sec in stack:
            sec["last"] = b["id"]
            if "pdf_pages" in sec:
                sec["pdf_pages"][1] = b["pdf_page"]
    document["blocks"] = serial
    if not serial:
        document["warnings"].append({"kind": "empty", "detail": "no readable text"})
    index["sections"].extend(sections)


def reading_view(index):
    return "\n\n".join(
        "[{} | {}{}]{}".format(b["id"], b["section_id"],
                              " | PDF p." + str(b["pdf_page"]) if "pdf_page" in b else "",
                              "\n" + b["text"])
        for b in index["blocks"] if not (b.get("repeated_margin") or b.get("page_footer"))) + "\n"


def window(index, section, cursor, allowed):
    children = {section}
    for s in index["sections"]:
        if s["parent"] in children:
            children.add(s["id"])
    if section not in {s["id"] for s in index["sections"]}:
        raise ValueError("unknown section " + section)
    blocks = [b for b in index["blocks"] if b["section_id"] in children and not (b.get("repeated_margin") or b.get("page_footer"))]
    match = re.fullmatch(r"(\d+):(\d+)", cursor)
    if not match:
        raise ValueError("cursor must have the form block-offset:character-offset")
    offset, char = map(int, match.groups())
    if offset > len(blocks) or (offset == len(blocks) and char) or (offset < len(blocks) and char >= len(blocks[offset]["text"])):
        raise ValueError("cursor is outside the selected section")
    results = []
    while offset < len(blocks) and allowed:
        block = blocks[offset]
        fragment = block["text"][char:char + allowed]
        record = {k: v for k, v in block.items() if k not in INTERNAL_BLOCK_FIELDS}
        results.append(dict(record, text=fragment, character_offset=char))
        allowed -= len(fragment)
        char += len(fragment)
        if char == len(block["text"]):
            offset += 1
            char = 0
    return {"section": section, "blocks": results, "next": "%d:%d" % (offset, char) if offset < len(blocks) else None}


def locate(index, query, limit, section=None):
    query = norm(query).casefold()
    if not query:
        raise ValueError("enter a nonempty search term")
    blocks = index["blocks"]
    terms = re.findall(r"\w+", query)
    results = []
    for i, block in enumerate(blocks):
        if block.get("repeated_margin") or block.get("page_footer") or (section and block["section_id"] != section):
            continue
        text = norm(block["text"])
        label = block.get("label", "").casefold()
        haystack = " ".join([text, block["id"], *block["section"]]).casefold()
        counts = Counter(re.findall(r"\w+", haystack))
        if re.fullmatch(r"(?:fig(?:ure)?\.?|table|图|表)\s*\d+[a-z]?", query):
            equivalent = re.sub(r"^fig(?:ure)?\.?", "figure", query)
            equivalent = re.sub(r"^(图|表)", lambda m: "figure " if m[1] == "图" else "table ", equivalent)
            if " ".join(equivalent.split()) == label:
                score = 150
            elif re.search(r"(?<!\w)" + re.escape(query) + r"(?!\w)", haystack):
                score = 60
            else:
                continue
        elif query in haystack:
            score = 100 + min(20, haystack.count(query))
        elif terms and all(counts[t] for t in terms):
            score = min(50, sum(counts[t] for t in terms))
        else:
            continue
        pivot = max(0, text.casefold().find(query) - 150)
        context = [dict(id=b["id"], text=norm(b["text"])[:220]) for b in blocks[max(0, i-1):i+2]
                   if b["id"] != block["id"] and b["section_id"] == block["section_id"] and not b.get("repeated_margin")]
        record = {k: v for k, v in block.items() if k not in INTERNAL_BLOCK_FIELDS}
        results.append((score, i, dict(record, text=text[pivot:pivot+800],
                       context=context, preview_is_normalized=True)))
    results.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in results[:limit]]
