"""Extract versioned evidence views, with source coordinates and reading order."""
import csv
from io import StringIO
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata
import xml.etree.ElementTree as ET

from common import digest, load, loads, sha, under
from science import CITED_AUTHOR, MODAL, normal, tokens
from tables import tabulate_document

TEXT = {".txt", ".md", ".rst"}
TABLE = {".csv", ".tsv"}
IMAGE = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".gif", ".svg"}
EXTENSIONS = TEXT | TABLE | IMAGE | {".pdf", ".json", ".jsonl", ".xml", ".jats"}
SECTION = re.compile(
    r"^(?:[#\s]+|(?:[IVX]+|\d+(?:\.\d+)*)[.\s]+)*"
    r"(Abstract|Background|Introduction|(?:Materials and )?Methods|Methodology|"
    r"Experimental(?: setup)?|Results?(?: and Discussion)?|Discussion|Conclusions?|"
    r"References|Acknowledg(?:e)?ments|Limitations|摘要|背景|引言|方法|材料与方法|结果(?:与讨论)?|讨论|结论|参考文献|局限性)"
    r"(?:\s*[:：]\s*|\s*$)", re.I
)
SIGNAL = re.compile(
    r"\b(?:increased?|decreased?|higher|lower|difference|significant|compared|only|may|"
    r"suggests?|associated|observed|reported|table|fig(?:ure)?|versus|not|no|could)\b|"
    r"(?<!\w)[−-]?\d+(?:\.\d+)?\s*(?:%|mm|cm|kHz|Hz|ms|kg|°C|±)|"
    r"显著|观察到|未检出|增加|下降|相比|可能|表\s*\d|图\s*\d", re.I
)
PDF_HEADING = re.compile(r"^(?:[IVX]+[.]|[A-Z][.])\s+([A-Z][A-Za-z][A-Za-z /-]{3,65})$")
SENTENCE = re.compile(r"(?:[。！？]+|[.!?]+(?=\s|$))(?=\s|$|[\u3400-\u9fff])")
DOI = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
METADATA = ("title", "authors", "year", "version", "identifier", "source_type", "license")


def declared(case):
    for key in ("files", "input_files", "materials", "sources", "artifacts"):
        entries = case.get(key)
        if isinstance(entries, (dict, list)):
            if isinstance(entries, dict) and any(k in entries for k in ("path", "file", "filename")):
                entries = [entries]
            elif isinstance(entries, dict):
                entries = [dict(value, path=value.get("path", value.get("file", key)))
                           if isinstance(value, dict) else {"path": value}
                           for key, value in entries.items()]
            result = {}
            for entry in entries:
                if isinstance(entry, str):
                    result[entry] = {}
                elif isinstance(entry, dict):
                    path = next((entry[k] for k in ("path", "file", "filename")
                                 if isinstance(entry.get(k), str)), None)
                    if path:
                        result[path] = entry
            if result or key in {"files", "input_files", "materials"}:
                return result
    return None


def add(blocks, locator, text, section="", kind="paragraph", **extra):
    flags = list(extra.pop("flags", []))
    if "\ufffd" in text or any(unicodedata.category(c) == "Cc" and c not in "\t\r\n" for c in text):
        flags.append("character_decode_review")
    blocks[locator] = dict(text=text, section=section, kind=kind, flags=flags, **extra)


def text_blocks(text, markdown):
    blocks, lines, section = {}, text.splitlines(keepends=True), ""
    offset = 0
    while offset < len(lines):
        line = lines[offset].rstrip("\r\n")
        if not line.strip():
            offset += 1
            continue
        heading = SECTION.match(line.strip())
        coded = markdown and re.match(r"^\s*#{1,6}\s+(.+?)\s*#*\s*$", line)
        if coded or (heading and heading.end() == len(line.strip())):
            section = (coded or heading)[1]
            add(blocks, f"line:{offset + 1}", line, section, "heading", first_line=offset + 1)
            offset += 1
            continue
        kind = "table" if markdown and "|" in line else "paragraph"
        if markdown and re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", line):
            kind = "list"
        end = offset + 1
        while end < len(lines) and lines[end].strip() and not SECTION.match(lines[end].strip()):
            if markdown and re.match(r"^\s*(?:#|[-*+]\s|\d+[.)]\s)", lines[end]):
                break
            end += 1
        add(blocks, f"line:{offset + 1}", "".join(lines[offset:end]).rstrip("\r\n"),
            section, kind, first_line=offset + 1)
        offset = end
    return blocks


