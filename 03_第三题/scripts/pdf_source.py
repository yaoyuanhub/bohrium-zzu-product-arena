"""Read PDF pages with geometry and retain physical page slots."""
from collections import Counter
import re
import shutil
import subprocess
from xml.etree import ElementTree as ET

from paper_sources import piece, table_text
from pdf_tables import collect_tables, collect_plumber


CAPTION = re.compile(r"^(Fig(?:ure)?\.?|Table|图|表)\s*(\d+[A-Za-z]?)(?=\s|[.:：—–]|$)", re.I)
HEADING = re.compile(r"^(?:(\d+(?:\.\d+)*\.?)[ \t]+)?"
                     r"(Abstract|Introduction|Methods?|Materials and Methods|Results?|Discussion|"
                     r"Conclusions?|References|Acknowledg[e]?ments?|Appendix|[A-Z][^.!?]{2,85})$", re.I)


def run_tool(args, timeout=100):
    binary = shutil.which(args[0])
    if not binary:
        raise OSError(args[0] + " unavailable")
    proc = subprocess.run([binary, *args[1:]], capture_output=True, timeout=timeout)
    if proc.returncode:
        raise ValueError(proc.stderr.decode("utf-8", "replace").strip()[:400] or args[0] + " failed")
    return proc.stdout


def geometric_order(blocks, width):
    """Use agreeing gutter positions and partition at cross-column spans."""
    if not blocks:
        return [], False, False
    left_edge = min(b["bbox"][0] for b in blocks)
    right_edge = max(b["bbox"][2] for b in blocks)
    middle = (left_edge + right_edge) / 2
    if right_edge - left_edge < width * .55:
        return sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0])), False, False
    left = [b for b in blocks if b["bbox"][0] < middle - width * .15 and b["bbox"][2] < middle + width * .02]
    right = [b for b in blocks if b["bbox"][0] > middle - width * .035 and b["bbox"][2] > middle + width * .15]
    paired = left and right and any(
        a["bbox"][1] <= b["bbox"][3] + 30 and b["bbox"][1] <= a["bbox"][3] + 30
        for a in left for b in right)
    if not paired:
        return sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0])), False, bool(left and right)
    left_ids, right_ids = {id(b) for b in left}, {id(b) for b in right}
    seam = (max(b["bbox"][2] for b in left) + min(b["bbox"][0] for b in right)) / 2
    barriers = sorted((b for b in blocks if b["bbox"][0] < seam - 6 and b["bbox"][2] > seam + 6),
                      key=lambda b: b["bbox"][1])
    rest = [b for b in blocks if b not in barriers]
    ordered = []
    for barrier in [*barriers, None]:
        split = (barrier["bbox"][1] + barrier["bbox"][3]) / 2 if barrier else float("inf")
        band = [b for b in rest if (b["bbox"][1] + b["bbox"][3]) / 2 < split]
        used = {id(b) for b in band}
        rest = [b for b in rest if id(b) not in used]
        for b in band:
            b["column"] = "left" if id(b) in left_ids or (id(b) not in right_ids and b["bbox"][0] < seam) else "right"
        ordered.extend(sorted(band, key=lambda b: (b["column"], b["bbox"][1], b["bbox"][0])))
        if barrier:
            barrier["column"] = "span"
            ordered.append(barrier)
    return ordered, True, False


def heading_and_caption(record, bookmarks, typical_size):
    rows = record["text"].splitlines()
    first = rows[0].strip()
    caption = CAPTION.match(first)
    tail = first[caption.end():].lstrip() if caption else ""
    if caption and (not tail or tail.startswith((".", ":", "：", "—", "–"))
                    or re.match(r"^\(?cont(?:inued)?\b", tail, re.I)):
        label = ("Table " if caption[1].casefold() in {"table", "表"} else "Figure ") + caption[2]
        record.update(kind="caption", label=label)
        return
    heading_line = first
    if len(rows) >= 2 and re.fullmatch(r"\d+(?:\.\d+)*\.?", first):
        heading_line += " " + rows[1].strip()
    for level, title in bookmarks:
        if " ".join(heading_line.split()).casefold() == " ".join(title.split()).casefold():
            record.update(title=heading_line, level=level, heading_basis="bookmark")
            return
    m = HEADING.fullmatch(heading_line)
    known = len(first) < 65 and re.fullmatch(r"abstract|introduction|methods?|results?|discussion|conclusions?|references|acknowledg[e]?ments?", first, re.I)
    style = record.get("first_bold") or record.get("first_size", 0) > typical_size * 1.13
    if m and (known or (m[1] and (style or (len(rows) == 1 and not record.get("first_size"))))):
        level = m[1].strip(".").count(".") + 1 if m[1] else 1
        record.update(title=heading_line, level=level, heading_basis="layout")