def json_blocks(value, blocks, pointer="", section="", kind="paragraph", marker=None):
    if isinstance(value, dict):
        marker = value.get("id", value.get("label", marker))
        title = value.get("heading", value.get("section", value.get("title")))
        if isinstance(title, str) and title:
            section = title
        for key, item in value.items():
            token = key.replace("~", "~0").replace("/", "~1")
            group = key.lower()
            role = ("metadata" if group in {"metadata", "authors", "author", "doi", "year", "version"}
                    else "heading" if group in {"title", "heading", "section", "id", "label"}
                    else "table" if group in {"table", "tables", "rows", "cells", "columns"}
                    else "caption" if group in {"caption", "legend"} else kind)
            child_section = key if SECTION.fullmatch(key) else section
            json_blocks(item, blocks, pointer + "/" + token, child_section, role, marker)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            json_blocks(item, blocks, pointer + f"/{index}", section, kind, marker)
    else:
        text = value if isinstance(value, str) else str(value) if value is not None else "null"
        if isinstance(value, bool):
            text = str(value).lower()
        add(blocks, "json:" + pointer, text, section, kind, original_id=marker)


def element_text(element):
    return "".join(element.itertext()).strip()


def jats_blocks(text):
    if re.search(r"<!ENTITY\b", text, re.I):
        raise ValueError("JATS entity declarations require preprocessing")
    root = ET.fromstring(text)
    for tag in root.iter():
        tag.tag = tag.tag.rsplit("}", 1)[-1]
    blocks, counters, metadata = {}, {}, {}
    article = root.find(".//article-meta")
    if article is not None:
        title = article.find(".//article-title")
        if title is not None:
            metadata["title"] = element_text(title)
        license_node = article.find(".//permissions/license")
        if license_node is not None:
            location = next((v for k,v in license_node.attrib.items() if k.rsplit("}",1)[-1]=="href"),None)
            rights = location or element_text(license_node)
            if rights:
                metadata["license"] = rights
        license_node = article.find(".//license")
        if license_node is not None:
            license_text = element_text(license_node)
            metadata["license"] = license_text or next((v for k,v in license_node.attrib.items() if k.endswith("href")), None)
        names = []
        for person in article.findall("./contrib-group/contrib"):
            if person.get("contrib-type", "author") != "author":
                continue
            name = person.find("name")
            collab = person.find("collab")
            if name is not None:
                names.append(" ".join(t for t in (name.findtext("given-names"), name.findtext("surname")) if t))
            elif collab is not None:
                names.append(element_text(collab))
        if names:
            metadata["authors"] = names
        for field, value in (("year", article.findtext("./pub-date/year")),
                             ("version", article.findtext("./article-version")),
                             ("identifier", article.findtext("./article-id[@pub-id-type='doi']"))):
            if value:
                metadata[field] = int(value) if field == "year" and value.isdigit() else value
        for key, value in metadata.items():
            add(blocks, "jats:/front/" + key, "; ".join(value) if isinstance(value, list) else str(value),
                "Front", "metadata")
    labels = {"p": "paragraph", "tr": "table", "caption": "caption", "table-wrap-foot": "table_note",
              "title": "heading", "label": "heading", "fn": "table_note"}

    def walk(node, chain=(), section="", origin=None, headers=()):
        if node.tag == "abstract":
            section, chain = "Abstract", ("Abstract",)
        elif node.tag == "sec":
            section = node.findtext("title") or section or "Section"
            chain += (section.replace("/", "%2F").strip(),)
        elif node.tag == "ref-list":
            section, chain = "References", chain + ("References",)
        elif node.tag in {"table-wrap", "fig"}:
            label = node.findtext("label") or node.get("id") or node.tag
            base = (chain, label)
            counters[base] = counters.get(base, 0) + 1
            suffix = f":{counters[base]}" if counters[base] > 1 else ""
            chain += (label.replace("/", "%2F") + suffix,)
            origin = node.get("id", label)
        if node.tag in {"thead", "tbody", "tfoot"}:
            chain += (node.tag,)
        if node.tag == "table":
            headers = tuple(
                tuple({"text": element_text(cell), "colspan": cell.get("colspan", "1"),
                       "rowspan": cell.get("rowspan", "1")} for cell in row)
                for row in node.findall("./thead/tr")
            )
        if node.tag in labels:
            key = (chain, node.tag)
            counters[key] = counters.get(key, 0) + 1
            locator = "jats:/" + "/".join((*chain, f"{node.tag}:{counters[key]}"))
            cells = [element_text(cell) for cell in node if cell.tag in {"td", "th"}]
            text = " | ".join(cells) if node.tag == "tr" else element_text(node)
            extra = {"cells": cells, "row_label": cells[0] if cells else None, "header_rows": headers} if node.tag == "tr" else {}
            add(blocks, locator, text, section, labels[node.tag],
                original_id=node.get("id", origin), **extra)
            return
        for child in node:
            walk(child, chain, section, origin, headers)

    walk(root)
    return blocks, metadata