def poppler(path):
    raw = run_tool(["pdftotext", "-bbox-layout", "-enc", "UTF-8", str(path.resolve()), "-"])
    root = ET.fromstring(raw)
    info = run_tool(["pdfinfo", str(path.resolve())]).decode("utf-8", "replace")
    count = re.search(r"^Pages:\s+(\d+)", info, re.M)
    if not count:
        raise ValueError("pdfinfo did not confirm page count")
    pages = []
    rotation = re.search(r"^Page rot:\s+(-?\d+)", info, re.M)
    for page in root.findall(".//{*}page"):
        blocks = []
        for block in page.findall(".//{*}block"):
            text = "\n".join(" ".join(w.text or "" for w in line.findall("{*}word"))
                             for line in block.findall("{*}line"))
            if text.strip():
                blocks.append(piece(text, bbox=[float(block.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax")]))
        pages.append(({"width": float(page.get("width")), "height": float(page.get("height")),
                       "rotation": int(rotation[1]) if rotation and int(count[1]) == 1 else None}, blocks))
    page_count = int(count[1])
    if len(pages) != page_count:
        # Re-query independent page slots if a page was omitted by the backend.
        pages = []
        for n in range(1, page_count + 1):
            try:
                payload = run_tool(["pdftotext", "-f", str(n), "-l", str(n), "-layout", "-enc", "UTF-8", str(path.resolve()), "-"])
                paragraphs = re.split(r"\n\s*\n", payload.decode("utf-8"))
                pages.append(({"layout_unverified": True}, [piece(x) for x in paragraphs if x.strip()]))
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                pages.append(({"error": str(exc)}, []))
    return pages, [], "pdf-poppler"


def split_columns(lines, width):
    """Separate raw blocks whose lines are side by side on the same baseline."""
    if not lines:
        return []
    seam = width / 2
    left = [line for line in lines if line["bbox"][2] < seam and line["bbox"][0] < seam - width * .15]
    right = [line for line in lines if line["bbox"][0] >= seam and line["bbox"][2] > seam + width * .15]
    if (left and right and len(left) + len(right) == len(lines)
            and any(abs(a["bbox"][1] - b["bbox"][1]) < 6 for a in left for b in right)):
        return [left, right]
    return [lines]


def open_pdf(path, password=None):
    import fitz
    doc = fitz.open(path)
    if doc.needs_pass and (not password or not doc.authenticate(password)):
        doc.close()
        raise PermissionError("PDF requires an authorized readable copy or a valid password")
    if doc.is_encrypted or not doc.permissions & fitz.PDF_PERM_COPY:
        doc.close()
        raise PermissionError("PDF does not allow text extraction")
    return doc


def native_page(page, warnings, detail=False, tables="native", password=None):
    import fitz
    images = page.get_image_info()
    meta = {"width": page.rect.width, "height": page.rect.height, "rotation": page.rotation,
            "pdf_label": page.get_label() or None, "images": len(images),
            "image_regions": [list(fitz.Rect(im["bbox"]) * page.rotation_matrix) for im in images]}
    if detail:
        meta["coordinates"] = {"basis": "PDF points, top-left, crop box",
                               "crop_box": list(page.cropbox), "media_box": list(page.mediabox),
                               "native_to_display": list(page.rotation_matrix),
                               "display_to_native": list(page.derotation_matrix)}
    blocks = []
    raw = page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
    for index, block in enumerate(raw["blocks"], 1):
        for rows in split_columns(block.get("lines", []), page.cropbox.width):
            text = "\n".join("".join(s["text"] for s in line["spans"]) for line in rows)
            if not text.strip():
                continue
            first = rows[0]["spans"]
            meaningful = [line for line in rows if any(s["text"].strip() for s in line["spans"])]
            rect = fitz.Rect(meaningful[0]["bbox"])
            for line in meaningful[1:]:
                rect |= fitz.Rect(line["bbox"])
            record = piece(text, bbox=list(rect * page.rotation_matrix), raw_order=index,
                           first_size=max((s["size"] for s in first), default=0),
                           first_bold=any(s["flags"] & 16 for s in first))
            if detail:
                record["native_bbox"] = list(rect)
                record["line_spans"] = [
                    {"native_bbox": list(line["bbox"]),
                     "bbox": list(fitz.Rect(line["bbox"]) * page.rotation_matrix),
                     "direction": list(line["dir"]),
                     "spans": [{"text": s["text"], "font": s["font"], "size": s["size"],
                                "flags": s["flags"], "native_bbox": list(s["bbox"])} for s in line["spans"]]}
                    for line in meaningful]
            blocks.append(record)
    if tables != "off":
        grid = [] if tables == "pdfplumber" else collect_tables(page, warnings, page.number + 1)
        captioned = any(re.match(r"^Table\s+\d+", b["text"], re.I) for b in blocks)
        if tables == "pdfplumber" or (tables == "auto" and captioned and not grid and page.rotation == 0):
            grid.extend(collect_plumber(page, warnings, password=password))
        blocks.extend(grid)
    return meta, blocks


def pymupdf(path, warnings):
    pages = []
    with open_pdf(path) as doc:
        bookmarks = doc.get_toc()
        for n in range(doc.page_count):
            try:
                pages.append(native_page(doc[n], warnings))
            except (RuntimeError, ValueError, IndexError) as exc:
                pages.append(({"error": str(exc)}, []))
    return pages, bookmarks, "pdf-pymupdf"


def table_links(records):
    """Link continuation only with explicit caption, adjacent pages and matching grids."""
    previous = {}
    tables = [b for b in records if b.get("kind") == "table" and b.get("rows")]
    captions = [b for b in records if b.get("label", "").startswith("Table ")]
    for table in tables:
        prior_label = table.get("label")
        candidates = [c for c in captions if c["pdf_page"] == table["pdf_page"] and
                      (not prior_label or c["label"] == prior_label) and c.get("bbox") and
                      min(abs(c["bbox"][3] - table["bbox"][1]), abs(c["bbox"][1] - table["bbox"][3])) < 60 and
                      min(c["bbox"][2], table["bbox"][2]) - max(c["bbox"][0], table["bbox"][0]) > 5]
        if len(candidates) != 1:
            continue
        cap = candidates[0]
        table["label"] = cap["label"]
        table.setdefault("caption", cap["text"])
        prior = previous.get(cap["label"])
        if prior and table["pdf_page"] == prior["pdf_page"] + 1 and re.search(r"cont(?:inued)?\b|续", cap["text"], re.I):
            if (table["rows"][0] == prior["rows"][0] and not table["cells_review"] and not prior["cells_review"] and
                    abs(table["bbox"][0] - prior["bbox"][0]) < 12 and abs(table["bbox"][2] - prior["bbox"][2]) < 12):
                table["continuation_page"] = prior["pdf_page"]
                table["continuation"] = {"type": "rows", "previous_page": prior["pdf_page"], "label": cap["label"]}
            else:
                old_cells, new_cells = prior.get("semantic_cells", []), table.get("semantic_cells", [])
                old_rows, new_rows = {c["row"] for c in old_cells}, {c["row"] for c in new_cells}
                old_groups = {c["group"] for c in old_cells if c.get("group") and c.get("sample_n")}
                new_groups = {c["group"] for c in new_cells if c.get("group") and c.get("sample_n")}
                if (old_groups and new_groups and not old_groups & new_groups and
                        len(old_rows & new_rows) >= 3 and len(old_rows & new_rows) / len(old_rows | new_rows) >= .65):
                    table["continuation"] = {"type": "columns", "previous_page": prior["pdf_page"],
                                             "label": cap["label"], "shared_rows": sorted(old_rows & new_rows),
                                             "groups": sorted(new_groups)}
                else:
                    table["continuation"] = {"type": "review", "previous_page": prior["pdf_page"],
                                             "label": cap["label"], "reason": "column/group signature or alignment changed"}
        previous[cap["label"]] = table


def read_pdf(path, warnings):
    try:
        pages, bookmarks, backend = pymupdf(path, warnings)
    except (ImportError, ValueError, RuntimeError) as exc:
        warnings.append({"kind": "parser_fallback", "detail": str(exc)})
        pages, bookmarks, backend = poppler(path)
    records, slots = organize_pages(list(enumerate(pages, 1)), bookmarks, warnings)
    return records, backend, slots, bookmarks


def organize_pages(pages, bookmarks, warnings):
    records, slots = [], []
    margins = Counter()
    footer_candidates = {}
    for n, (meta, blocks) in pages:
        slot = dict(meta, pdf_page=n, text_blocks=sum(b.get("kind") != "table" for b in blocks))
        slots.append(slot)
        meta["pdf_page"] = n
        if meta.get("error"):
            warnings.append({"kind": "unreadable_page", "pdf_page": n, "detail": meta["error"]})
        if sum(len(b["text"]) for b in blocks if b.get("kind") != "table") < 70:
            warnings.append({"kind": "sparse_text", "pdf_page": n, "detail": "inspect original page or target region"})
        if meta.get("images") and sum(len(b["text"]) for b in blocks) < 350:
            warnings.append({"kind": "mixed_page_review", "pdf_page": n})
        for i, b in enumerate(blocks, 1):
            b.update(pdf_page=n, raw_order=b.get("raw_order", i))
            if meta.get("pdf_label"):
                b["pdf_label"] = meta["pdf_label"]
            if b.get("bbox") and meta.get("height") and len(b["text"]) <= 130:
                y0, y1 = b["bbox"][1], b["bbox"][3]
                if (y0 > meta["height"] * .88 and re.fullmatch(r"[1-9]\d{0,5}", b["text"])
                        and abs((b["bbox"][0] + b["bbox"][2]) / 2 - meta.get("width", 0) / 2) < 30):
                    footer_candidates.setdefault(n, []).append(b)
                edge = "top" if y1 < meta["height"] * .055 else "bottom" if y0 > meta["height"] * .945 else None
                if edge and not CAPTION.match(b["text"]):
                    signature = (edge, round(y0 / 4), " ".join(b["text"].split()))
                    b["_margin"] = signature
                    margins[signature] += 1
        typical = Counter(b["first_size"] for b in blocks if b.get("first_size") and len(b["text"]) > 55)
        font = typical.most_common(1)[0][0] if typical else 10
        for b in blocks:
            if b.get("kind") != "table":
                heading_and_caption(b, [(l, t) for l, t, p in bookmarks if p == n], font)
        if meta.get("width") and all(b.get("bbox") for b in blocks):
            blocks, two_col, review = geometric_order(blocks, meta["width"])
            slot["layout"] = "two-column" if two_col else "page-order"
            if review:
                warnings.append({"kind": "layout_review", "pdf_page": n})
        elif blocks:
            warnings.append({"kind": "layout_review", "pdf_page": n})
        records.extend(blocks)
    for b in records:
        key = b.pop("_margin", None)
        if key and margins[key] >= 2 and not b.get("title"):
            b["repeated_margin"] = True
    printed = {}
    for page, blocks in footer_candidates.items():
        if len(blocks) != 1:
            continue
        block = blocks[0]
        for adjacent in (page - 1, page + 1):
            neighbor = footer_candidates.get(adjacent, [])
            if len(neighbor) == 1 and int(neighbor[0]["text"]) - int(block["text"]) == adjacent - page:
                printed[page] = block["text"]
                block["page_footer"] = True
                break
    for record in [*records, *slots]:
        if record["pdf_page"] in printed:
            record["printed_page"] = printed[record["pdf_page"]]
    table_links(records)
    return records, slots