def pdf_pages(path, expected):
    if expected in (None, "pdftotext-layout") and shutil.which("pdftotext"):
        try:
            result = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            result = None
        if result is not None and result.returncode == 0:
            pages = result.stdout.decode("utf-8", errors="replace").split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            banner = subprocess.run(["pdftotext", "-v"], capture_output=True, timeout=10)
            version = (banner.stderr or banner.stdout).decode(errors="replace").splitlines()
            return pages, "pdftotext-layout", version[0] if version else "unknown"
    if expected in (None, "pypdf"):
        try:
            import pypdf
        except ImportError:
            if expected == "pypdf":
                raise ValueError("Replaying this page view requires pypdf")
        else:
            try:
                pages = [p.extract_text() or "" for p in pypdf.PdfReader(path).pages]
            except pypdf.errors.PyPdfError as exc:
                raise ValueError(f"PDF cannot be read: {exc}") from exc
            return pages, "pypdf", pypdf.__version__
    if expected in (None, "pymupdf-page-v1"):
        try:
            import fitz
        except ImportError as exc:
            raise ValueError("PDF extraction needs pdftotext, pypdf or PyMuPDF") from exc
        with fitz.open(path) as document:
            return [page.get_text() for page in document], "pymupdf-page-v1", str(fitz.VersionBind)
    raise ValueError(f"Requested PDF extractor unavailable: {expected}")


def pdf_blocks(pages, view):
    blocks, section = {}, "Front"
    for number, page in enumerate(pages, 1):
        fits = [(0, section)]
        flags = []
        for match in re.finditer(r"(?m)^[ \t]*(\S.*)$", page):
            heading = SECTION.fullmatch(match[1].strip()) or PDF_HEADING.fullmatch(match[1].strip())
            if heading and heading.end() == len(match[1].strip()):
                section = heading[1]
                fits.append((match.start(1), section))
        if not page.strip():
            flags.append("no_text_layer")
        if len(re.findall(r"(?m)\S[ \t]{8,}\S", page)) >= 4:
            flags.append("verify_columns_on_page")
        elif view == "pypdf" and page.strip():
            flags.append("verify_pdf_reading_order")
        if re.search(r"(?i)\b(?:fig(?:ure)?\.?|table)\s+\d+|[±∓�]", page):
            flags.append("verify_figures_tables_or_symbols")
        printed = re.findall(r"(?m)^\s*((?:\d{1,8}-)?\d{1,4})\s*$", page)
        add(blocks, f"pdf-page:{number}", page, fits[0][1], "page", flags=flags,
            sections=fits, physical_page=number, printed_label=printed[-1] if printed else None)
    return blocks


def extract(path, relative, expected=None, with_layout=True, ocr_settings=None, cache=None, objects=True):
    before = digest(path)
    ext = path.suffix.lower()
    doc = {"file": relative, "sha256": before, "view": ext.lstrip(".") + "-v1",
           "extractor_version": "nanopub-evidence/1.0", "metadata_candidates": {}, "blocks": {}}
    blocks = doc["blocks"]
    if ext == ".pdf":
        pages, doc["view"], doc["extractor_version"] = pdf_pages(path, expected)
        doc["blocks"] = pdf_blocks(pages, doc["view"])
        if with_layout:
            from pdf_layout import add_geometry
            try:
                add_geometry(path, doc["blocks"], doc["view"], add, SECTION)
            except (ImportError, RuntimeError, ValueError) as exc:
                doc["layout_warning"] = f"PDF geometry unavailable: {exc}"
            if objects:
                try:
                    from pdf_objects import enrich
                    enrich(path,doc,add,ocr_settings or {"enabled":True,"language":"eng","dpi":240,"pages":[],"seconds":90},cache)
                except ImportError as exc:
                    doc["layout_warning"] = f"Page and table coordinates unavailable: {exc}"
        from_first_page = DOI.search(pages[0]) if pages else None
        if from_first_page:
            doc["metadata_candidates"]["identifier"] = {
                "value": from_first_page[0].rstrip(".;"), "locator": "pdf-page:1"
            }
    elif ext in IMAGE:
        add(blocks, "image:1", "", "Visual", "image", flags=["visual_review"])
    else:
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
        if ext in TEXT:
            doc["blocks"] = text_blocks(text, ext == ".md")
        elif ext in TABLE:
            for row, cells in enumerate(csv.reader(StringIO(text, newline=""),
                                        delimiter="\t" if ext == ".tsv" else ",", strict=True), 1):
                for col, cell in enumerate(cells, 1):
                    add(blocks, f"cell:R{row}C{col}", cell, "Table", "header" if row == 1 else "cell",
                        row=row, column=col)
        elif ext in {".xml", ".jats"}:
            doc["blocks"], metadata = jats_blocks(text)
            doc["metadata_candidates"] = {
                key: {"value": value, "locator": "jats:/front/" + key} for key, value in metadata.items()
            }
        elif ext == ".json":
            json_blocks(loads(text), blocks)
        elif ext == ".jsonl":
            for row, line in enumerate(text.splitlines(), 1):
                if line.strip():
                    json_blocks(loads(line), blocks, "/" + str(row - 1))
        else:
            raise ValueError(f"Unsupported material extension: {ext}")
    if ext == ".pdf" and pages and pages[0]:
        first = doc["blocks"]["pdf-page:1"]["text"]
        for label, pattern in (
            ("year", r"(?i)\bpublished\s+\d{1,2}\s+[A-Za-z]+\s+((?:19|20)\d{2})"),
            ("version", r"(?i)arXiv:\d{4}\.\d{4,6}(v\d+)\b"),
        ):
            found = re.search(pattern, first)
            if found:
                doc["metadata_candidates"][label] = {
                    "value": int(found[1]) if label == "year" else found[1],
                    "locator": "pdf-page:1", "quote": found[0],
                }
        first_line = next((line.strip() for line in first.splitlines() if line.strip()), "")
        if len(first_line) > 15:
            doc["metadata_candidates"]["title"] = {
                "value": first_line, "locator": "pdf-page:1", "requires_review": True,
            }
    if digest(path) != before:
        raise ValueError(f"Source changed during indexing: {relative}")
    if expected is not None and expected != doc["view"]:
        raise ValueError(f"Extraction view changed for {relative}")
    return doc


def index_tree(root, case, selected=None, ocr_settings=None, cache=None):
    inventory = declared(case)
    if selected is None:
        selected = list(inventory) if inventory is not None else [
            path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
        ]
    documents, warnings = {}, []
    for name in sorted(set(selected)):
        try:
            path = under(root, name)
            name = path.relative_to(root).as_posix()
            if name in {"case.json", "task.md"}:
                continue
            if inventory is not None and name not in inventory:
                raise ValueError("outside the declared case file list")
            if not path.is_file():
                raise ValueError("file missing")
            if path.suffix.lower() not in EXTENSIONS:
                raise ValueError("unsupported extension")
            documents[name] = extract(path, name, ocr_settings=ocr_settings, cache=cache)
            if documents[name]["view"] in {"csv-v1","tsv-v1","xml-v1","jats-v1"}:
                documents[name]["tables"] = tabulate_document(documents[name])
            if documents[name].get("layout_warning"):
                warnings.append({"file": name, "note": documents[name]["layout_warning"]})
            for locator, block in documents[name]["blocks"].items():
                if block["flags"]:
                    warnings.append({"file": name, "locator": locator, "flags": block["flags"]})
        except (ValueError, OSError, RuntimeError, KeyError, ET.ParseError, csv.Error,
                subprocess.SubprocessError) as exc:
            message = str(exc)
            category = ("password_protected_pdf" if re.search(r"password|decrypt|encrypted",message,re.I)
                        else "backend_unavailable" if "extractor unavailable" in message or "extraction needs" in message
                        else "unreadable_source")
            warnings.append({"file": name, "error": message, "status":category})
    return {"documents": documents, "warnings": warnings}


def catalog(index, case, task=""):
    groups, files, works, spans = {}, [], [], []
    inventory = declared(case) or {}
    identifiers, hashes = {}, {}
    terms = set(tokens(task)) - {"paper", "source", "evidence", "question", "physical", "answer", "using", "given"}
    focused_pages = {int(m) for m in re.findall(r"(?:physical page|page|第)\s*(\d+)", task, re.I)}
    focused_figures = {str(m).lower() for m in re.findall(r"(?:fig(?:ure)?[.]?|table|图|表)\s*(\d+(?:[.-]\d+)?[a-z]?)", task, re.I)}
    for number, (name, doc) in enumerate(sorted(index["documents"].items()), 1):
        supplied = inventory.get(name, {})
        identifier = supplied.get("identifier") or supplied.get("doi") or doc["metadata_candidates"].get("identifier", {}).get("value")
        if isinstance(identifier, str):
            identifier = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", identifier.lower().strip())
        group = supplied.get("work_id", supplied.get("source_group"))
        explicit = groups.get(str(group)) if group is not None else None
        work = explicit or (hashes.get(doc["sha256"]) if group is None else None)
        work = work or (identifiers.get(identifier) if isinstance(identifier, str) and group is None else None)
        if work is None:
            work = {"id": f"W{len(works) + 1}", "files": [], "identifier": identifier}
            works.append(work)
        if group is not None:
            groups[str(group)] = work
        hashes.setdefault(doc["sha256"], work)
        if isinstance(identifier, str):
            identifiers.setdefault(identifier, work)
        work["files"].append(name)
        file_id = f"S{number}"
        files.append({"id": file_id, "file": name, "work": work["id"], "sha256": doc["sha256"],
                      "view": doc["view"], "metadata_candidates": doc["metadata_candidates"]})
        span_number, layout_span, derived_span = 0, 0, 0
        for locator, block in doc["blocks"].items():
            value = block["text"]
            kind = block["kind"]
            runs = block.get("sections", [(0, block["section"])])
            sentence_number = 0
            for part, (start, section) in enumerate(runs):
                end = runs[part + 1][0] if part + 1 < len(runs) else len(value)
                fragment = value[start:end]
                breaks = ([m.end() for m in SENTENCE.finditer(fragment)
                           if not re.search(r"\b(?:Fig|Dr|et al|e\.g|i\.e)\.$", fragment[max(0, m.start()-8):m.end()], re.I)]
                           if kind in {"page", "paragraph", "list", "caption", "ocr_line"} else [])
                left = 0
                for right in sorted(set(breaks + [len(fragment)])):
                    raw = fragment[left:right]
                    trimmed = raw.strip()
                    if trimmed:
                        a = start + left + (len(raw) - len(raw.lstrip()))
                        b = a + len(trimmed)
                        if locator.startswith("pdf-block:"):
                            layout_span += 1
                            span_id = f"{file_id}.B{layout_span}"
                        elif locator.startswith(("pdf-table:","pdf-ocr:")):
                            derived_span += 1
                            span_id = f"{file_id}.D{derived_span}"
                        else:
                            span_number += 1
                            span_id = f"{file_id}.{span_number}"
                        signal = bool(SIGNAL.search(trimmed))
                        rank = 0
                        if kind not in {"heading", "metadata", "header", "margin"} and not re.search(r"references|参考文献|acknowledg", section, re.I):
                            rank = int(signal) * 3
                            if re.search(r"abstract|results?|conclusions?|discussion|摘要|结果|结论|讨论", section, re.I):
                                rank += 2
                            if rank and re.search(r"\d", trimmed):
                                rank += 1
                            overlap = set(tokens(trimmed)) & terms
                            if overlap:
                                rank += min(20, 4*len(overlap))
                            if block.get("physical_page") in focused_pages:
                                rank += 8
                            figure = block.get("figure", "")
                            if figure.split(":")[-1] in focused_figures:
                                rank += 10
                            if re.search(r"\d+[.]?\d*\s*(?:%|mm|cm|s\b|Hz)", trimmed):
                                rank += 2
                        hints = [tag for tag, matched in (("tentative", MODAL.search(trimmed)),
                                 ("secondary_attribution", CITED_AUTHOR.search(trimmed)),
                                 ("footnote", kind == "table_note"), ("figure_or_table", kind in {"caption", "table"}))
                                 if matched]
                        sentence_number += 1
                        spans.append(dict(id=span_id, file=name, locator=locator,
                                          section=section, start=a, end=b, kind=kind,
                                          flags=block["flags"], candidate_rank=rank, reading_hints=hints,
                                          paragraph_id=block.get("original_id") or locator,
                                          sentence=sentence_number, source_sha256=doc["sha256"]))
                    left = right
    return {"files": files, "works": works, "spans": spans}
